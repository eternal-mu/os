# Bug reports

Settings > Report a Problem sends a scrubbed report to the developers in a few taps. No account. The hosted side is Console Launcher's anonymous
`diag-report` function (CL `docs/dev/problem-reports.md`: install id, limits, 90-day retention); EternalOS adds nothing there. The function has
no app allowlist, so no migration is needed; reports are told apart by `app_version` = `eternalos <version>` and the manifest's `app.name`.

## What the user does

1. Opens the page: both screens are captured **then** (before the form, so the form is not in the picture), as JPEG at half size.
2. Picks a **Category** (bug, screens or picture, controller, game won't start, crash, something else) and leaves **Include screenshots** on or off.
3. **Send Report** asks for a note on the on-screen keyboard (128 characters on the 3DS keyboard, 500 server-side), then sends.
4. Result: "Sent. Your report code is KR-XXXX-XXXX", or "Saved. It will be sent when Wi-Fi is on." (queued). **Waiting to Send** shows the queue count.

## What a report contains

A ZIP, `manifest.json` first (format `kdreport` v1, the CL builder's format), at most 24 MiB (the function refuses over 25 MiB; screenshots are dropped first):

| Section | File | Content | Typical size |
|---|---|---|---|
| logs | `logs/journal-sysbridge.txt`, `journal-kiosk.txt`, `azahar_log.txt`, `azahar_log.old.txt`, `melonds_log.txt` | last 500 lines each, scrubbed; missing files skipped | 10-200 KB |
| device | `device.json` | EternalOS version, build, channel, device model, mode (`3ds`/`ds`/`dsi`) | < 1 KB |
| settings | `settings.json` | setting key names, and values of switches and numbers only (no strings) | < 2 KB |
| note | `note.txt` | the user's note, scrubbed (also paths, file names, long tokens) | < 0.5 KB |
| screenshots | `screenshots/top.jpg`, `bottom.jpg` | only when the toggle is on | 50-300 KB each |

Scrubbing (`sysbridge/report.py` `scrub`, on the device): library titles (names of files and folders under the game folders), game and system folders
(`/storage`, `/roms`, `/media`, `/mnt`, Azahar's and melonDS's data folders), file names with a ROM, title or archive extension, 16-digit title ids,
`Title:`/`Game:` values, Wi-Fi names (saved and visible networks, `ssid=`, quoted names on network log lines), IPv4, IPv6 and MAC addresses, e-mail addresses.
Our own paths stay. Screenshots are the only unscrubbed part: they can show a game, which is why the toggle exists.

The **install id** is a random UUID in `<state dir>/reports/install-id` (data partition, mode 0600), never derived from hardware. Deleting the file makes a new one.

## Queue

Offline, a 5xx, a busy or over-limit answer (422, 429) keeps the report in `<state dir>/reports/queue/KR-XXXX-XXXX.zip` + `.json`. A background loop retries every
2 minutes while anything is queued. A refused report (other 4xx) is dropped. Cleanup (`prune_queue`) removes only regular files named like a report there:
older than 30 days, beyond the newest 5 or 60 MB, dead `.part` files, orphan `.json`.

## Crash and error reports, and reports from Connect

Automatic reports (crashes, boot failures, install errors) use the same ZIP, queue and upload; capture, consent and limits are in `docs/crash-reports.md`.
They differ in the manifest and the `prepare` call only. Backend: CL `diag-report` (branch `eternalos-report-fields`, `docs/dev/problem-reports.md` "EternalOS reports").

Upload (`prepare`, JSON POST to `<url>/functions/v1/diag-report`): the old fields plus

| Field | Values |
|---|---|
| `category` | `crash` or `error` for automatic reports (also `bug`, `idea`... as before for user ones) |
| `kind` | `crash` / `error` / `boot` / `user` (default `user`) |
| `source` | `device` (default) or `connect` |
| `auto` | `true` when nobody pressed Send; automatic reports are capped at 2 MiB and have their own allowance per install (10 per day, 20 MiB per day) and per IP (100 per day) |
| `signature` | stable key, up to 160 chars (`crash-reports.md`); empty for user reports |
| `count` | how many times it happened since the last upload (default 1) |

```json
{"action": "prepare", "install_id": "<uuid>", "category": "crash", "size": 48213, "sha256": "<hex>", "app_version": "eternalos 1.2.3", "device_model": "RG DS",
 "build_type": "beta", "note": "", "sections": ["logs", "device", "settings", "crash"], "code": "KR-CWDV-YPTA",
 "kind": "crash", "source": "device", "auto": true, "signature": "azahar:SIGSEGV:GetPixel>Draw>main", "count": 1}
```

The ZIP's `manifest.json` has the same `kind`, `source`, `auto`, `signature`, `count`, and a `crash` section: `crash/summary.txt`, `crash/backtrace.txt`, `crash/record.json`.
Then PUT and `finish` exactly as for any report.

### Connect (web app) error reports

Same function, same `prepare` -> PUT -> `finish`, with `source: "connect"`, `kind: "error"`, `category: "error"`, `auto: true` when the page sent it without
a button press (a Report button the user pressed is `auto: false`), an install id the browser keeps (random UUID in localStorage, not the device's), and a `signature`
such as `connect:<step>:<code>`. The ZIP is a kdreport v1 with a `connect` section (`connect/error.json`):

```json
{"browser": "Chrome 131 / macOS", "os": "macOS 15", "step": "install-home", "error_code": "IO", "message": "copy failed",
 "bridge_protocol": 2, "eternalos_version": "1.2.3", "eternalos_build": 7}
```

`browser` and `os` are short names, no user agent string with identifiers; `eternalos_version` / `eternalos_build` come from the connected device (INFO and `LOGS` `release`)
and are omitted when no device is connected. Never put file names, game names or paths in `message`.

With the user's OK (a clear button, not automatic) Connect may add the device log: send bridge request `LOGS` (0x1D), and put each returned file as
`logs/<name>` in the ZIP (already scrubbed on the device, <= 220 KB). `CRASHES` (0x1C) lists what the device itself recorded (titles, signatures, no logs) so the page can say "your device reported 2 crashes".
See `docs/usb-bridge.md`.

## For the DS and DSi applets

The page is described in `sysbridge/schema.py` (`report` page, `open: report.begin`); any frontend reads it from `settings.schema`. Commands (`docs/sysbridge-api.md`):
`report.begin`, `report.status`, `report.category`, `report.screenshots`, `report.send {note, mode?}`, `report.flush`. A DS/DSi applet calls `report.begin` when the page
opens and `report.send` with `mode: "ds"|"dsi"`; without `mode`, sysbridge reads `/run/eternalos/mode` (written by the mode switch, default `3ds`).

## Config

`/etc/eternalos/report.json` `{"url": "<project url>", "key": "<anon key>"}` (both public values; copy them from CL's `core/data` build config). Without the file the project URL
default is used and the key is empty, so uploads are refused by the gateway until the image ships the file. Profile `report.games_dirs` overrides the game folders to scrub.
Screens come from `devices/<id>.screens.toml` (`[top].output`, `[bottom].output`); without it one full capture is taken.

## Tests

`tests/unit/test_report.py` (scrub, bundle, size cap, install id, upload request shape against a fake server, offline queue, queue cleanup, commands),
`tests/settings-app/run.sh` (page model: capture once on open, category, toggle, send, queued, cancelled keyboard), `mockups/settings/test.mjs` (Report page).
Not run: the 3DS keyboard and `grim` on the RG DS, a real upload.
