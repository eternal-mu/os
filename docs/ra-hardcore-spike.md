# RA hardcore spike: DS/DSi through RetroArch + melonDS DS (2026-12-16)

Spike, throwaway scripts in `docs/ra-hardcore-spike/` (they read a private system-files dir and write only under `~/spike-ra`; nothing from there is committed). Background: `docs/ra-hardcore.md` on `origin/eternalos-ra-hardcore-research`.
Rig: RetroArch 1.22.2 nightly AppImage (extracted) + libretro buildbot **melonDS DS 1.4.0** (2026-12-16 nightly), x86_64 Linux, software GL (llvmpipe), melonDS software renderer, JIT off, no audio. Every run inside `unshare -rn` (no network). Screen recorded with ffmpeg x11grab at 20 fps (timing ±0.1 s, ±0.3 s on wall offsets). Kyle's own BIOS/firmware/NAND from the private DS/DSi dir, copied to a private scratch dir, deleted after. Test ROM: our own `gamescart/` homebrew (`eternalos-games-ds.nds`, `-dsi.nds`). **No retail DS game was on this host**, so no retail hash/launch check was possible (see gaps). `classic-consoles` has no RetroArch build pushed; x86 RetroArch used. Screenshots (private, show the user's firmware name and DSiWare): `~/spike-ra/shots/`.

## 1. No content: system menus, handoff, identification
| Question | Result | Evidence |
|---|---|---|
| DS firmware menu with no content | **Works** | `-L melondsds` with no content, `melonds_boot_mode=native`, `console_mode=ds`: real firmware menu (clock, calendar, "no Game Pak"), 60 fps. Needs `melonds_boot_mode=native`; the DS BIOS/firmware go in `system/melonDS DS/{bios7,bios9,firmware}.bin` |
| DSi Menu from NAND with no content | **Works** | `console_mode=dsi`, `native`: DSi boot, health screen (waits for a touch), DSi Menu with the user's installed titles, System Settings opens. Files `dsi_bios7/9.bin`, `dsi_firmware.bin`, `dsi_nand.bin` (DS pair also needed). Boot to health screen ~3.5 s, 60 fps |
| Game started from the menu | **Partly** | With a cart loaded as content and native boot, the DS menu shows it as a tile and a tap starts it (tap to app screen 1.2 s). DSi Menu shows the cart tile and launches it; our unsigned homebrew gets "An error has occurred" (the DSi Menu checks), retail not tested. DSiWare/NAND titles start from the DSi Menu with no content |
| Identified by rcheevos | **Only if it was the content** | No content (DS or DSi menu): the log has **zero `[RCHEEVOS]` lines**, no session, so anything started from the NAND/menu is never identified. With content, RetroArch hashes at load, before the core boots, whatever the boot mode: `Identifying game ... Hashing 352 byte header / arm9 / arm7 / icon -> Generated hash` (native and direct, DS and DSi cart, console 18 for `.nds`). So a cart tapped in the firmware menu IS identified, but only the cart that was passed as content |
| Offline behaviour | Login fails (`No response`), `Load failed (-28): Login required`; hardcore stays "active" in `Load started, hardcore active`. Hash step is reached before the network is needed |

Consequence: the "weird handoff" is not a menu problem. RA needs the game named at launch; a game picked from inside a running DS/DSi menu (without content) can never be hardcore.

## 2. Direct launch, layout, DSi games
| Question | Result | Evidence |
|---|---|---|
| Straight into the game | **Works** | `direct` boot: window up, first core frame ~1.0 s after process start, app screen ~2.6 s (homebrew's own init included), x86 llvmpipe. DSi-flagged homebrew (`console_mode=dsi`, `direct`): same, 2.65 s. Arm64/device will be slower (not measured) |
| Time via the firmware menu instead | Slower | native boot to DS menu ready ~2.7 s, plus tap, plus 1.2 s = ~4 s minimum |
| Two-screen layout on our 2x 640x480 outputs | **Works, one window across both** | Core geometry 256x384 (top over bottom, `Layout 1/2`). Headless sway with two stacked 640x480 outputs as in `docs/screens.md`: a floating, borderless RetroArch window 640x960 at 0,0 puts the top screen exactly on output 1 and the bottom on output 2 (2.5x each, no letterbox, seam on the panel gap). `video_driver=gl` on Wayland needed Mesa software EGL in this host rig |
| But | | The sway `for_window` rule at map time did not stick (RA resized itself to 320x480 and landed off-screen); a post-map `swaymsg '[app_id="com.libretro.RetroArch"] floating enable, resize set 640 960, move absolute position 0 0'` did. App id is `com.libretro.RetroArch`. Bottom-panel touch mapping into the window is **not tested** (headless). Physical bezel gap would need `melonds_screen_gap` or a window larger than the panels |
| DSi-mode games | **Works** | as above. Core limit confirmed: DSi mode **"Core does not support save states"**; DS mode saves a 19 MB state (network `SAVE_STATE`) |

## 3. The handoff, measured
| Flow | What the user sees | Visible gap (x86 measure) |
|---|---|---|
| (i) 3DS HOME tile or Games cart names the game, EternalOS starts RetroArch with it behind the existing Fold transition (`modes.json` `transition`: fade out 250 ms, logo >= 600 ms or until first real frame, fade in 300 ms) | Same as today's mode switch. The cart already asks for `mode.switch --game F --origin dscart`; only the emulator command differs | ~250 + max(600, ~1100 to a lit core frame) + 300 = **~1.7 s**, all under the logo; nothing black visible. Device likely 2-3x longer in the middle, still under the logo |
| (ii) DS/DSi homes run in the RA core, Games cart asks EternalOS to relaunch with the game | Home looks like a stock DS/DSi menu, then a relaunch. Recorded relaunch with no transition: home frame disappears, 1 black frame, **~1.1 s dark RA window**, ~1.1 s core boot frame, app at **~2.2 s** after the old window closed. With the Fold transition it hides the same ~2.2 s | ~2.2 s without transition, ~1.7-2.3 s with it. **No gain over (i)** and the homes lose the melonDS patches: the Games cart showed its "sysbridge unreachable" screen (mailbox missing), and the Settings applet, firmware/NAND sync, battery/volume/clock hooks, `app.beat`, `overlay.state` are all melonDS-patch features. The core has `melonds_homebrew_sync_sdcard_to_host` (a file channel like `req.txt`), untested |

## 4. Overlay and return-to-origin with RetroArch in front
| Thing | Result | Evidence / why |
|---|---|---|
| HOME hold -> `overlay.toggle` | **Reaches sysbridge, shows nothing** | The key daemon (`buttons.py`, evdev grab + virtual keyboard) is emulator independent, so the counter moves. The overlay UI is a Qt popup **inside** the Azahar/melonDS patch (`docs/overlay.md`, `melonds-patch.md`); RetroArch has none |
| HOME tap (virtual B key) | Breaks | melonDS binds B to the DSi power button / HOME; in RA the core has no such binding, so a tap does nothing, and the tap-to-return-to-DSi-Menu behaviour is gone |
| Control channel without a patch | **Works** | RA `network_cmd_enable`: `GET_STATUS` -> `PLAYING <core>,<content name>`, `PAUSE_TOGGLE` paused/resumed, `SAVE_STATE` wrote a state, `QUIT` exited cleanly; `FAST_FORWARD`/`SCREENSHOT` accepted, not asserted. Enough to drive pause, states, ff, screenshot from a separate overlay client (UDP 55355, localhost). Note `GET_STATUS` returns the content name: keep it off logs |
| Return to origin | **Works** | `eternalos-mode return` = process exit + next launch, as now. RA exits cleanly on SIGTERM (content unload, config/saves flushed in the log) and on `QUIT` |
| Hardcore rules the overlay now enforces | Gap | Our load-state/cheat/slow-mo gates live in the overlay and `Client`; in RA they are RA's own hardcore enforcement (needs login, not testable offline). Our overlay rows would have to disable themselves when the emulator is RA |

## Does not work or not tested
- No retail game, so no retail identify/launch (DSi Menu refused homebrew); no RA server, so hardcore enforcement, `rc_libretro_is_system_allowed`, disallowed-settings, and the hardcore badge were never exercised.
- arm64 RetroArch, panel timing on the RG DS, touch mapping on the bottom panel, RetroArch's own joypad autoconfig on our key daemon's devices.
- The DSi menu tile scroll is fiddly via xdotool; no screenshot of the cart tile inside the DSi Menu beyond one run.

## Recommendation
**Flow (i).** Homes stay in patched melonDS. Hardcore on: a launch that names a DS/DSi game (HOME tile, or the Games cart's `mode.switch --game`) starts RetroArch + melonDS DS with that content, `direct` boot, hardcore config, behind the existing Fold transition. No menu handoff exists, because the games are never started from inside a menu. Do not run homes in RA (loses applets and the mailbox for no visible gain).
Pieces: (1) a `ra` launch adapter in `modes/` (config template, core options from our layout/BIOS keys, UA/core name, hardcore flag, SIGTERM return); (2) sway window rule via IPC for the 640x960 floating window and touch mapping; (3) a small standalone overlay client (layer shell, reuse the pure `overlay_model.h` rows) driving RA's network commands, plus a pad/HOME mapping; (4) arm64 RetroArch build on the classic-consoles one, RG DS device check. DSi hardcore has no save states: overlay and sleep must treat DSi games as stateless.
Estimate (`estimate` skill method, work step): 3 runs (adapter + tests, window/overlay, device check), two in parallel: **~5 h median, ~12 h slow case**, plus one 2 h device session; hinges on the classic-consoles RetroArch arm64 build and on RA actually approving EternalOS's launcher for hardcore (our patched melonDS stays softcore either way, ra-hardcore.md option b still runs in parallel).
