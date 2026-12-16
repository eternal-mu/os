# Bug reports

Settings > Report a Problem sends a scrubbed report to the developers in a few taps. No account. EternalOS sends to **our report service**: the same hosted,
anonymous `diag-report` function that our own Report screen uses (CE `docs/dev/problem-reports.md` "Hosted protocol", CL `docs/dev/diag-reports.md`: install id,
quotas, 90-day retention), speaking its REP9 chunked protocol. The report is our **report v2** with `app.name` and `frontend.id` = `eternalos`; there is no
EternalOS-specific backend. (The earlier `eternalos-report-fields` backend branch is dropped.) Nothing is uploaded unless the user taps Send, or chose automatic crash reports.

## What the user does

1. Opens the page: both screens are captured **then** (before the form, so the form is not in the picture), as JPEG at half size.
2. Picks a **Category** (bug, screens or picture, controller, game won't start, crash, something else) and leaves **Include screenshots** on or off.
3. **Send Report** asks for a note on the on-screen keyboard (128 characters on the 3DS keyboard, 500 server-side), then sends.
4. Result: "Sent. Your report code is KR-XXXX-XXXX", or "Saved. It will be sent when Wi-Fi is on." (queued). **Waiting to Send** shows the queue count.

## What a report contains

A ZIP in our report-v2 shape (format `kdreport`, `version` 2): `manifest.json` first, one line of JSON in our key order, then every entry **stored**
(method 0, size and CRC in each local header, no data descriptors) so an upload part is a plain byte range. At most **64 MiB** (the function's per-report cap; a
EternalOS report is a few hundred KB). Section caps are our `ReportCaps`; over a cap, logs are cut to their newest end, pictures go whole, and the rest
refuse (`too_big`, nothing half-built is sent). A section that was asked for and is not there is listed in the manifest's `omitted` with a reason (`user_off`, `unsupported`, `too_big`).

| Section | Entries | Content | Cap |
|---|---|---|---|
| `logs` | `logs/journal-sysbridge.txt`, `journal-kiosk.txt`, `azahar_log.txt`, `azahar_log.old.txt`, `melonds_log.txt` | last 500 lines each, scrubbed; missing files skipped | 8 MiB |
| `crash` | `crash/summary.txt`, `backtrace.txt`, `record.json` | automatic reports only (`docs/crash-reports.md`) | 2 MiB |
| `system` | `system/system.json` | `system.v1`: group `eternalos` with version, build, channel, device model, mode (`3ds`/`ds`/`dsi`) | 256 KiB |
| `settings` | `settings/settings.json` | `settings.v1`: `eternalos` = values of switches and numbers only, `keys` = setting names; nothing under `user.*` | 256 KiB |
| `note` | `note.txt` | the user's note, scrubbed (also paths, file names, long tokens), at most 500 characters | 64 KiB |
| `moment` | `moment/top.jpg`, `bottom.jpg` | the two screens as pictures, only when the toggle is on | 2 MiB |

No `game` section (the EternalOS report never names a game), no `session`, `states` or `repro` (there is no recorder; the manifest's `repro` says `ready: false`).
`moment` is a section of its own here, not entries of `session` as in upstream; the function's section list has it. The v1 files (`device.json`, `settings.json`,
`screenshots/`) are gone; a report that was queued before the update is sent as it was built.

The manifest (our order: format, version, code, created, category, app, frontend, device, sections, omitted, repro, crash, redaction, consent):

```json
{"format":"kdreport","version":2,"code":"KR-CWDV-YPTA","created":1797435161000,"category":"bug",
 "app":{"name":"eternalos","version":"1.2.3","build":"7","flavour":"beta","debug":false},"frontend":{"id":"eternalos","version":"1.2.3"},
 "device":{"model":"RG DS","mode":"3ds"},
 "sections":[{"name":"logs","entries":["logs/journal-sysbridge.txt"],"bytes":812,"stored":812,"sha256":"<hex>","codec":"none","on":true}],
 "omitted":[{"name":"moment","reason":"user_off"}],
 "repro":{"ready":false,"mode":"none","reasons":["states_missing","session_missing","repro_missing"],"firstFrame":0,"markFrame":0},
 "redaction":{"salted":false,"rules":"eternalos-1"},"consent":{"sections":["logs","system","settings"],"textVersion":1,"upload":true}}
```

A section's `sha256` is our: for each entry in order, its name, then its bytes. `category` is the page's choice (`bug`, `display`, `controller`, `wont_start`,
`crash`, `other`), all in the function's category list; an automatic *error* report is `other`.

**The guard** (`report.guard`, same rule as our `ReportGuard`): in `system.json` and `settings.json` a string of a denylist shape (path, URI, e-mail,
MAC or IP address, UUID, a token of 32 or more characters), and any value under a key that names a secret (serial, ssid, password, token, nickname, birthday...),
is written as `<removed>`. Setting values that are strings are never sent at all, and nothing the person typed (`user.*`) is.

Scrubbing of text (`sysbridge/report.py` `scrub`, on the device): library titles (names of files and folders under the game folders), game and system folders
(`/storage`, `/roms`, `/media`, `/mnt`, Azahar's and melonDS's data folders), file names with a ROM, title or archive extension, 16-digit title ids,
`Title:`/`Game:` values, Wi-Fi names (saved and visible networks, `ssid=`, quoted names on network log lines), IPv4, IPv6 and MAC addresses, e-mail addresses,
RetroAchievements credentials. Our own paths stay. Screenshots are the only unscrubbed part: they can show a game, which is why the toggle exists.

The **install id** is 16 random bytes in standard padded base64 (24 characters, what the function's `x-install-id` takes) in `<state dir>/reports/install-id`
(data partition, mode 0600), never derived from hardware. Deleting the file makes a new one. An id an older image made (a UUID) is rewritten in place as the same 16 bytes
in this format on first use, so the install keeps its identity. The hosted side stores only an HMAC of it.

**Consent text version** (sent as `consent.textVersion`, which the function requires of an anonymous caller): `1` = the Report a Problem page (tapping Send is the
consent for that report), `2` = the automatic crash-report choice (the first-boot **Crash Reports** question and the **Crash reports** page, `reports.auto`).
`report.CONSENT_TEXT_VERSION` / `CONSENT_TEXT_VERSION_AUTO`: bump the number whenever that text changes.

## Upload (REP9)

Config: `/etc/eternalos/report.json` `{"url": "<project url>", "key": "<anon key>"}` (public values; the same Supabase project and anon key ships). The URL must be
https; plain http only to localhost / 127.0.0.1 / ::1, or to any host when the file has `"allow_http": true` (the VM test image only). Redirects are not followed.

1. `POST <url>/functions/v1/diag-report` `{"action":"begin", code, bytes, sha256, category, sections[], app{version, build_type, frontend:"eternalos", core:"", device_model, state_core:"", repro_ready:false}, parts[{n, bytes, sha256, trim:false}], consent{textVersion}}`
   (+ `note: "auto:<kind>"` for an automatic report; a user's note never goes in the request, only in the file). Parts are at most 8 MiB, at most 64, numbered from 1.
2. `PUT <url>/storage/v1/object/upload/sign/diag-reports/<path>?token=<token>` for each `parts[]` of the reply (token form-encoded), `content-type: application/octet-stream`, the part's bytes.
3. `POST {"action":"finish","code":...}` -> `{"status":"stored"}`. A `422` names `parts`: those are sent again (fresh URLs from `status`), at most 3 rounds.

Headers: `x-install-id` (calls only), `apikey` and `authorization: Bearer <anon key>` (calls; the PUT carries `apikey` only, the signed URL is its credential), and a generic
`User-Agent: eternalos-reporter/<version>`. Nothing else identifies the device. One open upload per caller: a `409 pending_exists` for another code of ours deletes that
one and begins again; repeating `begin` with the same code returns the missing parts' URLs, so a queued report resumes.

| Reply | Result in the applet |
|---|---|
| 200 stored | "Sent. Your report code is KR-XXXX-XXXX" |
| offline, any 5xx, 408, 422, 429 `burst` (a second report within 60 s), 413 `quota_exceeded` (today's bytes), 503 `busy_try_later` | kept: "Saved. It will be sent when Wi-Fi is on." |
| 400 (`bad_request`, `bad_file` too big, `consent_required`), 401, 403, 404 and any other | "The report was not accepted (<error>)." and dropped |

## Queue

Offline, a 5xx, a busy, burst or over-limit answer (408, 413, 422, 429, 503) keeps the report in `<state dir>/reports/queue/KR-XXXX-XXXX.zip` + `.json`. A background loop retries every
2 minutes while anything is queued (the 60 s burst guard is why the second report of a pair waits for the next round). A refused report (other 4xx) is dropped. Cleanup (`prune_queue`) removes only regular files named like a report there:
older than 30 days, beyond the newest 5 or 60 MB, dead `.part` files, orphan `.json`. Unchanged by the move to REP9.

## Crash and error reports, and reports from Connect

Automatic reports (crashes, boot failures, install errors) are the same report v2, queue and upload; capture, consent and limits are in `docs/crash-reports.md`.
They differ from a user report in three places only:

- the `crash` section (`crash/summary.txt`, `crash/backtrace.txt`, `crash/record.json`) and the manifest's `crash` object, in our shape plus EternalOS's two keys:
  `{"kind": "crash"|"error"|"boot", "process": "azahar", "signal": "SIGSEGV", "signature": "azahar:SIGSEGV:GetPixel>Draw>main", "count": 1}`
  (`kind` is our word for native/java; here it is what happened. `signature` is up to 160 chars; `count` is how many times it happened since the last upload);
- `begin` carries `note: "auto:<kind>"` (our tag for an unattended upload) and `consent.textVersion` 2;
- no `moment` and no `note` sections: an automatic report has no pictures and no free text. Category is `crash` (`other` for an install error, since the function has no `error` category).

The per-install allowance for automatic reports that the old design asked of the backend is gone: the function's own limits apply (100 MiB a day per install,
one report per 60 s, the daily ceiling), and the device keeps its own (one upload per signature per 24 h, at most 10 a day).

### Connect (web app) error reports

Connect builds the same report v2 in the browser and uploads it with the same three calls (browsers cannot set `User-Agent`; the function's CORS list allows `x-install-id`,
`apikey`, `authorization` and `content-type`). `app.name` and `frontend.id` are `eternalos`; the install id is 16 random bytes in standard base64 the browser keeps in
localStorage (its own, not the device's); `category` `other`; `begin` note `auto:error` when the page sent it without a button press (a Report button the user pressed has no note);
manifest `crash` = `{"kind":"error","process":"connect","signal":"","signature":"connect:<step>:<code>","count":1}`. The data goes in the `crash` section, entry
`crash/connect.json` (the function has no `connect` section name):

```json
{"browser": "Chrome 131 / macOS", "os": "macOS 15", "step": "install-home", "error_code": "IO", "message": "copy failed",
 "bridge_protocol": 2, "eternalos_version": "1.2.3", "eternalos_build": 7}
```

`browser` and `os` are short names, no user agent string with identifiers; `eternalos_version` / `eternalos_build` come from the connected device (INFO and `LOGS` `release`)
and are omitted when no device is connected. Never put file names, game names or paths in `message`.

With the user's OK (a clear button, not automatic) Connect may add the device log: send bridge request `LOGS` (0x1D), and put each returned file as
`logs/<name>` in the ZIP (already scrubbed on the device, <= 220 KB) as a `logs` section. `CRASHES` (0x1C) lists what the device itself recorded (titles, signatures, no logs) so the page can say "your device reported 2 crashes".
See `docs/usb-bridge.md`. (The Connect code is not in this repository; this is the contract it follows.)

## For the DS and DSi applets

The page is described in `sysbridge/schema.py` (`report` page, `open: report.begin`); any frontend reads it from `settings.schema`. Commands (`docs/sysbridge-api.md`):
`report.begin`, `report.status`, `report.category`, `report.screenshots`, `report.send {note, mode?}`, `report.flush`. A DS/DSi applet calls `report.begin` when the page
opens and `report.send` with `mode: "ds"|"dsi"`; without `mode`, sysbridge reads `/run/eternalos/mode` (written by the mode switch, default `3ds`).

## Config

`/etc/eternalos/report.json` `{"url": "<project url>", "key": "<anon key>"}` (both public values; copy them from CL's `core/data` build config). Without the file the project URL
default is used and the key is empty, so uploads are refused by the gateway until the image ships the file. Profile `report.games_dirs` overrides the game folders to scrub.
Screens come from `devices/<id>.screens.toml` (`[top].output`, `[bottom].output`); without it one full capture is taken.

## What the hosted function needs

Nothing has been changed or deployed for this. The function
already accepts these reports as they are (`frontend` is free text, cut to 32 characters of `[\w .+-]`; every EternalOS section name is in `SECTIONS`; every category in `CATEGORIES`). What is
worth doing there, none of it blocking:

- **Review tooling** (`scripts/reports/`, the reviewer's `review.sh report open`): learn the section name `moment` as a standalone section, and `crash/connect.json`; list `frontend = eternalos` reports as their own group.
- **Docs**: CL `docs/dev/diag-reports.md` lists the `frontend` values the function sees (`upstream`); add `eternalos`.
- **Optional, later**: a `frontend` allowlist (`upstream`, `eternalos`) if abuse appears; a `connect` entry in `SECTIONS` if Connect should stop using `crash/`; `app.build_type` already holds the EternalOS channel.

## Tests

`tests/unit/test_report.py` (scrub, guard, bundle and manifest golden against our report-v2 shape, section caps, install id, the REP9 sequence against a fake and against a local
`http.server` stub over real HTTP, reply codes, offline queue and its cleanup, commands), `tests/unit/test_crashes.py` (automatic reports through the same upload),
`tests/settings-app/run.sh` (page model: capture once on open, category, toggle, send, queued, cancelled keyboard), `mockups/settings/test.mjs` (Report page),
`tests/crash-reports-vm.sh` with `tests/guest/fake_diag_server.py` (the VM run against a fake gateway; needs Linux).
Not run: the 3DS keyboard and `grim` on the RG DS, a real upload (none has been made to the hosted service).
