# RetroAchievements for DS and DSi games (melonDS modes)

3DS (Azahar) is not covered. Own integration, no upstream code: `melonds/eternalos/ra_*.{h,cpp}` (about 1,000 lines) + `melonds/patches/0003-eternalos-retroachievements.patch`
(99 lines). Upstream PR melonDS-emu/melonDS#2529 was read for hook points only. We open nothing on that repo.

## Pieces

| File | What |
|---|---|
| `melonds/fetch-rcheevos.sh`, `melonds/PIN` | rcheevos **v12.5.0** (MIT), commit `1433173220a7eaede6a9ed7a18e94117be1821e0`, tarball sha256 `e6df83de4e18f0a19206e711e1e589624dcfcf6bf529c14f6dd2bb2d1ced983f`. Fetched at build time (cache `~/.cache/eternalos/rcheevos`), sha256 checked every run, never committed |
| `ra_rules.h` | hardcore rule table, DS vs DSi console rule, user agent, log redaction (pure) |
| `ra_token.h` | token file: `<ETERNALOS_RA_DIR>/token.json`, mode 0600 (temp file + rename), refuses odd characters, sign-out deletes it |
| `ra_mem.h` | RA address map: main RAM at 0 (4 MB DS, 16 MB DSi), ARM9 DTCM at 0x1000000 |
| `ra_client.{h,cpp}` | `rc_client` wrapper: HTTP queue, login, identify, frame/idle, offline retry, hardcore rules. No Qt, host-tested against a fake server |
| `ra_hooks.{h,cpp}` | the melonDS side: Qt network thread, ROM change detection, one `Frame()` per emulated frame (`NumFrames`), `Idle()` while paused, toasts, `ra.*` mailbox commands, status JSON |

Hooks used: memory read callback (`ReadMem` over `MainRAM`/`ARM9.DTCM`), `rc_client_do_frame` per frame, `rc_client_idle` while paused, identify on cart change
(`rc_client_begin_identify_and_load_game`, RA's DS hash), `rc_client_reset` on guest reset, unload on cart removal, `rc_client_set_hardcore_enabled`.
Patch 0003 gates: `EmuInstance::loadState`, `undoStateLoad`, `enableCheats`, slow-mo and frame step in `EmuThread`, and `reset()` -> `OnReset()`.

## Hardcore rules (what the code enforces; RA: docs.retroachievements.org/general/hardcore-compliance-requirements)

| Feature | In hardcore | Where |
|---|---|---|
| Save state (write) | allowed | |
| Load state / undo load | **blocked** (toast "Hardcore is on: ...") | `EmuInstance::loadState`, `undoStateLoad` gate; ctl replies `hardcore_blocked` |
| Cheats | **blocked**, loaded cheats cleared when hardcore turns on | `enableCheats` gate + `Tick` |
| Slow motion, frame advance | **blocked** | `EmuThread` gates |
| Rewind | blocked (melonDS has none) | rule table |
| Fast forward | allowed (RA FAQ / rcheevos wiki) | |
| Pause | allowed; the pause-spam limit (`rc_client_can_pause`) is wired in the client but not yet enforced by the overlay (follow-up) | |
| Hardcore turned on mid-game | the game is reset first (`rc_client_set_hardcore_enabled` + reset, once) | `Client::Reset` |
| Sleep-resume state load (keeper) | allowed, session drops to softcore, then a reset restores hardcore | `resume_load` |
| DS-only game on a DSi console | softcore (rcheevos' rule) | `HardcorePossible` |
| Hardcore not signed in / no points game | gates open (nothing to protect) | `Client::Allow` |

Hardcore is **off and hidden in this release** (softcore only, Kyle 2026-12-16): `RA_HARDCORE_ALLOWED = False` in `sysbridge/schema.py` (the `ra.hardcore_allowed` flag, mirrored in `modes/common/modelib.py`, passed to melonDS as `ETERNALOS_RA_HARDCORE_ALLOWED`) removes the row, and the client ignores any hardcore request, including a stored `ra.hardcore`. Save states, rewind and fast forward stay allowed. The rest of this section describes the hardcore rules for when the flag is turned on. Hardcore is default **off** (`ra.hardcore`). The setting's help text says points count as hardcore only after RA approves the client.

## Settings and sign-in

- `ra.enabled` (default on), `ra.hardcore` (default off): `sysbridge/schema.py`, mapped by `modes/common/modelib.py` into the melonDS launch env
  (`ETERNALOS_RA_ENABLED`, `ETERNALOS_RA_HARDCORE`, `ETERNALOS_RA_DIR=/storage/eternalos/ra`). Read at game start.
- Sign-in: the applet sends `ra.login {user, password}` over the melonDS mailbox. melonDS intercepts `ra.*` itself: the password never reaches sysbridge, is held only
  until rcheevos' `login2` answers, is wiped, and only the returned token is stored. Never in a log (`Redact`), never in a bug report: `sysbridge/report.py` scrubs the token
  file's values, `token`/`password` fields and `u=/t=/p=` request parameters (tests: `ScrubRetroAchievements`).
- `ra.status` returns the status object (`state`, `user`, `text`, `game`, `achievements`, `unlocked`, `hardcore`, `softcore_reason`, `offline`, ...), also in `status` under `"ra"`.
- UI: the same four rows (Account, Sign in, Sign out, Achievements on/off; no hardcore row) end the DS/DSi applets' Controls page and the 3DS applet's Overlay page
  (its counterpart of Controls; the home stays 7 tiles). One definition: `RA_ROWS` in `sysbridge/schema.py`. Sign in asks for the user name then the password with the
  applet's text prompt (3DS: the software keyboard, `settings-app/3ds/source/main.c`); Sign out asks first. The DS applet has no text prompt yet, so Sign in cannot be
  completed there until an on-screen keyboard is added to `settings-app/nds/source/ui.c`; tokens can be tested by placing `token.json` by hand.
- 3DS applet account (no melonDS runs there, so sysbridge answers `ra.*`): `sysbridge/ra.py`. `ra.status` and `ra.logout` read and delete `$ETERNALOS_RA_DIR/token.json`, the file
  melonDS reads; `ra.login {user, password}` runs `sysbridge/ra_login.py` with both on its stdin only (never argv, environment, disk or a log), the same `login2` request
  melonDS makes (`EternalOS-sysbridge/<version> (Linux)`), writes the token file 0600 through a temp file and a rename, and prints only the user name. sysbridge drops the password
  right after the pipe write; the token never goes back to a client. A refused sign-in keeps any existing token. Errors: `bad_credentials`, `ra_unreachable`, `ra_rate_limited`, `ra_server`, `ra_failed` (text in `ra.ERROR_TEXT`).
  Tests (`tests/unit/test_ra.py`, 11) use a local HTTP stub only; nothing has been sent to RetroAchievements.
- Overlay: an inert `Achievements 3/12` row (`ra.progress`) while signed in with a known game; unlock/info toasts at the top of the top window (EternalOS style). Badge icons are not
  bundled; downloading and caching badge images on the data partition is wired for toasts through `Net::Fetch` but is unverified on a device.
- Offline: unlocks queue inside rcheevos and are retried; no network never blocks or crashes (tested: `no-network never hangs`).
- Network needs TLS in the guest image (Qt's network TLS backend / libssl). Not verified on a device.

## Approval (hardcore points need RA to approve the client; nothing has been sent to RA)

- Client user agent (stable, unique): `EternalOS-melonDS/<version> (Linux) rcheevos/12.5`. `<version>` comes from `ETERNALOS_VERSION` (not set by modelib yet: it falls back to `0.1.0`; wire the
  image version in before applying).
- Until approved, RA silently downgrades hardcore unlocks to softcore and shows an "Unknown Emulator" warning. Casual (softcore) needs no approval. RA also takes casual-only client
  registrations by message.
- RA's process (from their hardcore compliance page): the client must have been publicly available for about six months, then Kyle messages RAdmin on the RA site (not a GitHub issue) with
  the user agent string, the minimum compliant version, and links: site, source repository, download, privacy policy, FOSS licences, how it is funded/monetised. Needed before applying:
  a public privacy policy page and the licence list (the system's Licences page already lists melonDS; add rcheevos MIT), and a statement of the minimum compliant version.
- Before approval the hardcore toggle can stay available (it only produces softcore points); consider hiding it if that confuses people.

## Tests

| What | Run | Count |
|---|---|---|
| core against a fake server (login stores token not password, wrong password, stored/revoked/offline token, sign-out, identify by independent hash, unlock from fake RAM, softcore/hardcore, gate table, mid-game hardcore reset once, DS-on-DSi, resume, offline queue then flush, no-network, memory map, token store, redaction, user agent) | `tests/melonds/run-ra.sh` | 108 |
| ctl parse (`ra hardcore`, `ra fake`) and the progress row | `tests/melonds/run.sh` | 158 (with the other hooks checks) |
| scrubber drops the token | `python3 -m unittest tests.unit.test_report` | 5 new |
| modelib env mapping | `modes/tests/test_modes.py` | 4 new |
| DS page table | `tests/unit/test_ds_applet.py` | page + keys |
| patched melonDS, headless, homebrew + fake RA server: frame hook, stored-token sign-in, identify, unlock from guest RAM, toast, hardcore refuses a state load, token not in logs | `melonds/build-linux.sh` then `tests/melonds/headless-ra.sh` | 12 |

`headless-ra.sh` needs docker (the Linux build image) and about 30 s. Real account check (test account, login only) done once by script, not through melonDS.

## Follow-ups

Text prompt (on-screen keyboard) in the DS applet; hardcore toggle row in the overlay; `rc_client_can_pause` pause-spam limit in the overlay; leaderboards and rich presence
(rcheevos supports both; not wired); badge image cache check on a device; TLS check on the device image; `ETERNALOS_VERSION` wiring; mailbox `ra.login` end-to-end with a guest ROM (the
headless run proves the same code via the stored token and the unit tests prove the login itself).


The same sign-in and the Achievements and Hardcore rows also cover the older-console games (RetroArch's own client; `docs/classic-consoles.md`, RetroAchievements and hardcore). No live call has been made.
