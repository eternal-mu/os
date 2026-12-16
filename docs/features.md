# ds-os features and decisions

The one list of what ds-os is, what is planned and what is decided. Update it in the same commit as the work.

## What it is
- A dedicated OS for **dual-screen handhelds only** that boots straight into the 3DS HOME Menu (Azahar running the
  user's own system files). Goal: it should feel like a real 3DS, not Android or Linux with an emulator on top.
- **3DS, DS and DSi all ship in the RG DS beta (Kyle 2026-12-15).** Code is written to be shared by them (each mode is a manifest
  plus an adapter; one settings store).
- Never ships Nintendo code, firmware, keys or assets. The user supplies their own files at install time.

## Devices
| Device | Role | Status |
|---|---|---|
| RG DS (RK3568, Mali-G52) | First real target; goal is full integration, not speed | **HOME Menu runs on both screens on ROCKNIX (microSD), 2026-12-15**: top DSI-2, bottom DSI-1, HOME in ~18.5 s from Azahar start, the test game boots (~60 fps on dialogs, ~45 in an intro scene). Vulkan only via the libmali blob (PanVK is 1.0, Azahar needs 1.1; GL fails). Virtual pad and touch reach HOME; real buttons and finger untested. `devices/rgds.md`, `docs/gpu.md` |
| QEMU VM | Day-to-day development and the integration suite | x86: HOME in about 19 s; arm64 (shared image, hvf, two screens): 13.6 s median |
| RG Vita | Test device only | Not probed |
| Retroid Pocket Duo | Primary target | OS base researched (`docs/os-base.md`): Debian userland on the donor kernel and OpenABL boot used by Armada/ROCKNIX; stripped LineageOS is the runner-up. Needs device checks |
| AYN Thor (SM8550), Anbernic RG DDS (Snapdragon G2 Gen 2, SM7675) | Later targets | Same Qualcomm image path as the Duo; DDS support still a ROCKNIX PR (`docs/os-base.md`) |

## Features
| Feature | Status | Notes |
|---|---|---|
| Boot to HOME (Debian + cage + Azahar) | Done in VM | `c7129c8` |
| Mac as a dev host: arm64 image + QEMU/HVF VM, `host/mac/`, `ETERNALOS_PRIVATE` path setting | Done (VM boots to HOME in about 18 s; first-run HOME dialogs and 7 UI-driven Wi-Fi checks still open) | `docs/mac.md` |
| Animated boot splash on both panels and silent HOME fade | QEMU and RG DS display tests, with a shared sway and cage overlay | `docs/mac.md` (Boot splash); no modeset at the sway handoff (`tests/splash-gap.sh`) |
| Mode switch transition: fade out, animated Fold logo on both panels while the next system starts, fade into it on its first real frame; 3DS fallback if it never comes up | Unit-tested state machine with a fake clock and compositor (`modes/tests/test_transition.py`); Mac VM run 3DS->DS->DSi->3DS plus the timeout fallback (`tests/mode-transition.sh`); no device run | `docs/ds-dsi-integration.md` section 5 (Switch transition), `stage/splash/transition.c`, `modes/common/transition.py` |
| sysbridge: one settings store, versioned emulator-neutral API, device profiles | In progress | `docs/sysbridge-api.md` |
| Speaker/headphone switching and the microphone (jack -> route, per-output volume, 3DS DSP headphone status, mic source or silence, `audio.mic`) | Done in VM (silent virtual card, uinput jack, loopback tone); real jack and mic on the RG DS untested | `sysbridge/audio.py`, `azahar/patches/0003-audio.patch`, `tests/audio.sh`, `docs/sysbridge-api.md` |
| Developer page in Settings: SSH (dropbear) on by default over USB, off over Wi-Fi, per-device random root password (show / new), keys in `/storage/.ssh`, host key shown and kept across OTA | Unit-tested (`tests/unit/test_dev.py`), applet checks and mockup done; VM login test `tests/ssh.sh` written, not yet run (needs Linux/VM host); real RG DS untested | `sysbridge/dev.py`, `docs/dev.md`, `stage/overlay/etc/systemd/system/eternalos-ssh.service` |
| USB debugging (adb) on the Developer page: `dev.adb.usb`, off by default; ewdbd (pinned ewdb) over a FunctionFS function added to the composite gadget (NCM and the bridge stay); stock `adb` shell with exit codes, push/pull, screencap, input, logcat. **No adb sign-in** (ewdbd has no AUTH; warned on the page) | Unit-tested (`tests/unit/test_adb.py`), applet and mockup checks done; `tests/adb.sh` (dummy_hcd + `adb`) written, not run (needs Linux); Windows WinUSB descriptors and the real RG DS untested | `sysbridge/adb.py`, `usbbridge/gadget.py`, `third_party/ewdb/`, `docs/dev.md` |
| Bug reports from the settings applet: category, note on the on-screen keyboard, screenshots of both screens taken when the page opens (toggle), scrubbed logs/device/settings bundle, anonymous upload to CL's `diag-report` (no hosted change), offline queue retried every 2 min | Unit-tested (`tests/unit/test_report.py`: scrub, bundle, upload shape vs a fake server, queue cleanup), applet model and mockup checks; no device run (keyboard, `grim`, real upload untested); needs `/etc/eternalos/report.json` shipped in the image | `sysbridge/report.py`, `docs/bug-reports.md` |
| Wi-Fi from 3DS System Settings (NetworkManager, ac:i HLE) | In progress | |
| Battery, clock, brightness, volume, HOME/power/sleep, crash restart to HOME | In progress | |
| Two screens: 3DS top and bottom on the two panels (sway, Azahar separate windows, per-device screen map, bottom-panel touch) | Done in VM, not yet on the RG DS | `docs/screens.md`, `tools/test-two-screens.sh` |
| Integration suite (same tests on the VM and a real device; failing tests are the benchmark) | Written, not yet run on VM/device: 46 tests in 15 areas, `vm`/`device`/`host` backends, scoreboard in `results/`; baselines still to be recorded on Linux | `docs/integration-suite.md`, `tests/suite/run.py` |
| Settings app: native 3DS homebrew (CIA on HOME) talking to sysbridge (`eos:sb`) | Runs in the Mac VM: pages, codec, page model, `eos:sb` transport, CIA on HOME, screen mode and internal resolution (Auto and fixed) applied live. appearance and two-screen navigation. Stock ROCKNIX (no `eos:sb`): the app opens the service off the UI thread and shows a "Settings service not available" page after 2 s (host-tested; not yet re-checked on the RG DS). `tools/install-app.sh` installs the CIA over ssh. | `docs/settings-app.md` | |
| RetroAchievements rows (Account, Sign in, Sign out, Achievements on/off; softcore only) in the 3DS settings app, end of Overlay, beside the DS/DSi Controls rows; sign-in through the software keyboard and `sysbridge/ra_login.py` (password on stdin only, token file shared with melonDS) | Host-tested against a local stub server only (`tests/settings-app/run.sh`, `tests/unit/test_ra.py`); not on a device; nothing sent to RetroAchievements | `docs/retroachievements.md`, `sysbridge/ra.py`, `sysbridge/schema.py` (`RA_ROWS`) |
| Quick overlay: hotkey pauses and shows live settings (look, quick rows from the schema), on by default and configurable from Settings | Built, VM-checked on the Mac with `overlay.toggle` (draw, pause, brightness change, resume, on/off; `tests/overlay.sh`, 9 checks); not on a device (RG DS runs stock Azahar). Trigger = sysbridge `overlay.toggle` from the system-key daemon (separate branch); per-screen brightness keys pending | `docs/overlay.md`, `azahar/patches/0004-overlay.patch` |
| Switch System from every home: 3DS Settings > About > Switch System (page of the other homes, greyed when its files are missing); overlay "Switch system" at the 3DS apps menu, and behind a state save in TWiLight; never over a running game | Host-tested (`tests/settings-app`, `tests/azahar`, `tests/melonds`, `tests/unit/test_switch_everywhere.py`); overlay Qt glue not built or run yet | `docs/overlay.md` (Switch system), `docs/ds-dsi-applets.md` |
| Real 3DS HOME cycle: HOME press suspends the game, HOME Menu on both screens, Resume (button or HOME) continues, Close sends the exit notice and the game ends, relaunch works; HOME block while saving is the game's own | VM-probed on the Mac (no patch needed, Azahar APT does it); `tests/home-cycle.sh` written, flaky on fresh-image pop-ups | `docs/overlay.md` (HOME cycle) |
| Save backup before every update, restore, export/import (Connect + card) | Unit-tested, test-first (`tests/unit/test_saves*.py`, `test_update_bridge.py` `SavesTest`, `installer/test/saves.test.mjs`); update-with-backup in the VM (`tests/update-saves-vm.sh`); Saves rows under About in the 3DS and DS/DSi applets (host tests). Not on hardware: RG DS nand/extdata paths, Chrome + cable, the 3DS home tile on screen | `saves/`, `docs/saves.md` |
| OTA updates (below) | Engine built and tested without a device (A/B slots, signed manifest, resume, rollback; `ota/`, `docs/ota.md`, `ota.*` in sysbridge). Not on hardware; no settings-app or NIM HLE screens yet | `tests/unit/test_ota*.py`, `tools/ota-make-release` |
| System Update screen runs the OTA engine (Nintendo's System Settings > System Update through NIM HLE, and the ds-os settings app) | In the Mac VM so far, in one run: up to date, no-network error with real reboot, download progress, a second menu joining, and the complete dialog (reboot into the new slot with boot_ok, rollback and low battery through the UI not yet green, no full-script pass yet; see `docs/system-update.md` Status); `update.*` in sysbridge, `azahar/patches/0007-system-update.patch`. Not on hardware | `tests/unit/test_update_bridge.py`, `tests/system-update.sh` |
| Web installer (below) | Prototype: site, loader and protocol proven without a device (`installer/`, `docs/installer.md`); device run pending | |
| OS base: Debian + donor kernel via OpenABL (Qualcomm), per-SoC image split (Rockchip RG DS separate) | Researched, device checks pending | `docs/os-base.md` |
| Shared system image (squashfs, read-only, A/B-ready) + per-device boot pieces | **arm64 VM boots to HOME**: first boots 25.4 / 23.1 s, then 13.5 / 13.9 / 13.6 s (median 13.6 s), `system-arm64.img` 244 MB; `rgds` piece built (ROCKNIX kernel + libmali + U-Boot), not flashed; `duo` recipe only, unverified; amd64 unbuilt, tap tests need a primed HOME | `docs/image.md`, `tools/build-vm.sh`, `devices/*/boot/` |
| Our own image on the RG DS, one-shot next to ROCKNIX (`devices/rgds.md` "Own image next to ROCKNIX") | **Kernel to `boot_ok` in 8-13 s, ssh and both panels (sway DSI-2 top, DSI-1 bottom, Azahar running) on 2026-12-15**; the one-shot and its watchdog fallback are proven (broken kernel: back in ~20 s; hang: back in ~110 s). clean reboot back to ROCKNIX in ~15-30 s; Vulkan on Mali-G52 and Azahar start work, **HOME seen once in the window list but not captured**: sway has no GPU renderer (wlroots, libmali has no EGL) and libmali segfaults on most launches, see `devices/rgds.md` for next steps | `devices/rgds/preflight.sh` (must pass before any copy), `devices/rgds.md` |
| DSi and DS modes | **D1, D2 and the script-reachable D4 hooks built, no melonDS patch**: pinned melonDS build, `eternalos-mode <3ds\|ds\|dsi>`, TOML config generator, two-panel windows, HOME, sleep pause/resume, state save/load; VM boots both menus in ~11 s; melonDS patch hooks (D3, D5-D8) left | `modes/`, `melonds/`, `tests/modes.sh`, `docs/ds-dsi-integration.md` section 10 |
| DSi Menu tiles for EternalOS titles | **Built (Mac headless)**: unsigned titles EternalOS imports into its NAND working copy launch from the user's DSi Menu; melonDS boots the title's `.nds` when it sees the Menu's launch reads (patch 0004, `EternalOS.DsiLaunchHook`, default on). Other unsigned titles are still refused. Settings applet tile proven. **`eternalos-mode` runs DSi on EternalOS' NAND working copy (`state/dsi/nand.bin`), made from the user's NAND on first use and given the Settings (`ZDSA`) and Games (`ZDGC`) tiles once; the user's NAND is only read (unit-tested: path, once, idempotent, untouched hash, missing NAND refused); not run on a device or headless with `eternalos-mode`, homebrew-tile case (b) not run** | `melonds/eternalos/dsi_launch.*`, `tools/dsi-import`, `modes/common/workcopy.py`, `docs/ds-dsi-applets.md` section 1 |

## OTA updates
- One updater, in sysbridge. It replaces only the ds-os system; it never carries or touches 3DS firmware or keys.
- Nintendo's **System Settings > System Update** triggers it through a NIM HLE in our Azahar fork: Nintendo's own
  check, progress and reboot screens.
- Our settings app shows what Nintendo's screen can't: EternalOS version, update notes, channel (stable/beta),
  automatic updates on or off, roll back to the previous version.
- Optional: "update available" through the 3DS notifications applet.
- Built (2026-12-15, no device): the engine underneath, our own small Python one (RAUC and the rest compared in
  `docs/ota.md`). One shared system image in A/B slots plus a per-device boot piece shipped only when it changed; ed25519-signed
  manifest, resumable download, read-back verify before switching, automatic rollback after 3 failed boots, user rollback.
  The settings app and the NIM HLE only call the `ota.*` commands (`docs/sysbridge-api.md`).

## Web installer
- The installer is a website. At install time it asks for the user's own 3DS system files and installs them
  together with the OS; the files stay on the user's machine and device.
- Uses WebUSB (Chrome and Edge). A browser without WebUSB is asked to switch.
- Researched (`docs/installer.md`): WebUSB fastboot boots a small stage image that the site streams the OS and the
  user's checked files through. RG DS installs to microSD (Android kept, no unlock); Retroid Duo flashes over
  fastboot (needs bootloader unlock). Untested: locked U-Boot `fastboot boot`, WinUSB descriptors on Windows.
- Prototype in `installer/` (2026-12-15): static site (fastboot.js `boot`, WebUSB, folder picker, local file checks),
  a loader (configfs + FunctionFS, WinUSB descriptors, chunked CRC protocol, resume) and a no-device test in a QEMU VM
  (`installer/test/run-vm.sh`). RG DS has no documented button combo into fastboot; entry is `adb reboot bootloader`.
| RG DS launch checklist (beta, card-only, 3DS+DS+DSi) | planned | `docs/release-rgds.md` |
| Games index and 3DS install: one index of the card's games (`state/games.json`: id, system, title, icon, homebrew flag, added/played) every home reads; 3DS carts and CIAs copied to the card (boot or after a Connect copy) are installed as HOME titles, verified from disk, then the extra copy is deleted; saves survive reinstall; removal uninstalls only what the index installed | beta (unit and host end-to-end tests green; `tests/games-vm.sh` written, not run) | `docs/games.md`, `games/` |
| Music for 3DS Sound and DSi Sound: Connect copies .mp3/.m4a/.mp4/.3gp into the `music` root; synced to Azahar's sdmc `Music/EternalOS` and (AAC only, while melonDS is stopped) the DSi SD folder; `music.status` for Connect | beta (unit and host end-to-end tests green; `tests/music-vm.sh` written, not run; not heard on hardware) | `docs/music.md`, `music/` |
| DS, DSi and `.3dsx` games as 3DS HOME tiles: Connect accepts `.nds .dsi .srl`; each game gets a tiny forwarder title (patched from one template: the game's own icon and title, a EternalOS-range title id) in a "DS" or "Homebrew" folder EternalOS keeps filled and never re-files; opening one switches to DS/DSi mode (or runs the `.3dsx`) with that game and origin `3ds`; removing the game removes only our forwarder; 360-icon limit recorded | alpha (unit tests green; the template build and the folder format are not yet run against a real HOME, see `docs/forwarders.md`) | `docs/forwarders.md`, `games/forwarder.py`, `forwarder/` |
| First-boot setup (language, Wi-Fi, time zone, system files from the card or Connect; missing-files and no-storage screens; boot-health `mark_good`) | beta | `docs/firstboot.md` |
