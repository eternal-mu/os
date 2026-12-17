# Quick overlay

The overlay key pauses the game and shows live settings over the picture on both screens. On by default; **Settings > Overlay** (the
native applet) turns it off. While a game runs the overlay offers only quick live options: full Settings is the applet,
opened from HOME with the game closed, and the overlay never launches it.

## Rows (the approved list, mockup `mockups/overlay/`)
Resume, Save state, Load state (4 slots, each with its time and picture; greyed while nothing is saved), Delete state, Cheats, Fast forward (toggle), Screenshot,
Brightness (Upper/Lower when the schema has per-screen keys), Volume, Screen mode, Internal resolution, Swap screens, Wi-Fi, Sleep,
Return to HOME. Pages of four (3+3 when there are six), D-pad or touch; sliders have five steps; choices and slots open a list; Return
to HOME asks first. No rewind (Azahar has none), no "open full settings" row; RetroAchievements shows only as a progress row in melonDS.

## States and cheats
Rows `state.save`, `state.load`, `state.delete` (kind `slots`) and `cheats` (kind `cheats`) come from `sysbridge/overlay.py`. Pure logic (host-tested in
`tests/azahar/states_cheats_test.cpp`, `overlay_test.cpp`, `tests/melonds/cheats_test.cpp`): `core/eternalos/states_cheats.h` (paths, slot listing, safe delete,
cheat parsing, toggle files, RA gate) and `core/eternalos/overlay_model.h` (the pages). Both overlays share them; only the emulator glue differs.

**Save states.** Four user slots (`OverlayModel::kSlots` = `kUserSlots`), each shown as "Slot 2 · Today 14:05" with the picture on the top screen. Saving over a used slot asks
first; Load asks and closes the overlay; Delete always asks ("This cannot be undone") and an empty slot only says it is empty. Pictures are written next to the state on
Save (melonDS: both screens at 320 px; Azahar: the render window's screenshot). Files live per game, no names:

| | Folder | Slot files | Game id |
|---|---|---|---|
| 3DS | `/storage/eternalos/states/3ds/<title id>/` | Core's own `<TID>.NN.cst`, `<TID>.NN.png` (Core and the sleep keeper only get their StatesDir pointed there when the title starts) | the title id (an installed 3DS game has no file; the index maps it 1:1 to its title id) |
| DS, DSi | `/storage/eternalos/states/<ds\|dsi>/<id>/` | `slotNN.state`, `slotNN.png` | the games index id (`modes/common/modelib.py game_id_of`, written to `launch.json` as `game_id`) |

The sleep keeper's slot (`slot99`, melonDS `ETERNALOS_STATE_SLOT`) is never listed, and `DeleteSlot` refuses it, any slot outside 1..4, an odd system or id, and anything that is not a
regular file (a symlink in a slot position is not followed). With no game id (firmware menu, a file outside the index) melonDS keeps its own state folder and
the list reads it. Old states in the previous folders (`states/<mode>/<rom>.mlN`, `<user>/states/<TID>.NN.cst`) are not shown.
RetroAchievements: loads stay blocked while hardcore is on (in patched melonDS hardcore never starts: DS and DSi hardcore runs in RetroArch, where the overlay shows a "Hardcore" badge and the rows RA forbids read "Off in hardcore", `retroachievements.md`). The PSP home (PPSSPP) takes the same path for sysbridge's rows: a PSP session started with `ra.hardcore` on and a signed-in account is marked in `launch.json` (`engine: ppsspp, hardcore: true`), so `overlay.state` carries the "Hardcore" badge and the rows RA forbids read "Off in hardcore" (`retroachievements.md`, "PSP"). PPSSPP's own pause menu already greys loading a state, cheats and rewind in hardcore; its own overlay (Resume, Close, the other homes) has no state, cheat or speed rows.

**Cheats.** User files, copied in with EternalOS Connect's file manager or USB, in each emulator's own text format; no codes are bundled or fetched:

| | File | Format |
|---|---|---|
| 3DS | `/storage/eternalos/cheats/3ds/<title id>.txt` (Azahar's `CheatsDir` points there; Core loads it at boot) | `[name]`, optional `*citra_enabled`, `*comment`, then Gateway code lines |
| DS, DSi | `/storage/eternalos/cheats/<ds\|dsi>/<game code>.txt` (the 4 characters at 0x0C of the ROM header) | `CAT name`, `CODE 0\|1 name`, then `XXXXXXXX XXXXXXXX` lines (melonDS's cheat editor format; assumed from memory of its source, unverified against the pinned build) |

The overlay lists each cheat with ON/OFF, a tap or A switches it live (Azahar: `CheatBase::SetEnabled`; melonDS: the engine's code list is rebuilt from the switched-on cheats within 100 ms).
The user's file is never written: the switches are saved in `/storage/eternalos/cheats/<system>/.state/<id>.on` (one cheat name per line, so reordering the file keeps them) and apply from the start of the next run.
A missing file or no cheats greys the row ("No cheats for this game."). **RetroAchievements on (any session, softcore too) turns cheats off**: the row greys with "Cheats are off while RetroAchievements is on.", an open list closes, and melonDS's
engine list is emptied (and refilled when RA is off again). Azahar has no RetroAchievements, so the gate is open there.

Not done: Connect has no Cheats folder shortcut yet (the file manager reaches `/storage/eternalos/cheats/` as it is; a shortcut next to Games would make it discoverable, a follow-up for the Connect owner).
Icons reuse the existing set (`states`, `settings`). Not compiled into Azahar or melonDS and not run on a device: see the checklist in `docs/features.md`.

## Switch system (3DS apps and TWiLight homes)
The 3DS apps home (hbmenu) and TWiLight Menu++ have no Settings app, so the overlay offers **Switch system**, a list of every other home from
`homes.status` (a home without its files greyed: "Add its files in EternalOS Connect"), then "Switch to X?" and `mode.switch {mode}`.
Rule: a switch restarts the emulator, so it never happens over a running game. Per home (`switch_rows.h`, host-tested in `tests/azahar` and `tests/melonds`):

| Home | Entry | Why |
|---|---|---|
| 3DS apps (`hb`, Azahar) | shown only while the Homebrew Launcher itself is in front (`hb:ldr` has not chained an app: `Service::HBLDR::Chained()`); hidden while an app or game runs, use "Return to 3DS apps" first | the launcher holds nothing to lose |
| TWiLight (`twilight`, melonDS) | always shown, behind "Your game is saved as a state first": the frontend saves a state to the sleep keeper's slot (`SlotFor(99)`, docs/sleep.md) and only then switches; if the save fails nothing switches and the game goes on | nds-bootstrap runs games inside the same melonDS, so its menu cannot be told from a game |
| 3DS, DS, DSi | none: Settings > Switch System (3DS: About) | their Settings app is one press away and the overlay only exists over a game |

Limit: the TWiLight safety state is written but nothing loads it back automatically yet (no resume marker); it is a net against a mis-press, not a resume feature.

## Help line, restart row, lid (2026-12-17)
- **Help line.** With the overlay open on a two-screen device, the screen without the controls shows the selected row's one-line `help` (`OverlayModel::Describe`). Strings live where the row is made: `sysbridge/overlay.py` for the shared rows, `melonds/eternalos/ds_rows.h` for the DS-only ones (Settings, Return to menu / DSi Menu, Achievements, lid). `tests/melonds/hooks_test.cpp` checks every DS row has a one-sentence line. PSP has one screen, so nothing is shown there.
- **Restart game to apply.** A row flagged `restart` gets "Restart game to apply" right under it, only while its value differs from the one the game started with (`core/eternalos/row_extras.h`, `ApplyRestartRow`). It asks, then the frontend resets the game (`host.restart_game`). No quick row carries the flag yet, so nothing shows today; melonDS does the plumbing, Azahar and PSP only share the model.
- **Lid.** Setting `overlay.lid.close` (default on; Settings > Overlay and a row in the overlay). `sysbridge/lid.py` finds the input device that declares `SW_LID` in `/sys/class/input/eventN/device/capabilities/sw` (not by name or number), reads its present state (`EVIOCGSW`) and the `EV_SW` events, and `power.status` carries `lid` (true = closed). Tests on a fake evdev stream: `tests/unit/test_lid.py`. On: melonDS closes the DS/DSi lid in the game (what the guest reads); Azahar closes the 3DS shell: `ptm:u` GetShellState answers closed and every applet gets SleepQuery, the first ReplySleepQuery gets SleepAccepted, opening sends SleepAwake (SleepCancelledByOpen if nobody answered yet). The state machine is `core/eternalos/lid_shell.h` (host test in `tests/azahar/overlay_test.cpp`); the glue is `azahar/patches/0012-lid-shell.patch`, which applies on top of 0001-0011 on the pin (checked with `git apply`; **not compiled**, the Azahar build needs the Docker image). Off: the game never sees the lid and the system does what it did before. The row shows only where `power.status` has `lid`. PSP has no lid.
- **What the RG DS reports.** Only the card read in this repo: input node `gpio-keys-hall`, switch `SW_LID`, 2026-12-16 (`devices/rgds/buttons.toml`). The repo has no device tree or kernel source, so GPIO and polarity are not confirmed here; the code relies only on the kernel's switch semantics (`SW_LID` 1 = closed).
- **Restart.** `ra.enabled` and `online.ds` carry `restart` in `schema.py` META (both are read only when a game starts, their help says so); nothing else is flagged. melonDS's `restart_game` calls `EmuThread::emuReset()` (not built here). They are not quick rows, so the restart row shows only if a build makes one quick.
- **RG DS steps (not run, no device).** (0) Azahar: close the lid in a 3DS game: the game sleeps (its own sleep handling), `GetShellState` false; open: wakes. (1) `evtest` the `gpio-keys-hall` node: closing the lid gives `SW_LID 1`, opening gives `0`. (2) `loginctl show-session` / `systemd-analyze cat-config systemd/logind.conf` for `HandleLidSwitch`: does the lid already suspend? (3) With a DS game running and the setting on, close the lid: the game sleeps, the system stays awake; open: it wakes. (4) Turn the setting off in the overlay: close the lid and get the same result as before this change (system sleep if logind suspends, nothing otherwise). (5) Confirm the row is on by default after a factory reset.

## How it is built
| Piece | File | Notes |
|---|---|---|
| Rows from the schema | `sysbridge/overlay.py`, command `overlay.rows` | Built from `quick` flags and `ACTIONS` in `schema.py`; a key the schema flags `quick` appears with no code change. Screen mode and resolution are shown through `EXTRA_QUICK` because the schema does not flag them yet; `audio.mute` is hidden (not in the approved list) |
| Trigger | `.../overlay_trigger.h` (`ToggleWatcher`) | Pure. The key is not ours: the system-key daemon (`sysbridge/buttons.py`, `devices/<id>/buttons.toml`; button decision: system actions never use game buttons, the overlay is HOME held 1 s) sends sysbridge `overlay.toggle`; the frontend polls `overlay.state` (150 ms) and a rise of the counter toggles the overlay. The first reading is a baseline, a counter that goes backwards (sysbridge restart) is re-baselined, and while `overlay.enabled` is false presses are swallowed, not replayed |
| Row model | `.../overlay_model.h`, `overlay_json.h` | Pure and portable (a melonDS build reuses it): rows in, buttons/touch in, `Effect`s out (set a key, run a sysbridge command, a native action, close) |
| Look | `.../overlay_style.h` | `Style3ds()`: palette (EternalOS, dark and light from `ui.appearance`), radii, spacing, fonts, layout per screen. A DS or DSi mode adds its own `Style` |
| Drawing + glue | `azahar/overlay/src/citra_qt/eternalos_overlay.cpp`, `eternalos_overlay_icons.h` (generated from the mockup's Lucide icons by `tools/gen-overlay-icons.py`) | One frameless tooltip-type (Wayland `xdg_popup`) window per Azahar window; a transient top-level never got a configure from cage and drew nothing (top: status card; bottom: controls, touch), a single window with both halves in single-window layouts |
| Hooks in Azahar | `azahar/patches/0004-overlay.patch` | `GMainWindow::InstallEternalOSOverlay()` (pause/resume with the volume muted, save/load state, turbo, screenshot, HOME press), Qt6::Svg |

## Behaviour
- The toggle pauses with Azahar's own pause (`OnPauseGame`), mutes Azahar's volume while paused and restores it on resume; closing (the same key, or B) resumes exactly there.
- Every change goes through sysbridge `settings.set` / `wifi.enable` / `power.sleep` and applies live (the screen mode, swap and resolution change behind the panel through the existing display service).
- Keys the overlay swallows never reach the game; the overlay takes keys with an application-level filter (a popup has no keyboard focus), and the release of a key pressed before opening still reaches the game so nothing sticks on resume.
- Navigation: the user's own keyboard bindings for A/B/D-pad plus arrows, Enter and Esc/Backspace; controller buttons are polled from the 3DS profile's bindings.

## The key per device
Not in this repo's overlay code: `devices/<id>/buttons.toml` of the system-key daemon (branch `eternalos-sys-buttons`) maps each device's physical key(s) to `overlay`. The overlay only needs `overlay.toggle` to arrive.
`overlay.hotkey` in the schema is no longer read by the overlay (the daemon's profile decides); `overlay.enabled` still is.

## HOME cycle (Azahar APT, verified in the Mac VM, Azahar 2127.1.1 + patches 0001-0004, 2026-12-15)
With the HOME Menu as the boot title (what EternalOS runs) Azahar already does the whole 3DS applet cycle; **no Azahar patch is needed**. A HOME press is the
`HomeButtonSingle` notification from `AppletManager::ButtonUpdateEvent` (keyboard binding of the HOME button, qcode `b`, or the HID input override that the
overlay's "Return to HOME" sets for 300 ms: same `home_button->GetStatus() || input.home` edge, so the overlay needs no change). It only fires once the HOME
Menu applet has registered, which is the case whenever HOME is the boot title and never when a game is started directly with `azahar -f`.

| Step | Verdict | Evidence (APT log at Debug; shots in the run's `shots/`) |
|---|---|---|
| a. HOME press during play: game suspended, HOME on both screens | works | `PrepareToJumpToHomeMenu`, `SendParameter` signal 0x10 to HOME (RequestForSysApplet), `JumpToHomeMenu`, signal 0xB to HOME, `GetCaptureInfo`; top screen is the dimmed capture ("Suspended Software" panel), bottom is the tile page with the game's tile marked suspended and Close / Manual / Resume; the capture does not change over 3 s |
| b. Resume (button and second HOME press) | works | `PrepareToLeaveHomeMenu`, `LeaveHomeMenu`, signal 0xB to the game; the same scene continues (file-select background moves again, differing pixels 8000-8300 per 3 s) |
| c. Close + confirm | works | confirm box "Would you like to close this software?", then `OrderToCloseApplication` (signal 0xC), `PrepareToCloseApplication return_to_sys=true`, `CloseApplication` (signal 0xA); HOME back on the plain tile page, tile shows Open, Azahar keeps running |
| d. HOME while the game blocks HOME (saving) | not testable here, nothing to patch | Blocking is done by the game's own applet library: Azahar only delivers `HomeButtonSingle` and the game decides whether to act on it. The test game has no reachable blocked moment (a HOME press while a new file was being created was honoured); not faked |
| relaunch after Close | works | second `PrepareToStartApplication` of the same title, game runs again |

Notes: HOME shows a first-time "Software suspended" box (A to dismiss) and, after returning to the tile page, notification pop-ups (B or A); they eat input
until dismissed. `unimplemented 'UpdatePlayingGame' / 'UpdateGameMode' (frd:a)` on Close is harmless (friends-list presence).
`tests/home-cycle.sh` drives this cycle in the VM (the game's tile is touched and the launched title id is checked in the APT log). It needs the primed VM state and 6 GB guest RAM (docs/mac.md "Primed state for tests/home-cycle.sh"): the game is found from the installed title list, no pop-ups appear, 5 of 5 runs green in about 6 min. Overlay path: the row was not clicked
through in the VM (the image built for the check had the overlay, row order and `host.return_home` are as above).

## Not done / limits
- Needs the `overlay.toggle` / `overlay.state` commands of `eternalos-sys-buttons`; on a sysbridge without them the overlay never opens.
- Per-screen brightness: the schema has one `display.brightness`; per-screen rows appear as soon as `display.brightness.top/bottom` exist.
- Save-state thumbnails are separate png files next to the state (Azahar's own states carry none); a state saved elsewhere has none.
- Fast-forward hold key and the "Return to HOME" close semantics: Return to HOME presses HOME for the game (the HOME Menu opens, game suspended).
- Brightness cannot be seen in the VM (no backlight); the stored value and the slider are checked instead.
- Fonts: Outfit and Inter are not in the image; the overlay falls back to DejaVu Sans.
