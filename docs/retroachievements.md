# RetroAchievements for DS, DSi and PSP games (melonDS, RetroArch and PPSSPP)

3DS (Azahar) is not covered here; the PSP home (PPSSPP) has its own section below. Own integration, no upstream code: `melonds/eternalos/ra_*.{h,cpp}` (about 1,000 lines) + `melonds/patches/0003-eternalos-retroachievements.patch`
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

Hardcore for DS and DSi now runs in RetroArch's approved melonDS DS core, not in our patched melonDS (see "DS and DSi hardcore in RetroArch" below). `RA_HARDCORE_ALLOWED = True` in `sysbridge/schema.py` (mirrored in `modes/common/modelib.py`, a test keeps them equal); set it False and the row disappears and a stored `ra.hardcore` is ignored. The patched melonDS is always started softcore (`ETERNALOS_RA_HARDCORE` and `ETERNALOS_RA_HARDCORE_ALLOWED` are "0"), so the table above describes what its hooks still enforce, not a hardcore path we ship. Hardcore is default **off** (`ra.hardcore`).

## DS and DSi hardcore in RetroArch

Kyle 2026-12-16, option (a) of `ra-hardcore.md`. Pinned core: melonDS DS (JesseTG/melonds-ds) v1.4.0, commit `f394adbacb5722ee97c1b37c8064da9a25818310`, GPL-3.0-or-later, unmodified (no patches; approval is per upstream core). Its cmake fetches eleven libraries; each is pinned by full commit in `retroarch/deps/melondsds/<name>.pin` (melonDS fork GPL-3.0+, libretro-common/fmt/glm/yamc/date/embed-binaries MIT, libslirp BSD-3-Clause, pntr and zlib Zlib, span-lite BSL-1.0) and built with `FETCHCONTENT_FULLY_DISCONNECTED=ON`, so nothing else is fetched. Build options only: OpenGL, tests, sccache and tracy off. All pins are in `licences/source-pins.toml`, so the source release carries them.

**Launch decision** (`dshardcore.engine_for`): RetroArch when `ra.hardcore` is True, `ra.enabled` is on, a valid RA token is stored, `RA_HARDCORE_ALLOWED` is True, and the launch names a real DS or DSi file. Everything else is patched melonDS. The mode stays `ds`/`dsi`; homes, the Games cart, the settings applets, the firmware menu and TWiLight stay on melonDS.

**What the launch writes** (`runtime.Real._write_ds_hardcore`): `retroarch.cfg` (0600, run dir) with the user's token, never the password (`cheevos_hardcore_mode_enable=true`, leaderboards, rich presence), the pad from `modes/common/padmap.py`, Fit/Fill/Integer and the layout (top over bottom, or swapped) mapped to cfg and core options, and `melonDS DS.opt` (direct boot, native BIOS/firmware, software renderer, JIT off, mic, interpolation, host clock, DSi SD card off). The system folder is staged under `<run>/ra-system/melonDS DS/` with symlinks to the same BIOS and firmware our melonDS uses; for DSi, `dsi_nand.bin` links to the **work copy** (`workcopy.py`), never the user's original; a missing work copy refuses the launch. Exit returns to the home it came from through the keeper's HOME handling, same as the classic cores. One borderless floating window spans both panels (single panel: fullscreen).

**Saves, one file per game across both paths.** Our canonical save is `<storage>/eternalos/saves/<mode>/<stem>.sav` (raw bytes). The core exposes the same raw bytes as `RETRO_MEMORY_SAVE_RAM` (melonds-ds `src/libretro/sram.cpp`) and RetroArch writes `<stem>.srm`, so the format needs no conversion (by source reading; a real-cartridge check is on the device list). `save_in` copies the canonical save to a staging folder (`<storage>/eternalos/state/<mode>/ra-saves/`, not the backed-up `saves/`) before launch, `save_out` copies back after exit, with a sha256 marker per game. A newer `.srm` left by a crash comes home first; an empty or missing `.srm` never overwrites a save; if both sides changed, the canonical save wins and RetroArch's copy is kept as `<stem>.sav.ra`. Symlinked canonicals are replaced atomically, never followed.

**Rules enforced while a hardcore session runs** (`launch.json` carries `engine: retroarch, hardcore: true`; `dshardcore.hardcore_session`). Tests: `modes/tests/test_dshardcore.py`, `sysbridge/tests/test_sleep.py`.

| Door | In a hardcore RetroArch session |
|---|---|
| RetroArch load/save state, rewind, slow motion, frame advance, cheats, state slot, menu, network and stdin commands | hotkeys set to `nul`, features off in the cfg |
| keeper `save_state` / `load_state` (overlay, resume) | refused (`hardcore_blocked`); `eternalos-mode state` refuses |
| Sleep-resume (state keeper) | not asked for: sysbridge `Sleeper` writes no marker; timer/manual deep-off stays up, battery/critical still powers off |
| Input injection | only the keeper's HOME/V key taps exist; no replay, macro or memory-peek path exists in this repo (audited) |
| Overlay | `overlay.rows(hardcore=True)`: reply carries `"badge":"Hardcore"`; the rows RA forbids show "Off in hardcore" |
| DS-only game on a DSi console | softcore, rcheevos' rule (unchanged) |

Fast forward stays allowed. In-game the DSi core has no save states anyway (core limit).

**Run in the arm64 VM (Mac, HVF, offline: no network device, fixture token, our own homebrew Games cart as the title, BIOS and firmware from a private folder).** `runtime.Real` chose RetroArch, wrote the cfg, the core options and the staged system folder, started `retroarch -L melondsds_libretro.so` and marked the session hardcore; the window titled "RetroArch melonDS DS 1.4.0" (the pinned core) mapped, the homebrew's first frame drew (screenshot, with the core's own "Layout" text), the process stayed up, and `stop("retroarch")` ended it, brought the save home and cleared the hardcore mark. Two things the VM showed and the code now handles: RetroArch's window `app_id` is `com.libretro.RetroArch` (modes.json said `retroarch`, so the window was never found; it also affects the classic cores), and RetroArch resizes its own window once the core's video starts, so the two-panel sizing is re-sent until it holds (`Real._hold_window`). Panels side by side (as in the VM) use the core's left-right layout, stacked panels top-bottom (`core_options(wide=...)`). Not shown in the VM: the picture across both panels (the second screenshot of the final run showed only the core's text on the second head), DSi mode (needs the 240 MB NAND work copy), a save round trip (a homebrew title has no cartridge save), HOME through the keeper.

**Device checks still open** (no device was used; nothing was sent to RA): the window across both panels and bottom-panel touch on the RG DS; pad and HOME through RetroArch's SDL pad mapping; core accepts the symlinked BIOS/firmware/NAND names; real-cartridge save round trip `.sav` to `.srm` and back; a DSi game; RA's own hardcore indicator and unlock popups (`video_font_enable`, no menu widgets); speed with JIT off and the software renderer; a real RA account session (needs Kyle's go).

## Settings and sign-in

- `ra.enabled` (default on), `ra.hardcore` (default off): `sysbridge/schema.py`, mapped by `modes/common/modelib.py` into the melonDS launch env
  (`ETERNALOS_RA_ENABLED`, `ETERNALOS_RA_HARDCORE`, `ETERNALOS_RA_DIR=/storage/eternalos/ra`). Read at game start.
- Sign-in: the applet sends `ra.login {user, password}` over the melonDS mailbox. melonDS intercepts `ra.*` itself: the password never reaches sysbridge, is held only
  until rcheevos' `login2` answers, is wiped, and only the returned token is stored. Never in a log (`Redact`), never in a bug report: `sysbridge/report.py` scrubs the token
  file's values, `token`/`password` fields and `u=/t=/p=` request parameters (tests: `ScrubRetroAchievements`).
- `ra.status` returns the status object (`state`, `user`, `text`, `game`, `achievements`, `unlocked`, `hardcore`, `softcore_reason`, `offline`, ...), also in `status` under `"ra"`.
- UI: the same rows (Account, Sign in, Sign out, Achievements on/off, Hardcore (DS, DSi) and Hardcore (classic)) end the DS/DSi applets' Controls page and the 3DS applet's Overlay page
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

## PSP (the PSP home on PPSSPP)

Kyle 2026-12-17: the PSP home has RetroAchievements too, with the same sign-in and the same rules as DS and DSi. PPSSPP has its own rcheevos client (`Core/RetroAchievements.cpp`, v2.0.1); we do not add a second one. Patch `ppsspp/patches/0004-eternalos-psp-retroachievements.patch` and `ppsspp/eternalos/ra.h` (pure, host-tested), `ra_host.{h,cpp}` (the PPSSPP side). Nothing here contacts RetroAchievements; PPSSPP's client does that, as upstream.

**One sign-in.** `modes/common/psphome.py` `ra_env` puts three variables in PPSSPP's environment: `ETERNALOS_RA_DIR` (the shared `<storage>/eternalos/ra`), `ETERNALOS_RA_ENABLED` (`ra.enabled`) and `ETERNALOS_RA_HARDCORE` (`ra.hardcore`, and only when `ra.enabled` is on, `RA_HARDCORE_ALLOWED` is True and the shared file holds a valid sign-in). The user name and token are never in the environment, an argument or a config: PPSSPP reads `token.json` itself (`RaInit`, before `Achievements::Initialize`) and never asks for a password. The achievements, hardcore and user-name settings are marked do-not-save in PPSSPP's config, so `ppsspp.ini` carries no copy of them.

**Where PPSSPP keeps the token.** Upstream writes its login token to `ppsspp_retroachievements.dat` next to `ppsspp.ini`. In an EternalOS launch `NativeLoadSecret` and `NativeSaveSecret` send that one secret to the shared `token.json` instead (written 0600 through a temp file and a rename, same bytes as `sysbridge/ra.py` and melonDS, same character rules as `retro.py`), so no second copy exists anywhere.

**Sign-in inside PPSSPP: written back, not blocked.** If someone signs in on PPSSPP's own Achievements screen, rcheevos' `login2` runs in PPSSPP (the password goes to RetroAchievements only and is not kept) and the returned token is stored in the shared file, so the DS, DSi and 3DS homes and the classic cores see the same account. Blocking was the alternative; it would leave a Login button that fails, and the PSP home has no sign-in screen of its own. Sign-out is symmetric: a sign-out in PPSSPP deletes the shared file, and a sign-out in Settings (which deletes it) signs PPSSPP out within about 2 seconds (`RaTick` notices the file is gone and calls `Achievements::Logout`). A running game finishes unsigned; the next unlock is not sent.

**Hardcore rules for PSP** (same table as DS and DSi). PPSSPP already blocks load state (hotkey, pause menu, auto-load, queued operations), undo load, rewind, cheats (`CwCheat`), the freeze frame and slow motion below 100% (`FrameTimingLimit`), and allows saving a state and fast forward (`bAchievementsSaveStateInHardcoreMode` is left at upstream's default). The one rule it lacks is frame advance, which patch 0004 gates (`RaBlockFrameAdvance`, toast "Hardcore is on: frame advance is off."). Hardcore mid-game goes through rcheevos' own reset event.

| Feature | In hardcore | Where |
|---|---|---|
| Save state (write) | allowed | |
| Load state, rewind | **blocked** | upstream `SaveState.cpp`, `EmuScreen.cpp` |
| Cheats | **blocked** | upstream `CwCheat.cpp` |
| Slow motion | **blocked** (never below 100%) | upstream `sceDisplay.cpp` |
| Frame advance | **blocked** | patch 0004, `EmuScreen.cpp` |
| Fast forward, pause | allowed | |
| Sleep-resume state load | allowed, session drops to softcore, next reset or boot restores hardcore | `RaResumeSoftcore`, `RaOnBoot` |

**Overlay.** `sysbridge` marks a hardcore PSP session in `launch.json` (`engine: ppsspp`, `hardcore: true`; `psphome.launch_info`, cleared when PPSSPP stops), and `hardcore_running` then gives `overlay.state` the "Hardcore" badge and "Off in hardcore" on the forbidden rows, same as a hardcore RetroArch session. PPSSPP's own overlay (Resume, Close, the other homes) has no state, cheat or speed rows to grey. The settings row for the switch is still labeled "Hardcore (DS, DSi)" in the applets and also governs PSP; the label and help text change with the next applet regeneration (follow-up).

**Deep-sleep resume** (eternalos-psp-deep-sleep owns `sleep.py` and the state code; this branch does not touch them). The contract: call `EternalOS::RaResumeSoftcore()` (`ppsspp/eternalos/ra_host.h`) right before the resume loads its state. It turns hardcore off for the session (`rc_client_set_hardcore_enabled(0)`); upstream's load gate then lets the load through. The next reset or boot (`Achievements::SetGame`, patch 0004 calls `RaOnBoot`) restores what the launch asked for. Until the deep-sleep branch calls it, upstream's gate refuses a state load in a hardcore PSP session, resume included. `launch.json` keeps saying hardcore after a resume; the overlay then errs on the side of showing the badge.

**Logs.** rcheevos' log callback goes through `RaRedact` (`ra.h`: the stored token and user name, `u=` `p=` `t=` parameters, `"token"` `"user"` `"password"` JSON fields). PPSSPP's own HTTP log lines print URLs only (RA requests are POSTs with the parameters in the body, so no token is in a URL). `sysbridge/report.py` already scrubs the token file's values from bug reports.

**Approval.** Same as melonDS: our PPSSPP build is not an RA-approved client, so RA may downgrade hardcore unlocks to softcore and show an "Unknown Emulator" warning until the approval step in "Approval" below. Casual points need no approval.

**Tests (host only, nothing is sent to RA).** `g++ -std=c++17 -Wall -I ppsspp/eternalos tests/ppsspp/ra_test.cpp -o /tmp/ppsspp_ra_test && /tmp/ppsspp_ra_test` (environment switches, token file read/write/0600/odd characters/sign-out, sign-out polling, hardcore table, the resume-softcore session, redaction). Python: `modes/tests/test_psphome.py` `RetroAchievements` (env, hardcore guards, `launch.json`, overlay badge). Patch 0004 applies after 0001 to 0003 on the pinned PPSSPP commit and `ra_host.cpp` passes `-fsyntax-only` against that tree; the full PPSSPP build and a run on the PSP home are not done on this host (open: a PPSSPP build, a signed-in launch against a local fake RA server through `Achievements host` override, the overlay badge on a device).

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

Text prompt (on-screen keyboard) in the DS applet; `rc_client_can_pause` pause-spam limit in the overlay; leaderboards and rich presence
(rcheevos supports both; not wired); badge image cache check on a device; TLS check on the device image; `ETERNALOS_VERSION` wiring; mailbox `ra.login` end-to-end with a guest ROM (the
headless run proves the same code via the stored token and the unit tests prove the login itself).


The same sign-in and the Achievements and Hardcore rows also cover the older-console games (RetroArch's own client; `docs/classic-consoles.md`, RetroAchievements and hardcore). No live call has been made.
