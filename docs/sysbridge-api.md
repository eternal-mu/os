# sysbridge API (v1)

Unix socket `/run/sysbridge.sock`, one JSON object per line, request → reply. Emulator-neutral: Azahar's HLE patches,
melonDS later and a settings app are all plain clients. No emulator types appear here.

Request: `{"id":<any>,"cmd":"<name>", ...args}`. Reply: `{"v":1,"id":<echo>,"ok":true,"result":{...}}` or
`{"v":1,"id":..,"ok":false,"error":"<code>"}`. Additive commands/fields do not bump `v`; breaking changes do.
Clients call `hello` first and check `api`.

| cmd | args | result |
|---|---|---|
| `hello` | | `api`, `name`, `schema` (store), `device` (profile name), `settings` (key list) |
| `ping` | | `pong` |
| `settings.all` | | `values` map, `rev` (the revision it was read at) |
| `settings.rev` | | `rev`: a counter bumped by every accepted `settings.set`; poll it and fetch `settings.all` only when it moves |
| `settings.get` / `settings.set` | `key` / `key`,`value` | `value` / `{}` (applies to hardware, persists; every accepted set stamps the key with its time, `settings.json` `stamps`, used for last-write-wins with the homes) |
| `power.status` | | `present`, `percent`, `charging`, `level` (0..5, 3DS scale), and `lid` (true = closed) only on a handheld with a lid switch: the input device that declares `SW_LID` in `capabilities/sw` (`sysbridge/lid.py`) |
| `power.off` / `power.reboot` / `power.sleep` | `deep_after_s?` (sleep only) | `{}`; runs `systemctl poweroff/reboot/suspend --no-block`. `power.sleep` is the hybrid sleep of docs/sleep.md (`bad_value` for a negative `deep_after_s`) |
| `sleep.status` | | `state` (awake/sleeping/saving/off), `deep_after_h`, `deep_on_battery_pct`, `resume_pending`, `marker`, `last_failure`, `emulator` (polling), `last_deep` |
| `sleep.deep_now` | | diagnostic: save a state and power off without suspending; `{powering_off}` |
| `app.poll` / `app.ack` | `session,title_id,boot_file` / `seq,ok,title_id?,boot_file?,state?,error?,dirty?` | emulator side of hybrid sleep: poll returns `{want:{op:save\|load\|room_host\|room_join\|room_leave,seq,slot,...,addr,port,nick,max,password}}` when sysbridge needs something (Azahar's poll also carries `room:{mode,members}`); ack answers it |
| `settings.schema` | | `keys` (`key,type,min?,max?,default,label,page,quick,choices?,help?`), `pages` (the settings app's page model), `actions` (quick-overlay commands), `choice_labels`. Same source as the store (`sysbridge/schema.py`) |
| `localplay.status` | | local wireless (docs/local-play.md): `state` (off/idle/hosting/joining/active), `text` (one line for the Settings row), `nearby` (`id,name,sys,emu,port,slots,free,addr`), `ended?` (`disabled`/`wifi_lost`/`session_ended`: the emulator's session or room ended by itself) |
| `localplay.nearby` | | `nearby` only (empty while the `localplay.enabled` setting is off) |
| `localplay.host` / `localplay.leave` | | `{ok,state}`; refusals are results, not protocol errors: `{ok:false,error}` with `disabled`, `wifi_off`, `unsupported_system`, `busy`, `start_failed` (the emulator is not running or refused: melonDS control line `lan ...`, Azahar `room_*` op), `not_wired` (a Bridge built without the hookup: tests only) |
| `localplay.join` | `id` (a nearby host's id) | `{ok,state}` or `{ok:false,error}` (`not_found`, `different_system`, `full`, plus the host refusals); `bad_request` without `id` |
| `overlay.rows` | `system?` (`retro` for an older-console game) | `rows` (the quick overlay's rows in order; for `retro` with hardcore on, the rows RetroArch's hardcore forbids (load state, cheats, rewind, slow motion, frame advance) carry `disabled: "Off in hardcore"`; built from the schema's `quick` flags and actions: `sysbridge/overlay.py`), `reserved_keys` |
| `display.panels` | | `panels`: `{top: {w_px, h_px, w_mm, h_mm}, bottom: {...}}` from `/etc/eternalos/screens.json` (`size_mm` in `devices/*.screens.toml`); `{}` when the device's sizes are unknown. Matched needs it |
| `profile.reserved_keys` | | `keys`: `["default", <the profile's reserved keys>]` (choices for `overlay.hotkey`) |
| `report.collect` | | `path`, `bytes`, `files`: a tar.gz of the sysbridge/kiosk journals, Azahar log, melonDS log (`/storage/eternalos/log/melonds.log`), settings, profile, version. Never NAND, keys or games |
| `report.begin` / `report.status` / `report.category{category}` / `report.screenshots{enabled}` / `report.send{note?, mode?}` / `report.flush` | | Bug reports (docs/bug-reports.md): `begin` captures both screens, `send` -> `state` (`sent`/`queued`/`refused`), `code`, `message` |
| `about.get` / `about.licences` (`licences`: id, name, version, licence per component; `text`: one short line each, from `/usr/share/eternalos/licences`, docs/licences.md) | | `version`,`build`,`device`,`api`,`system` (`3DS`/`DS`/`DSi`), `files` (`yours` = the running DS/DSi mode's own BIOS/firmware/NAND are on the card, else `built-in`; roles only, never paths) / `licences`,`text` |
| `mode.switch` | `mode` (`3ds`/`ds`/`dsi`/`twilight`, or `retro` for an older-console game: `game` is required, `origin` is the home to return to, the stored `session.mode` is not changed, and a console whose BIOS file is missing answers `bios_missing`, "This console needs its BIOS file. Add it with EternalOS Connect."; no `game` for `twilight`), `origin` (a home name, `[A-Za-z0-9_.:-]{1,64}`), `game` (an index id) | stores `session.mode` and starts `eternalos-mode <mode>`. With `game`, that game's file from the index is booted (`--game`) and stamped played; `bad_value`, and nothing is stopped, for an id that is not in the index, a file that is gone, or a game the mode cannot run (DS mode runs `ds`; DSi mode `ds` and `dsi`; `3ds` takes none). `origin` is the home the game was launched from (`3ds`, `dsimenu`, `dscart`, `dsicart`; the Games cart sends `dscart` / `dsicart`): it is recorded, and HOME, the overlay's Return row and the applet's Close go back to it (`mode.return`; docs/ds-dsi-integration.md, Origin). Without `game`, DS mode boots the Games cart (`modes/eternalos-mode`, when installed), DSi mode its menu In `3ds` mode `game` is accepted only for a `.3dsx` homebrew file (a forwarder tile, `docs/forwarders.md`); raw paths are never taken. |
| `classic.status` | | `found` (one line, games per console), `bios` (consoles with games and no BIOS file, or `None`), `consoles` (`system`, `name`, `games`, `needs_bios`, `bios_present` per console). No path, name or hash (docs/classic-consoles.md) |
| `classic.bios` | | `consoles` (each older console that needs a BIOS file: `system`, `name`, `dir`, `games`, `files` names, `all_needed`, `present`) and `missing` (names of consoles with games and no BIOS). Read-only; the files are checked by size and hash on the device and the hash is never returned or logged. The bridge verb `CLASSIC` (0x23) is this reply for Connect |
| `mode.return` | | HOME / Return / the applet's Close: switch (with the transition) to the origin home of the running game, or this system's own menu when it has none (`eternalos-mode return`). The melonDS overlay's "Return to ..." row sends it when the origin is another home |
| `applet.open` | | the running DS/DSi mode's settings applet is direct-booted as the cart (`eternalos-mode <mode> --game /usr/share/eternalos/applets/eternalos-settings-<mode>.nds`); `bad_value` on a 3DS system or when the applet file is not installed. Closing the applet sends `mode.return` (back to the origin home; an older sysbridge: `mode.switch` for the same mode) |
| `games.list` | `systems` (`["ds","dsi"]` or `"ds,dsi"`; `3ds` is also valid), `offset` (0), `limit` (8, at most 40), `icons` (false) | the games index (`docs/games.md`) for a home that is not Azahar: `{total, offset, count, games: [{id, title, homebrew, played, system, icon?}]}`. Sorted for a list: games, then homebrew; inside each, played most recently first, then by title. `count` is what this reply holds: it stops short of the 8192-byte DS mailbox reply, so the next page starts at `offset + count`. Titles are cut at 48 characters. `icon` (only with `icons: true`) is the wire form of `games.icon`. `bad_value` for an empty or unknown `systems`, a negative offset or a limit under 1 |
| `games.icon` | `game` (an id) | `{icon}`: the game's icon scaled to the DS banner size, as 1088 hex digits: 16 palette words (4 digits each, the DS's own BGR555, colour 0 transparent) then 32x32 pixels, one digit each (palette index), row by row; `""` when the game has no icon. `bad_value` for an id that is not in the index |
| `report.last` | | `path`: the newest collected report bundle, `""` when none |
| `crashes.status` | | `choice` (`automatic`/`ask`/`never`), `waiting`, `waiting_text`, `next`, `next_code` (Crash reports page, `docs/crash-reports.md`) |
| `crashes.show` / `crashes.send` / `crashes.delete` | `code?` (newest waiting when absent) | `show` -> `text`; `send` -> `state` (`sent`/`queued`/`refused`/`none`), `message`; `delete` removes the record |
| `crashes.send_all` / `crashes.delete_all` | | all waiting records |
| `crashes.list` | | `records`: summaries for the USB bridge (`CRASHES` 0x1C) |
| `logs.bundle` | `max_bytes?` | `files`, `release`: the scrubbed bundle (`LOGS` 0x1D) |
| setting `reports.auto` | | `automatic` / `ask` (default) / `never` |
| `dev.status` | | developer access (`docs/dev.md`): `running`, `usb` / `wifi` (`enabled`, `address`, `listening`), `addresses` (comma list, USB first), `port`, `user` (`root`), `fingerprint` (host key, `SHA256:...`). Never the password |
| `dev.adb` | | USB debugging (`docs/dev.md`): `enabled`, `running`, `state`, `auth` (`none`: ewdbd has no adb AUTH), `warning`, `gadget` |
| `dev.password` / `dev.password.new` | | `password`: reveal / rotate the per-device SSH password. The only commands that return it; it is not in the store, `settings.*`, logs or report bundles. **Held for the chord on the device** (On-device confirmation) |
| `confirm.status` | `token?` | the pending confirmation: `{state: "idle"}`, or `pending` (`prompt`, `left_s`, `hold` 0..1, `mine`). With the asker's `token`, the answer once: `applied` (plus the held command's own result, e.g. `password`), `refused` (`reason`: `cancelled` or `timeout`) or `failed` (`error`) |
| `time.get` / `time.set` | / `epoch` | `epoch`, `zone` / `{}` (disables NTP, sets clock) |
| `wifi.scan` | `fresh?` | `networks`: `[{ssid, security: open\|wep\|wpa\|wpa2\|wpa3, signal 0-100}]` (cached, refreshed every 6 s) |
| `wifi.status` | | `enabled`, `linked`, `ssid`, `signal`, `level` (0..3), `slot` |
| `wifi.slot_set` / `slot_get` / `slot_delete` | `slot` 1..3, `ssid`, `security`, `passphrase` | slots are NetworkManager profiles `eternalos-slotN` |
| `wifi.join` | `ssid`, `security` (open wep wpa wpa2), `passphrase`, `hidden?`, `connect?` (default true) | `{slot, linked, error?}`: the one entry for "the user saved this connection in a home's own network settings" (DS menu, DSi Menu, the PSP home later): the slot already holding that name, else the first free, else slot 3, then connect. Bad input is `bad_value` before anything is touched; a wrong password is `error`, the slot kept (`docs/home-settings.md`) |
| `homes.sync` | `home?` (3ds ds dsi; default the running mode), `phase?` (stop start poll) | `{changed, wifi, baseline, clock, ntp_off, wrote}`: reads back what the home changed (name, birthday, language, colour, saved networks, a clock change at stop/start) with last write wins by stamp; at `start` also writes what the user set (never a default) and the handheld's networks into the home's files. Called by `eternalos-mode` around every switch and by `eternalos-azahar` (`docs/home-settings.md`) |
| `homes.apply` | `home` (a name, e.g. psp), `values` (nickname birthday language colour zone time_format date_format epoch), `mtime?` | `{changed, clock, ntp_off}`: for a home sysbridge cannot read; refused from a guest |
| `homes.cfg` | | `{nickname?, birthday?, lang_id?}`: the name, birthday (`M-D`) and language (the 3DS id) the user set, in the 3DS config's terms; only user-set fields, `{}` when none. Read live by Azahar's CFG service (`docs/home-settings.md`) |
| `homes.cfg_put` | `nickname?`, `birthday?` (`M-D`), `lang_id?`, `mtime?` | `{changed}`: a change made in 3DS System Settings, straight to the store (a language id the store has no name for is dropped); refused from a guest |
| `wifi.connect` / `wifi.disconnect` | `slot` | blocks until link or error |
| `wifi.enable` | `enabled` | drives rfkill |

Errors: `confirm_pending`, `confirm_busy` (On-device confirmation, below), `not_from_guest`, `resume_pending` (OTA `switch`/`apply`/`rollback` while a saved game waits to resume, docs/sleep.md), `bad_request`, `bad_value`, `unknown_cmd`, `internal`, and wifi: `bad_password`, `not_found`, `unsupported` (WPA3 slot),
`rfkill`, `timeout`, `dhcp`, `failed`.

## Guest requests (`via`, `sysbridge/guestpolicy.py`)
A guest is code running inside an emulator: a 3DS title (Azahar's `eos:sb`, only our own titles, `eternalos_sb_policy.h`) or a DS/DSi ROM (melonDS's mailbox, only our own applets, `mailbox_gate.h`). The emulator wraps the guest's line as one JSON string:
`{"via":"3ds"|"ds","line":"<the guest's line, JSON-escaped>"}` (`azahar/overlay/src/core/eternalos/sb_guest.h`), so the guest cannot add or change `via`. sysbridge unwraps it and refuses, for a wrapped request only, with `not_from_guest`:
`dev.password`, `dev.password.new`, and `settings.set` of `dev.ssh.usb`, `dev.ssh.wifi` or `dev.adb.usb` to anything but `false`. A bare line (the overlay, the services, ssh) is unchanged. An envelope with another `via`, no `line`, or a `line` that is not one JSON object is `bad_request`.
With the on-device confirmation wired (always, `sysbridge.main`) a wrapped request for these is not refused: it is held like a bare one (below), because our own Settings applets are the guests that get this far and the Developer page is how a person turns SSH on or reads the password. A wrapped `settings.set` with a key that is not a string is still `not_from_guest`.

## On-device confirmation (SR-06, `sysbridge/confirm.py`)
`/run/sysbridge.sock` is open to every local user, `kiosk` (the emulators) included, so a compromised emulator could ask for the SSH password and turn SSH on. These requests are not applied when they arrive:
`dev.password`, `dev.password.new`, and `settings.set` of `dev.ssh.usb`, `dev.ssh.wifi` or `dev.adb.usb` to anything but `false` (setting what is already on, and turning off, need nothing).
Looked at and left open: `ota.*` (every manifest is signed; no command sets a key or a URL), `connect.*` (its own password; no shell), `reports.auto`, saves, themes, the Homebrew updater.
- The request is held as the one pending confirmation (30 s). The reply is `{"ok":false,"error":"confirm_pending","token":"..","expires_s":30,"message":"Turn on SSH over Wi-Fi? Hold L + R for 2 seconds to confirm, press B to cancel."}`; `message` is the sentence to show. A second sensitive request meanwhile is `confirm_busy` (with the device's sentence as `message`).
- The person holds the chord (default L + R; profile `"confirm": {"chord": [..], "cancel": [..], "label": "L + R", "cancel_label": "B"}` names other keys) for 2 seconds. Only presses made after the request count: keys already down must be let go and pressed again. B (BTN_SOUTH), Back or Esc refuses; 30 s without the chord refuses. Then sysbridge itself applies the held request.
- The app asks `confirm.status {token}` about every 300 ms (the 3DS applet through `app_tick`, the DS/DSi applets through `ui_poll`; model: `sbm_poll_confirm`) and shows the prompt meanwhile. The answer comes once, to the token's holder. `refused` and a lost answer are "Not confirmed. Nothing was changed."; Connect shows "Confirm on the device".
- The keys never come through the socket. `buttons.py` (root) reads the physical inputs, skips every virtual device (a uinput one is under `/sys/devices/virtual`: group `input` may create those and `kiosk` is in it), and writes `<code> <value>` lines to `/run/sysbridge-input.sock` (mode 0600, and `SO_PEERCRED` uid 0 again). No socket command presses a key or confirms.
- Bench: a regular file `/run/eternalos-confirm-bypass`, owned by root and not group/world writable, turns the confirmation off (`tests/lib.sh confirm_off`). `/run` is tmpfs, so no image carries it, and `tools/release check` refuses an image that has it (or `etc/eternalos/confirm-bypass`) unless it is a `DEV_TOOLS` build. A file `kiosk` makes is its own and does not count.


## Settings keys (store schema 1, `/var/lib/eternalos/settings.json`)
`sleep.deep_after_h` int 0-72 (3) · `sleep.deep_on_battery_pct` int 0-50 (10) · `display.brightness` int 1-100 (quick) · `audio.volume` int 0-100 (quick) · `audio.mute` bool (quick) · `time.zone` tz name ·
`ui.appearance` `dark` (default) or `light` for Settings and the overlay · `overlay.enabled` bool, default true · `overlay.hotkey` `default` or a profile `reserved_keys` name · `dev.ssh.usb` bool, default **true** · `dev.ssh.wifi` bool, default **false** · `dev.adb.usb` bool, default **false** (`docs/dev.md`) · `screen.top.mode` / `screen.bottom.mode`
`fit` (default)\|`fill`\|`matched` · `screen.integer` bool, default false (Integer scale; `store` schema 2 migrates `original` -> `fit`, `integer` -> `fit` + `screen.integer`; Matched on one row sets both) · `screen.swap` bool (quick) · `gfx.resolution` `auto`\|`1x`..`4x`. Additive: no schema bump, defaults fill in.
`quick: true` marks what the quick overlay shows (see `settings.schema`). Enum keys reject other strings (`bad_value`). Azahar applies `screen.*`, `gfx.resolution` live (`docs/settings-app.md`).
A file with a newer `schema` is read-only (never overwritten). Older schemas are migrated on load.

## Device profile (`/etc/eternalos/device.json`, sources in `profiles/`)
Screens, inputs, `reserved_keys` (chord names the quick overlay may bind), `battery.path`, `backlight.path`, `audio.backend`, `wifi.interface`. A different handheld = a different file, no code change.

## OTA (`ota.*`, engine in `ota/`, design in `docs/ota.md`)
`hello` reports `ota: true` when `/etc/eternalos/ota.json` exists; without it every `ota.*` command answers `ota_unavailable`.
EternalOS Settings uses these commands for release information, configuration, and rollback. Both menus install through
`update.start` and request a reboot after `reboot_required`.

| cmd | args | result |
|---|---|---|
| `ota.status` | | `ota` (command-set version), `state`, `version`, `build`, `slot`, `channel`, `auto`, `update`, `pending_update`, `can_rollback`, `previous` (`{version,build}` or null), `progress` (`{piece,done,total}` or null), `last_result`, `last_error`, `busy` |
| `ota.check` | | `{available, version, build, notes, released, download_bytes, boot_changed, checked_at}`, or `{available:false}` (`unreachable:true` when the host could not be reached: connection, DNS, timeout, 5xx; a 404/401/403 is plain `{available:false}`; `update.check` turns it into error `check_failed`; `blocked:"too_old"` when the device is below the release's `min_build`). Verifies the signature before using anything |
| `ota.apply` | `switch?` (default true) | Legacy install command. Starts the same worker as `update.start` and returns `{started}`. Poll `update.status`. With `switch:false`, only stage the release and poll `ota.status` for `state:"ready"` |
| `ota.cancel` | | `{}`; the running download stops at the next chunk and can resume |
| `ota.mark_good` | | `{slot,version}`: confirm the running slot. Called by the boot-health timer, not by clients |
| `ota.rollback` | | `{reboot_required:true,slot,version}`: next boot is the previous slot (only when it holds a good image) |
| `ota.channel` | `channel?` (`stable`\|`beta`) | `{channel}` (sets when given) |
| `ota.auto` | `enabled?` (bool) | `{enabled}` (sets when given). On: `maintenance()` fetches and verifies in the background, never switches |

`state`: `idle` · `available` (a newer signed release exists) · `downloading` · `ready` (written and verified, not switched) ·
`reboot_required` (switched; reboot now) · `unconfirmed` (running the new slot, waiting for `mark_good`).
`last_result.kind`: `updated` · `rolled_back` (the new slot failed to boot; `build`, `version`, `reason`) · `rolled_back_by_user`.
`progress.piece`: `system` or `boot`.

OTA errors: `network`, `clock` (TLS certificate date check), `empty_manifest`, `unsigned`, `bad_signature`, `bad_manifest`, `unsupported_format`, `wrong_channel`, `expired`,
`no_boot_for_device`, `nothing_to_apply`, `too_old`, `busy`, `hash_mismatch`, `too_big`, `bad_blob`, `slot_unavailable`,
`nothing_staged`, `no_previous`, `cancelled`, `bootctl_failed`, `bad_config`, `bad_keyfile`, `bad_value`, `ota_unavailable`.

Device files: `/etc/eternalos/ota.json` `{manifest_url:{stable,beta}, pubkeys, release, state_dir?, channel_default?, hosts?, allow_http?, bootctl:{type: android_ab|uboot|fake, targets|root}}`;
`pubkeys` = file of hex ed25519 public keys; `release` = the image's own `{version, build, system_sha256, boot_sha256, boot_rev}`.
`python3 -m ota status|check|apply|rollback|good|channel X|auto on|off` is the same engine for scripts and the boot-health timer.

## Buttons commands (see docs/buttons.md)
`screenshot.take` -> `{path,width,height,cue}`: grim PNG of the whole layout (both 3DS screens) in `screenshots.dir` (device profile, default `/storage/eternalos/screenshots`), shutter cue played if a player exists; error `screenshot_failed`.
`overlay.toggle` -> `{toggles}` and `overlay.state` -> `{toggles}`: the overlay key bumps a counter; the overlay UI watches it. Device profile `buttons` names the `devices/<id>/buttons.toml` the key daemon uses.

## System update glue (`update.*`, `sysbridge/update_bridge.py`, design in `docs/system-update.md`)
Present whenever `ota.*` is (`hello` `ota: true`); otherwise every `update.*` answers `ota_unavailable`. One update runs at a time, whichever
menu starts it (Nintendo's System Update through the NIM HLE, or the ds-os settings app). A second `update.start` while one runs does
not start another: it answers `running:true` with the owner and the same status, so the second menu shows the first one's progress.

| cmd | args | result |
|---|---|---|
| `update.status` | | `{phase, owner, seq, version, build, channel, update, progress, error, last_result, reboot_required}`. `phase`: `idle`, `checking`, `downloading`, `available`, `up_to_date`, `reboot_required`, `error`. `owner`: `"nim"`, `"app"` or null. `progress`: `{done,total,pct}` of the real `ota.stage` download or null. `error`: `{ota, code, result, text}` (see the error table in `docs/system-update.md`). `seq` increases with each new run |
| `update.check` | `source?` | Runs `ota.check` and returns the result and status. If another operation is running, returns `started:false` with the current status |
| `update.start` | `source?` (`nim`/`app`) | Check the release, battery, free space, running game, and pending resume. Back up saves, recheck, then stage and verify the slot. Recheck the session and pending resume before switching. Returns `{started:true,owner,seq}` or `{started:false,running:true,owner,status}` |
| `update.cancel` | | Stops a running update (`ota.cancel`) |
| `update.dismiss` | | Clears a shown `error` or `up_to_date` back to `idle` |
| `update.reboot` | | In `reboot_required`, recheck the running game and pending resume and restart the device. Otherwise returns `nothing_staged` or `busy` |

Errors: the `ota.*` error codes, plus `nothing_staged` for `update.reboot` outside `reboot_required`. Failures during an update are reported in
`status.error`, not as command errors.

## RetroAchievements (`ra.*`, `sysbridge/ra.py`, design in `docs/retroachievements.md`)
`ra.status` -> `{state: signed_in|signed_out, user?, text}` · `ra.login {user, password}` (runs `ra_login.py`, password on its stdin only) -> `{state, user, text}` ·
`ra.logout` -> `{state}`. Errors: `bad_credentials`, `ra_unreachable`, `ra_rate_limited`, `ra_server`, `ra_failed`, `bad_value`, each with a plain-text `message` beside the code (`ra.ERROR_TEXT`, the one table; the applet shows the message, never the code). The DS/DSi applets' `ra.*` is answered by melonDS instead.

## Saves (`saves.*`, `saves/`, design in `docs/saves.md`)
| cmd | args | reply |
|---|---|---|
| `saves.list` | | `{backups:[{id, created, version, kind, files, bytes}], count, summary}` newest first; `summary` = numbered lines for the Saves page |
| `saves.backup` | | `{status:"created"\|"empty", id?, files?, bytes?, message}`; error `no_space` below 2x the saves |
| `saves.restore` | `number` (1 = newest) or `id` | `{restored, safety, message}`; the current saves are kept in a `before-restore` backup first |
| `saves.export` | `id?` | `{root:"transfer", path, size, files, message}` |
| `saves.import` | `path?` (default `saves-import.zip`) | `{imported, safety, message}` |
Errors: `no_space`, `damaged`, `bad_archive`, `not_found`, `busy`, `bad_request`, `saves_unavailable` (no `saves` block in the profile). The update glue backs up the saves before `ota.apply`: errors `saves_no_space` (`052-0942`) and `saves_backup_failed` (`052-0943`).

## Themes (`themes.*`, `themes/`, design in `docs/themes.md`)
Custom 3DS HOME themes. The same commands are the USB bridge's THEMES verb (0x1F); a package arrives in the `transfer` dir first.
| cmd | args | reply |
|---|---|---|
| `themes.list` | | `{ready, reason?, themes:[{id, name, author, description, body_size, bgm_size, has_bgm, has_preview, added, active}], active:{mode:"default"\|"single"\|"shuffle"\|"other", ids}, limits, free_bytes}`; `ready:false` + `reason` (`busy`, `no_home`, `no_theme_extdata`) = activate and reset will fail |
| `themes.install` | `path` (in the transfer dir), `activate?` | `{id, name, already, warnings, activated, activate_error?}` |
| `themes.activate` | `ids` (1 = single, 2..10 = shuffle) | `{mode, ids}`; Azahar must be stopped |
| `themes.reset` | | `{mode:"default"}`; Azahar must be stopped |
| `themes.apply` | `ids` or `reset: true`, `confirm?` | Show a theme now: 3DS HOME idle asks `{needs_confirm, message}` then (with `confirm: true`) restarts HOME; a game open: `game_running`; DS/DSi: written at once. `docs/themes.md` section 3 |
| `themes.apply_pending` | | `{applied, error?}`; called by `eternalos-mode` between a stop and a start |
| `themes.remove` | `id` | `{removed, was_active}`: the library copy only |
| `themes.preview` | `id` | `{root:"transfer", path:"theme-preview.png", size}` |
Errors: `bad_request`, `not_found`, `bad_package` (detail `missing_body`, `bad_body`, `body_too_big`, `bad_bgm`, `bgm_too_big`, `bad_archive`), `library_full`, `no_space`, `busy`, `no_home`, `no_theme_extdata`, `io`, `themes_unavailable` (no `themes` block in the profile). Profile block `themes`: `{azahar, library_dir, transfer_dir?, process?}` (`azahar` and `transfer_dir` default to the `saves` block's).

## Music (bridge request `music.status`, `music/`, design in `docs/music.md`)
Not a sysbridge socket command: a USB bridge request, verb **`MUSIC` = 0x1B**, payload `{"cmd":"music.status"}`; INFO has `music: true` when the device has a library, else the verb is `UNSUPPORTED`. Files go through the bridge files root **`music`**.
Reply (read-only):
```json
{"tracks": 12, "bytes": 52428800, "free_bytes": 3000000000,
 "per_app": {"3ds": {"visible": 12, "skipped": []},
             "dsi":  {"visible": 10, "pending": false, "skipped": [{"path": "Album/x.mp3", "reason": "mp3_not_supported"}]}}}
```
`tracks`/`bytes` = playable files in the library; `visible` = copies currently in that app's folder; `skipped[].reason` = `mp3_not_supported` (DSi), `folder_limit` (over 100 in a folder), `total_limit` (over 3,000); `dsi.pending` = true while the DSi copy differs from the library (melonDS is running, or the next DSi start will apply it). Put refusals: GAME_REFUSED with `unknown_format`, `mismatch`, `bad_name`, `too_deep`, `no_space`.

## app.beat (liveness)

`{"cmd":"app.beat"}` — the emulator sends this every ~3 s from its emulation thread. sysbridge's supervisor arms on the first beat
and restarts `kiosk.service` after `--watchdog` seconds (default 45) of silence, so a hung emulator is recovered while a crashed one
is restarted by systemd (`Restart=always`). Beats from a client that never sent one do not arm anything.

`{"cmd":"app.disarm"}` — `eternalos-mode` sends this after it stops the running emulator and before it starts the next one. The watchdog is then off until the next emulator's first beat, so the old one's last beat cannot time out while a slow-starting Azahar loads HOME.

## Homes (`homes.status`, `modes/common/homes.py`)
No home is required on its own: a home is **enabled** when every file `modes/modes.json` lists for it is on the card (a plain file, plausible size; 3DS: HOME data + keys, checked by `firstboot.py`). Setup needs at least one enabled home (`ready`). DSi shares the DS BIOS, so a missing DS BIOS turns both off. Read from disk on every call: files that just arrived (a USB bridge copy) turn a home on with no reboot.
`homes.status` -> `{"ready": true, "homes": [{"id": "3ds", "label": "3DS", "enabled": false, "missing": ["home", "keys"]}, {"id": "ds", "label": "DS", "enabled": true, "missing": []}, {"id": "dsi", "label": "DSi", "enabled": false, "missing": ["bios9i", "bios7i", "firmware", "nand"]}, {"id": "hb", "label": "3DS apps", "enabled": true, "missing": []}, {"id": "twilight", "label": "TWiLight Menu++", "enabled": false, "missing": ["bios9i", "bios7i", "firmware", "nand", "twilight", "twilight_menu"]}]}` (modes.json order; `twilight` also needs the unmodified release pack under `/usr/share/eternalos/twilight`, roles `image_files`; `missing` are the roles in modes.json `files`). `mode.switch` on a home that is off -> error `home_off`, and `session.mode` is not changed. `eternalos-mode ds|dsi` refuses the same way (exit 2, "DS is off: it needs your own files first (...). Add them from EternalOS Connect."); `--boot` starts the stored last home if it is on, else the first enabled home (3DS, DS, DSi, 3DS apps), else exits 4 (no home has files: the missing-files screen).

## Homebrew Launcher (`hbmenu.*`, `sysbridge/hbmenu.py`, design in `docs/homebrew.md` section 2.1)
The "3DS apps" home (`hb`) boots upstream's `boot.3dsx`; the card copy (`<card>/eternalos/system/hbmenu/boot.3dsx`) shadows the image's factory copy. Updates come only from the signed OTA manifest's `components.hbmenu` (`docs/ota.md`).
- `hbmenu.status` -> `{"installed": "v2.4.4"|null, "source": ..., "available": "v2.4.5"|null, "update": bool, "previous": ..., "running": bool, "summary": "v2.4.4, v2.4.5 ready"}`. `refresh: true` re-reads the manifest first.
- `hbmenu.update` -> `{"version", "message"}`: download, check size, 3DSX magic and sha256, refuse a downgrade, write beside the target, fsync, atomic rename; the previous copy is kept. Errors (`code`): `home_running` (the 3DS apps home is running), `no_update`, `bad_size`, `bad_hash`, `bad_file`, `network`, `write_failed`, `unsafe`, `busy`.
- `hbmenu.rollback` -> restores the previous copy (or drops the card copy to fall back to the image's); `no_previous` when there is nothing to go back to; `home_running` as above.

## First boot (`firstboot.*`, `sysbridge/firstboot.py`, design in `docs/firstboot.md`)
`hello` reports `"firstboot": true`. Without `/etc/eternalos/firstboot.json` the defaults apply (`/storage/eternalos`, `need_mount` true).
`firstboot.status` -> `{phase: install|missing|home, done, installed, home_app, ready, storage, language_pending, progress, install}` ·
`firstboot.files` -> `{ready (at least one home complete), storage, items:[{id, mode, label, required (always false), found}], modes:{id:{ok, missing}}, homes}` (ids `3ds.home 3ds.keys ds.files dsi.files dsi.nand`, and `other.mlc` ("Other system files": the user's own mlc01 folder with the Other Menu and its version data title) only on a device whose profile lists `other-home`, found when that home is enabled, so Connect shows its step only there;
also creates the card folder tree when the volume is mounted) · `firstboot.options` -> `{languages, zones}` · `firstboot.detect_zone` -> `{zone}`
(one HTTP request to a public IP service; empty when offline) · `firstboot.complete {language, zone}` (`bad_value`) · `firstboot.language_take`
-> `{language}` once, then `null` (Azahar, patch 0005) · `firstboot.install` (background; poll `firstboot.status`; `files_missing`) ·
`firstboot.seed_start` -> `{applied, mode}` (once: saves the card's `system/setup.json` `start_home` to `session.mode`; `eternalos-mode --boot` calls it before it reads the mode) ·
`firstboot.complete` also sets `user.language` when the wizard language is one the DS/DSi can show (ja en fr de it es) ·
`firstboot.onboard` -> `{home, state: pending|armed|done|none|null}` · `firstboot.onboard_arm {home}` -> `{onboarding}` (once, the start home only: its work copy marked
"setup not done"; true while its first-run is under way) · `firstboot.onboard_sync {home}` -> `{synced, language?, zone?}` (reads back what the home's own first-run wrote and
pushes it to settings, the clock and Wi-Fi slot 1, once; `docs/native-onboarding.md`). `phase` is never `wizard` any more ·
`firstboot.reset` (also starts onboarding over). Errors: `firstboot_unavailable`, `bad_value`, `files_missing`.

## Audio routing and microphone (`sysbridge/audio.py`)

| cmd | args | result |
|---|---|---|
| `audio.status` | | `jack` (headphones plugged), `output` (`speaker`\|`headphones`), `volume` `{speaker,headphones}`, `mic` `{present,enabled,active,source,input,mode}`, `seq` |
| `audio.events` | `since?` (seq) | `seq`, `events`: `[{seq,type: jack\|output\|mic,value}]` (last 64; poll with the last seq) |

- Jack: input switch `SW_HEADPHONE_INSERT` found by `audio.jack.name` / `.path` in the profile, polled every 0.3 s. Plugged → the profile's `audio.route.headphones`
  mixer commands run, unplugged → `audio.route.speaker`. A jack that cannot be read keeps the last state.
- `audio.volume` (existing) is always the active output's level. Each output keeps its own in `audio.volume.speaker` / `audio.volume.headphones`
  (defaults 50 / 30) and the right one is swapped into `audio.volume` on a route change. `audio.mute` stays global.
- Mic: `audio.mic` (bool, default true) in the store. `mic.present` comes from the profile (`audio.mic.source` null = no mic); `mic.source` is the capture
  source name for the emulator ("" = system default). `active` = present and enabled. An emulator with `active=false` gives the game silence, not an error.
  The mic is opened by the emulator only when a game starts sampling.
- `audio.mic.input` (`device`|`blow`|`off`, default `device`): what a game hears. `mic.mode` is the result: `device`, `blow` (steady noise, works with no mic) or `off`; the master `audio.mic` off or a missing mic (for `device`) gives `off`. `mic.input` is the stored choice. `audio.events` emits `mic` with the new mode.
- 3DS side: Azahar polls `settings.all` / `audio.status`, sets `simulate_headphones_plugged` (DSP `GetHeadphoneStatus`) from `jack`, and picks the
  real (cubeb), static noise or null mic input from `mic.mode` / `mic.source` (`docs/input.md`).
- `motion.status` -> `{available, enabled, port, rotate}`: the profile has an IMU (`motion.iio`), `input.motion` is on, the local DSU UDP port Azahar reads (26760) and the picture rotation. The IMU is served by `sysbridge/motion.py`, not over this socket.
