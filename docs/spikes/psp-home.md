# PSP home: PPSSPP booting the real XMB (spike, 2026-12-17)

**Verdict: YES on x86 (Deck).** PPSSPP v2.0.1 boots the real PSP system menu (XMB, `vshmain.prx`) from a flash0 that it installs itself from the user's own official updater. It is not HLE: the firmware's own shell, fonts, icons, wallpaper, Game list and Saved Data Utility run. A game launched from the XMB runs and, when it exits, the XMB comes back. **Product mode: 3 work step plus 1 hardware run** (small to medium; no deep emulator patch needed, only the same mode-manager seams the Other home uses). ARM64 is plausible but not run here.

Files used: the user's own updater EBOOT.PBP (firmware 6.61), from `~/private/psp-vita/`. Nothing from it is in this repo, a commit, a log or a screenshot in the repo. Captures live in `~/private/psp-spike-shots/` only. Scratch copies were deleted at the end.

## Setup (Deck, SteamOS, gamescope nested headless)

- Emulator: Flathub `org.ppsspp.PPSSPP` v2.0.1 (user install), SDL frontend, Vulkan on RADV VANGOGH. Run inside `gamescope --backend headless -W 960 -H 544 -- …`.
- Capture: an X-root grab of a nested gamescope is black for Vulkan windows, so the frames come from PPSSPP's own `--screenshot-save=FILE --screenshot-delay=N` (it saves the real framebuffer then exits). Keys come from `xdotool key` into the nested X. Mouse clicks via `xdotool click` killed the nested gamescope (libei), so keyboard only.
- The flatpak's own sandbox lacks `strace` and the binary needs the sandbox's glibc, so it is always run as `flatpak run --command=/app/bin/PPSSPPSDL`.

## Install the firmware (documented way, works)

PPSSPP v2.0.1 has a Firmware screen (`--start-screen=firmware`): **Install PSP firmware update** → pick the updater EBOOT.PBP → confirm screen reads "PSP™ Update ver 6.61" → **Install**. Result: "Installed! 6.61 - 330 files" into `<memstick>/PSP/NAND/flash0` and `flash1`, no external tool. Then **Launch XMB**, or on the command line `PPSSPPSDL --vsh` (`--nand=DIR` chooses a different dir holding `flash0/` and `flash1/`).

- The file picker is `pfd`, which shells out to `zenity`. To drive it headless I put a stand-in `zenity` first in the sandbox `PATH` (`docs/spikes/psp-vita-scripts/fakebin/zenity`, answers with the updater path). A product mode would pass the path itself (`--unpack-updater` exists in headless builds; not tried) or reuse the installer's code.
- Keyboard focus on those screens starts on nothing: the first arrow key lands on the Back button, so reaching Install took `Right Right Down` (Install button), `Return`, then `Down Down Return` on the confirm screen. A product mode must not depend on this: provision by file copy or CLI.
- I first extracted flash0 with an open-source updater extractor (GPLv3, built from source) before finding the built-in installer. Both gave a bootable flash0; only the built-in route is needed, and it removes any key tooling from the product. Not recommended to ship the extractor.
- Gotcha that cost 20 min: PPSSPP also has a `PSP/flash0` dir, but that one is for fonts only. Modules are loaded from `PSP/NAND/flash0` (or `--nand`). With only fonts there, `--vsh` stops with `OpenFile('/kd/vshbridge.prx'): FAILED, 2` and ~180 unresolved `scePaf`/`sceVshBridge`/`sceVshCommonUtil` imports.

## What boots

| Step | Result |
| --- | --- |
| `PPSSPPSDL --vsh` | Real XMB at 6.61. Wallpaper in ~3 s, icons and clock by ~8 s (screenshots at 3, 5, 8, 14, 22 s after the core is ready). A "Game disc read error: ISO corrupt" toast shows for the first seconds because no disc is mounted (suppress in the fork or mount a dummy). |
| Navigation | Keyboard works: arrow keys move the XMB; **Z = Cross (confirm)**, **X = Circle (back)** under PPSSPP's default map. Right ×2 / Down moved to the PlayStation Network column and its items. A Deck gamepad was reported by SDL but was not exercised. |
| Game list | Game → Memory Stick lists `PSP/GAME/*/EBOOT.PBP` with title from `PARAM.SFO`. |
| Launch | Confirm on an entry boots it ("Booted …/PSP/GAME/SPIKEHB" in the log; the cube demo from the open `pspautotests` repo drew its frame). PPSSPP re-boots its core for the title. |
| Exit → home | When the title exits, PPSSPP boots `vshmain.prx` again (log shows the second `Booted …/vshmain.prx` ~0.6 s later) and the XMB is back on screen at the same Game column. This is the "home" return the Other spike had to patch in. |
| Real assets | Everything on screen is from flash0: `ltn*.pgf` fonts, the red wave wallpaper, the XMB icons and strings (`vsh/resource/*.rco`), clock. Sounds not captured (headless, no audio device). |

Homebrew tile notes (for the game index): a PBP made from a plain PRX/ELF launches, but the XMB first refused it ("The data is corrupted") until `PARAM.SFO` also had `DISC_VERSION` and `REGION`. Required keys that worked: `BOOTABLE=1, CATEGORY=MG, DISC_ID, DISC_VERSION, PARENTAL_LEVEL, PSP_SYSTEM_VER=1.00, REGION=32768, TITLE`. `psp-mkpbp.py` builds one. PPSSPP patches the XMB's DISC_ID / `~PSP` header checks itself (`ApplyVshHomebrewPatches`), so unsigned homebrew and ELF EBOOTs list and launch. ISOs in the games folder also show in the XMB list (its `XmbDiscImageSource` setting).

## Performance on the Deck (upper bound)

At the idle XMB the PPSSPP process held **15.3–17.6% of one logical CPU** (six 3 s `ps` samples; the Deck has 8) and 243 MB RSS, default JIT, internal resolution 1×. The XMB's own clock advanced in real time. A frame-rate counter is not in PPSSPP's saved screenshots, so no FPS figure; a 60 fps XMB at that CPU cost is the expectation, to confirm with the HUD on a visible window.

## Touch

The XMB has no touch UI (the PSP had none) so there is no "front screen" question. PPSSPP's SDL build turns a touch into a mouse click, which the XMB ignores. A product mode needs touch→button mapping in the overlay (Right/Down/Cross/Circle zones or swipe→D-pad), as the DS homes do for their own gaps. Not built here.

## What a product mode needs

| Piece | Size | Notes |
| --- | --- | --- |
| Pin and package | S | Pin a PPSSPP release (v2.0.1 or newer; Flathub also ships aarch64). Provision `flash0/flash1` from the user's updater through the Firmware screen's code, or copy-in, without any key tooling. Add the boot line `--vsh --nand=DIR` to a `modes/` entry; hide the no-disc toast. |
| Game tiles | S–M | Write a PBP + `PARAM.SFO` per installed PSP title into `PSP/GAME/<id>/` (keys above), icons from our index; refresh and saves under `PSP/SAVEDATA`. Verify the XMB re-scans on return. |
| Control, Close, overlay | M | One-line control socket and liveness like the melonDS/Azahar patches; Close = stop the process and return to the mode manager (the XMB exit/return loop is already native, so only the cross-mode Close needs a hook). Single-screen overlay for Resume/Close/switch home. Touch→button zones. |
| ARM64 / devices | ? | PPSSPP has an arm64 JIT and an official Flathub aarch64 build. The VSH path is generic core code, so it should carry over, but it was not run here (Deck only). **RG DS class** (low-end ARM) is unproven: the XMB cost 15–18% of one Deck core, so likely fine; verify on hardware. **Duo on Android**: PPSSPP's Android port needs the same `--vsh`/NAND provisioning through its own file layout. |

Estimate: **3 work step** (provision+mode, tiles+index, control/overlay/touch), then one hardware run per device class. About 6 h median / 10 h slow case on the critical path using the Other spike's per-run planning numbers (139 min median, 244 min slow case).

## Not done / open

- Gamepad (as opposed to keyboard) and touch not exercised; XMB audio not captured; FPS not read.
- `--unpack-updater` (headless-only) not tried; only the UI installer was.
- The fallback ("PPSSPP's own game list styled by us") was not needed.
- Online items (Store, Network, browser) need networking the XMB cannot get offline; out of scope.

## Reproduce

`docs/spikes/psp-vita-scripts/`: `psp-runui.sh` (Firmware screen driven by keys, fake `zenity`), `psp-runvsh-keys.sh` (boots `--vsh`, injects keys, saves PPSSPP's screenshot), `psp-perf.sh` (CPU samples), `psp-mkpbp.py` (homebrew PBP builder). Paths assume `~/private/psp-spike` and `~/private/psp-vita`.

## Run 1 results (provision, mode, control, Close, overlay)

Behind the device gate: a device whose `devices/<dev>/device.json` `capabilities` lists `psp-home` (the Deck) gets the home, its tile, its Settings row and PPSSPP in its image. The RG DS lists it (Kyle 2026-12-17: no technical blocker there); that one line in `devices/rgds/device.json` is the switch, and the FAQ line on the PSP update file (`docs/user/faq.md`, block `home:psp`) goes with it (`tools/home_gate.py`, `tests/unit/test_homes_gate.py`).

- Build: `ppsspp/build.sh` pins v2.0.1 (`ppsspp/PIN`), applies `ppsspp/patches/` strictly, copies `ppsspp/eternalos/` into `UI/eternalos`, builds in a Debian trixie container (podman on the Deck). Outputs `PPSSPPSDL`, `PPSSPPHeadless` and `assets`.
- Firmware: `modes/common/psphome.py` stages the user's own updater with PPSSPP's own installer (`PPSSPPHeadless --install-firmware`), requires a complete tree, then swaps it in with rollback. It only deletes a directory that carries its marker or is empty.
- Control: `ppsspp/eternalos/` is a one-line socket (`status`, `ping`, `quit`, `overlay open|close|toggle`), a status file, `app.beat` and `mode.switch`/`mode.return` to sysbridge, and the overlay popup (Resume, Close, Switch to <home>). Host test: `tests/ppsspp/ctl_test.cpp`.
- Deck proof (nested headless gamescope, Vulkan): updater installs, second start is a no-op, XMB runs at 60 fps with no disc toast, every control verb answers, the overlay opens and closes, `quit` exits the process. Captures are in `~/private/psp-home-shots/` only.
- Not run: the arm64 VM, and the whole mode manager chain on a real image (no sysbridge in the nested session, so the Switch rows were not shown).

## Run 2 results (game tiles, narrowed toast, network and shared settings)

- **Tiles** (`modes/common/psptiles.py`, tests `modes/tests/test_psptiles.py`). Each PSP title in the Games index (`state/games.json`, system `psp`, a file under `games/`) becomes `PSP/GAME/EOS<id>/` in the PSP home's memory stick folder: a stub `EBOOT.PBP` (PARAM.SFO with `BOOTABLE, CATEGORY=MG, DISC_ID, DISC_VERSION=1.00, PARENTAL_LEVEL, PSP_SYSTEM_VER, REGION=32768, TITLE`; the index icon as ICON0 when it is a small PNG) and `.eternalos-tile.json` naming the game by its path under `games/`. The stub holds no code and no game bytes. Written at every start of the PSP home (`runtime._write_psp`); a failure is logged and never stops the home.
- **Safety.** Only a directory named `EOS` + 16 hex digits that holds our marker for that same id is ever rewritten or pruned, and only the two files we write are removed (a directory with anything else in it stays). The user's own homebrew, `PSP/SAVEDATA` and a same-named directory without our marker are never touched. An empty, missing, corrupt or foreign-schema index changes nothing (a bad scan cannot empty the XMB); a non-empty index with no PSP game removes our tiles. A game path with `..`, an absolute path, a link or a character the marker cannot hold is skipped. Logs name no title or path.
- **Launch and return.** Patch 0002 (`ppsspp/patches`): when the XMB launches `ms0:/PSP/GAME/<dir>/EBOOT.PBP` (`RebootFromVSHInto`), `EternalOS::TileTarget` (`ppsspp/eternalos/tile.h`) reads the marker and PPSSPP boots the game from `$ETERNALOS_GAMES/<path>` (links, `..` and a marker copied into another folder are refused) with the XMB as the launcher, so exiting the game boots `vshmain.prx` again as in the spike. Host test: `tests/ppsspp/tile_test.cpp`.
- **Refresh.** The XMB lists the folder when it starts, and again each time a game exits (it boots the shell again). The tiles are written when the home starts, so a game added while the home is running shows after the next game exit or home start. No live re-scan.
- **Saves** are the game's own: it boots from its image, so its save goes to `PSP/SAVEDATA` in the memory stick folder on the data partition (`<data>/eternalos/psp/memstick`), the same folder for every start. A home switch or an update never writes there (tests: tiles pruned and rewritten around a save).
- **No-disc toast, narrowed.** Patch 0002 replaces the run-1 blanket (`ETERNALOS_RUN` hid every read error): only "Volume descriptor read failed" from the empty drive (no file, or `vshmain.prx`) while the XMB itself is the booted program is hidden (`IsNoDiscAtXmbStart`). A game's read error, any other reason, or a real image failing still shows.
- **Network settings.** PPSSPP keeps the XMB's saved connections in memory only (`sceReg.cpp`, `/CONFIG/NETWORK/INFRASTRUCTURE/<n>`). Patch 0003 notes the writes (`ppsspp/eternalos/net.h`); the keeper (`agent.psp_tick`, every 2 s) asks `net.take` on the control socket, and `psphome.network_tick` decodes it (open, WEP, WPA/WPA2; 802.1x is not joined) and calls `wifi.join {ssid, security, passphrase, connect}`. The passphrase goes from the socket to that call and nowhere else (no file, no log; hex on the socket, in a 0600 run dir). PPSSPP's own Wi-Fi follows the real link: `EnableWlan` is written from `wifi.status` at every start (`psphome.network_settings`) and `wlan on|off` follows changes while it runs.
- **Shared settings.** Nickname, language, time zone, date and time format and daylight saving, in `ppsspp.ini`'s `[SystemParam]`: written from the store before every start (`psphome.system_param`) and read back after it stops, before the next start and every 5 s while it runs (`HomeSync` home `psp`: `_read_psp`, the same baseline, per-key stamps and last-write-wins as the other homes; `psphome.ini_fields`). The PSP keeps an offset, not a place: a zone is written as the standard offset and daylight saving of the store's zone, and read back only when the XMB's offset differs from that, as a fixed `Etc/GMT±N` zone (whole hours). Daylight saving and the area name are not read back. The date and time format rows use store keys `time.format` (`12h|24h`) and `date.format` (`ymd|mdy|dmy`), named only in `psphome.STORE`; the store has no such keys on main yet, so they are skipped in both directions until it does. The nickname must be 3-16 letters, digits, `-` or `_` (PPSSPP's rule), else it is not carried.
- **Deck proof (nested headless gamescope, Vulkan, the patched build from `ppsspp/build.sh`).** Open-source test disc only (`cube.cso` from PPSSPP's own `pspautotests`, a plain CISO image). The updater installed through `psphome.ensure`; the index scan found the game; `psptiles.sync` wrote `EOS<id>/`; the XMB (in German: the language seed works) listed "cube" under Game, Memory Stick; Cross launched it (log: `Booted .../games/PSP/cube.cso`) and the demo drew. The control socket answered `ping`, `net.take` (`null`), `wlan on|off` and refused malformed lines; `caps` lists `net.take` and `wlan`. With the toast change the XMB starts with no disc-error toast (a first build still showed it: the empty drive's loader name is `nul`, now matched). Shots are private (`deck:~/private/psp-home-shots/`).
- **Not run.** Return to the XMB when the game exits (the spike showed it for a title that quits itself; the cube demo never quits, and PPSSPP's pause menu "Exit to menu" did not boot the XMB again here, so the home's overlay Close is the way out); the XMB's actual write sequence for a new connection (the `net.take` decoding and the registry hook are unit and host tested, the XMB Network Settings wizard was not driven); the real XMB date and time rows; a real disc read error still showing (covered by the host test of `IsNoDiscAtXmbStart` only); saves written by a game.
