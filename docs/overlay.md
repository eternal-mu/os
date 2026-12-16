# Quick overlay

The overlay key pauses the game and shows live settings over the picture on both screens. On by default; **Settings > Overlay** (the
native applet) turns it off. While a game runs the overlay offers only quick live options: full Settings is the applet,
opened from HOME with the game closed, and the overlay never launches it.

## Rows (the approved list, mockup `mockups/overlay/`)
Resume, Save state, Load state (3 slots, each with its time; greyed while nothing is saved), Fast forward (toggle), Screenshot,
Brightness (Upper/Lower when the schema has per-screen keys), Volume, Screen mode, Internal resolution, Swap screens, Wi-Fi, Sleep,
Return to HOME. Pages of four (3+3 when there are six), D-pad or touch; sliders have five steps; choices and slots open a list; Return
to HOME asks first. No rewind (Azahar has none), no RetroAchievements, no "open full settings" row.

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

## How it is built
| Piece | File | Notes |
|---|---|---|
| Rows from the schema | `sysbridge/overlay.py`, command `overlay.rows` | Built from `quick` flags and `ACTIONS` in `schema.py`; a key the schema flags `quick` appears with no code change. Screen mode and resolution are shown through `EXTRA_QUICK` because the schema does not flag them yet; `audio.mute` is hidden (not in the approved list) |
| Trigger | `.../overlay_trigger.h` (`ToggleWatcher`) | Pure. The key is not ours: the system-key daemon (`sysbridge/buttons.py`, `devices/<id>/buttons.toml`; button decision: system actions never use game buttons, the overlay is HOME held 1 s) sends sysbridge `overlay.toggle`; the frontend polls `overlay.state` (150 ms) and a rise of the counter toggles the overlay. The first reading is a baseline, a counter that goes backwards (sysbridge restart) is re-baselined, and while `overlay.enabled` is false presses are swallowed, not replayed |
| Row model | `.../overlay_model.h`, `overlay_json.h` | Pure and portable (a melonDS build reuses it): rows in, buttons/touch in, `Effect`s out (set a key, run a sysbridge command, a native action, close) |
| Look | `.../overlay_style.h` | `Style3ds()`: palette (upstream, dark and light from `ui.appearance`), radii, spacing, fonts, layout per screen. A DS or DSi mode adds its own `Style` |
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
- Save-state thumbnails: Azahar's states carry none; slots show their time only.
- Fast-forward hold key and the "Return to HOME" close semantics: Return to HOME presses HOME for the game (the HOME Menu opens, game suspended).
- Brightness cannot be seen in the VM (no backlight); the stored value and the slider are checked instead.
- Fonts: Outfit and Inter are not in the image; the overlay falls back to DejaVu Sans.
