# DS and DSi modes: where EternalOS hooks in

Research, plus a first build (section 10: D1, D2 and the script-reachable part of D4). Sections 0-9 map what 3DS mode already does (`docs/sysbridge-api.md`, `docs/overlay.md`, `docs/settings-app.md`,
`docs/os-base.md`, `docs/ota.md`) onto DS and DSi, so the later build specs are exact.

**Sources.** *melonDS* = `melonDS-emu/melonDS` pinned at commit `068ef39083b4983819ee4ee25c748ff4be59f049` (master, 2026-12-10, read from a shallow clone).
Citations are `path:line` in that tree; browse one at
`https://github.com/melonDS-emu/melonDS/blob/068ef39083b4983819ee4ee25c748ff4be59f049/<path>#L<line>`. *GBATEK* = <https://problemkaputt.de/gbatek.htm>
(cited by section name; it is one long page). *dsibrew* = <https://www.dsibrew.org/wiki/> (`Flash_Filesystem`, `Title_list`, `DSi_Menu`, `Title_metadata`).
*BlocksDS* = <https://blocksds.skylyrac.net/docs/>. Anything marked **(unverified)** is from memory or inference and must be checked by the build run.

**spec vs repo.** The spec names `docs/sleep.md` and `devices/*/buttons.toml`. Neither is on `main`: sleep is `power.sleep` -> `systemctl suspend` in
`docs/sysbridge-api.md`, and the system-key daemon (`sysbridge/buttons.py`, `devices/<id>/buttons.toml`) lives on the separate `eternalos-sys-buttons`
branch (`docs/overlay.md`, "The key per device"). This doc treats the daemon as host-side and shared.

## 0. What is shared and what a mode adds

3DS mode today: sysbridge (host daemon, Unix socket, JSON lines, emulator-neutral) + Azahar with four patches
(`0001-sysbridge-hle` HLE services read sysbridge: AC/FRD/PTM/APT/GSP_LCD, shared page clock; `0002-eternalos-sb-display` the `eos:sb` transport service
and display layout; `0003-audio` jack/mic; `0004-overlay` Qt overlay) + a settings applet (3DS homebrew over `eos:sb`). Shared and reusable as-is for DS/DSi:
sysbridge and its store/schema, OTA, the profile, the system-key daemon, `settings-app/shared/` (portable C99: `applet.c`, `model.c`, `sbproto.c`,
`sbtransport.h` seam), the overlay's pure parts (`overlay_model.h`, `overlay_json.h`, `overlay_trigger.h`).

Key difference: **Azahar emulates a 3DS OS that asks HLE services for state; DS/DSi guest software reads its own state from firmware flash, NAND files and
chips (RTC, power chip, BPTWL).** There is no service layer to answer. So "hooking" means (a) the host-side frontend patch (like Azahar's), plus
(b) *writing guest-visible state* (firmware user settings, NAND `TWLCFG`) so it matches sysbridge. Part (b) has no 3DS equivalent and is the main new code.

## 1. Emulator and its integration surface

### 1.1 Choice
**melonDS for both DS and DSi.** It is the only maintained open emulator here that boots the DSi system software from a user NAND with emulated BPTWL,
DSi Wi-Fi, camera, SD and AES (`src/DSi*.cpp`). GPLv3 like Azahar. Alternatives: DeSmuME and the libretro cores lack DSi mode **(unverified, from memory)**;
no$gba is closed source. Nothing is better for DSi. The libretro melonDS core would drop the Qt frontend but we already carry a Qt overlay for Azahar, so
the Qt `qt_sdl` frontend is the closer fit (it is Qt6 with Widgets, Multimedia, OpenGL, Svg: `src/frontend/qt_sdl/CMakeLists.txt:68`).

### 1.2 Frontend structure
`src/frontend/qt_sdl/`: `main.cpp` (442 lines, `pathInit` at :181), `Window.cpp` (`MainWindow`, menus and slots), `Screen.cpp` (`ScreenPanel`, GL/software draw),
`EmuInstance.cpp` (one emulated console per instance: config, ROM/BIOS/NAND loading, save states, RTC, battery), `EmuThread.cpp` (the emulation loop and a message
queue), `EmuInstanceInput.cpp`, `EmuInstanceAudio.cpp`, `Config.cpp`, `CLI.cpp`, `Platform.cpp` (the core's host callbacks), plus dialogs.
Core (`src/*.cpp`) never touches Qt: it calls `Platform::*` in `src/Platform.h` (save writes :283-294, MP/Net :299-313, camera :322-324, mic :334-348).
Up to 4 windows per instance (`kMaxWindows = 4`, `EmuInstance.h:32`), each with its own layout; `ScreenSizing` has `TopOnly`/`BotOnly` (`src/frontend/ScreenLayout.h`).
That is the dual-panel answer: **two windows, Window0 top-only, Window1 bottom-only**, as Azahar does with two windows (`docs/screens.md`).

### 1.3 Surface, one row per capability
"Patch" = a change to melonDS (our own `melonds/patches/`, same scheme as `azahar/patches/`).

| Capability | Where (file:line) | Reachable without a patch? | Minimal patch if not |
|---|---|---|---|
| **Config store** | **TOML, not ini**: `melonDS.toml` (`Config.cpp:42`; legacy `melonDS.ini` :44 only migrated). Dir: `portable/` next to the binary, else XDG `~/.config/melonDS` (`main.cpp:181-208`). Keys are dotted (`Config.cpp:55-121` defaults, :201-330 the table) | Yes: write the file before launch, one per mode. No CLI flag selects a config path (CLI has only `-b -f -a -A`, `CLI.cpp:41-49`), so point `XDG_CONFIG_HOME` or use `portable/` per mode | none |
| Console type | `Emu.ConsoleType` 0=DS 1=DSi (`Config.cpp:79,227`); read in `EmuInstance::updateConsole` (:1224) | Yes (config) | none |
| **Pause/resume** | `EmuThread::emuPause/emuUnpause` (`EmuThread.cpp:705-721`) -> `msg_EmuPause` (:496) mutes audio (`audioDisable`) and shows "Paused"; a counted stack (`emuPauseStack`) so nested pauses work. `HK_Pause` hotkey (:162) | Hotkey only (needs a key event). A sysbridge-driven pause needs a call from our code | In the overlay patch: call `emuThread->emuPause()` (what Azahar's `OnPauseGame` does in `0004`) |
| **Save / load state** | `EmuInstance::saveState/loadState` (`EmuInstance.cpp:775,718`), `undoStateLoad` (:816); slot files `<SavestatePath>.ml0..9` (`getSavestateName`, :707). Queued as `msg_SaveState/LoadState` (`EmuThread.cpp:619-626`). DSi has its own `DoSavestateExtra` (`DSi.cpp:253`) so DSi states work | UI/hotkeys only (menu, no HK for states) | Overlay calls `EmuThread::saveState(filename)` (:823) and `loadState`; a state is tied to console type and BIOS/NAND, so keep slots per mode and per game |
| **Fast forward / slow-mo** | `HK_FastForward`, `HK_FastForwardToggle`, `HK_SlowMo*` (`EmuInstanceInput.cpp:46-70`); loop at `EmuThread.cpp:336-362` (`fastForwardToggled`, `fastForwardFPS`, audio muted via `updateFastForwardMute`, `EmuInstanceAudio.cpp:133`) | Hold or toggle key | Overlay flips `emuInstance->fastForwardToggled` (a public member) |
| **Screenshot** | **melonDS has none** (no `screenshot`/`grab` in `qt_sdl`; the only `toImage` is the splash, `Screen.cpp:1012`) | No | Small: grab the front buffer of the `ScreenPanel` (GL `glReadPixels` or software framebuffer in `Screen.cpp`) and write a PNG; or let Wayland-side `grim` capture (host, no patch) |
| **Screen layout and swap** | Keys `Window0.ScreenLayout` (Natural/Vertical/Horizontal/Hybrid), `ScreenSwap`, `ScreenSizing` (Even/EmphTop/EmphBot/Auto/TopOnly/BotOnly), `ScreenRotation`, `ScreenGap`, `ScreenAspectTop/Bot` (`Config.cpp:201-208`, enums `ScreenLayout.h`); runtime `MainWindow::onChangeScreen*` (`Window.cpp:2007-2055`), `HK_SwapScreens` (`EmuThread.cpp:168`) | Launch-time: yes. Live from sysbridge: no | Poll `screen.swap`/`screen.*.mode` from the emu thread tick and call the same slots (as Azahar's `display.cpp`). Our `layout_fit.h` is portable and reusable |
| **Audio volume** | `Audio.Volume` 0..256 (`Config.cpp:66,84,282`), copied to `audioVolume` at `audioInit` (`EmuInstanceAudio.cpp:36`) and applied per sample in `audioCallback` (:162-190). DSi volume buttons optionally drive it: `Audio.DSiVolumeSync` (`EmuThread.cpp:366-376`) | **Yes, and better: leave melonDS at 256 and let sysbridge set the host mixer** (what 3DS mode does). Set `Audio.DSiVolumeSync=false` | none |
| Audio route / jack | SDL audio device `SDL_OpenAudioDevice(NULL,...)` (`EmuInstanceAudio.cpp:56`), default sink | Yes: sysbridge's route and host mixer apply under it (`sysbridge/audio.py`) | none |
| **Mic** | `Mic.InputType` Silence/External/Noise/Wav (`EmuInstance.h:64-67`), `Mic.Device` SDL capture name (`Config.cpp:284-286`, `EmuInstanceAudio.cpp:238,347`); hotkey `HK_Mic` | Launch-time: yes (set from `audio.status.mic`) | Live enable/disable: poll `audio.mic` and call `micOpen/micClose` (:204,255) |
| **Camera (DSi)** | `DSi.Camera0/1.InputType` (image/device), `DeviceName`, `XFlip` (`Config.cpp:328-335`), `CameraManager.cpp` (Qt `QCamera`); core hook `Platform::Camera_*` (`Platform.h:322-324`) | Yes (config; none/image/host camera) | none |
| **RTC / clock** | Core `RTC` (`RTC.cpp`). Host-synced by default: `RTC.SyncToHost` (default true, `Config.cpp:114`) -> `setDateTime` (`EmuInstance.cpp:1206`) = host `QDateTime::currentDateTime()` + `RTC.Offset`. Guest changing its clock writes the offset back (`Platform::WriteDateTime`, `Platform.cpp:448`) | **Yes**: sysbridge `time.set` moves the host clock; zone comes from the process `TZ` (Qt local time) | Set `TZ` from `time.zone` at launch; a mid-session zone change needs a relaunch **(unverified: Qt caches the zone)** |
| **Battery fed to guest** | DS: `SPI.GetPowerMan()->SetBatteryLevelOkay(bool)` (`EmuInstance.cpp:1168-1180`; `SPI.cpp` Powerman reg 1). DSi: `I2C.GetBPTWL()->SetBatteryLevel(0..15)` + `SetBatteryCharging` (`DSi_I2C.cpp:127-141`). Values come from `DS.Battery.LevelOkay`, `DSi.Battery.Level` (def 0xF), `DSi.Battery.Charging` (`Config.cpp:69,104-105,316-318`); a manual dialog `PowerManagement/PowerManagementDialog.cpp` | Static at launch only | Small: emu-thread tick polls `power.status` every few seconds and calls the setters; map `level 0..5` to BPTWL 0xF/0xB/0x7/0x3/0x1 (GBATEK "BPTWL Chip", reg 20h) |
| **Brightness** | **Not emulated.** DS Powerman backlight bits are not modelled for display; DSi BPTWL reg 0x41 (0..4) is only stored/clamped (`DSi_I2C.cpp:84,152-155,432`) | Host brightness: yes, sysbridge drives the panel backlight (shared) | Optional: read/write BPTWL 0x41 so guest's own brightness setting follows sysbridge (4 steps vs our 1-100) |
| **Power button / MCU (DSi)** | `HK_PowerButton`, `HK_VolumeUp/Down` -> `SetPowerButtonHeld/Released`, `SetVolumeSwitch*` (`EmuThread.cpp:196-226`). Behaviour in `DSi_I2C.cpp:36-39,160-233`: tap (<0.5 s) = reset to menu (`DoPowerButtonReset`, `SoftReset` :180), hold 0.5 s = shutdown (`DSi.Stop(PowerOff)` :192), 5 s = forced | Key events only | Daemon-sent `power.*` or overlay action calls `SetPowerButtonHeld/Released` directly (keeps the guest's graceful shutdown, GBATEK "DSi Power Button") |
| **Lid** | `HK_Lid` -> `SetLidClosed` (`EmuThread.cpp:262-267`) | Key event | Same hook for a real lid on devices that have one |
| **Wi-Fi: guest** | Emulated chip talks to a **user-mode NAT (libslirp)**, no host Wi-Fi involved: subnet 10.64.0.0/24, host/gateway 10.64.0.1, DNS .2, guest DHCP .16 (`net/Net_Slirp.cpp:38-45,148-158`). A built-in fake AP named `melonAP` (`WifiAP.cpp:36`). Alternative `LAN.DirectMode` bridges a host adapter through libpcap (`WifiSettingsDialog.cpp:82`). Local multiplayer: `net/LocalMP.cpp`, LAN/netplay dialogs | Yes: internet works whenever the **host** is online; guest AP/SSID/password are irrelevant to it | none for connectivity. Guest-visible "connected / not connected" and signal need a patch (see 3 and 4) |
| **SD card / DLDI** | DSi SD: `DSi.SD.*` (`Config.cpp:258-263`): image `dsisd.bin` or a **host folder synced into a FAT image** (`FolderSync`, `FATStorage.cpp`). DS homebrew card: `DLDI.*` (:251-256), via `getSDCardArgs` (`EmuInstance.cpp:1129`) | Yes (config) | none |
| **NAND (DSi)** | `DSi.NANDPath` (`Config.cpp:249`); `DSi_NAND::NANDImage/NANDMount` (`DSi_NAND.h:49-119`): mount the FAT inside, `ReadUserData/ApplyUserData` (TWLCFG), `ImportTitle`, `ImportFile`, `ExportFile`. Used by the frontend itself, e.g. touch calibration patch at `EmuInstance.cpp:1055-1115` | Yes: the NAND API is a library; **our own host tool can open the user's NAND image offline and write settings** | none (new tool, section 2) |
| **Firmware (DS/DSi)** | `DS.FirmwarePath` / `DSi.FirmwarePath`; verified `EmuInstance.cpp:559-615`. Without an external firmware melonDS generates one (`generateFirmware`, :946) and keeps Wi-Fi slots in a separate host file (:953-977); user fields are overridden from config (`Firmware.Username/Language/BirthdayMonth/BirthdayDay/FavouriteColour/Message/MAC`, `customizeFirmware` :1663, `Config.cpp:265-272`) | Yes: a config key set decides name/language/colour for generated firmware | For a real user firmware image, write the user-settings blocks offline (section 2) |
| **Exit** | Core `Platform::SignalStop(StopReason)` (`Platform.h:72`) -> `EmuInstance::emuStop` (`EmuInstance.cpp:353`); reasons include `PowerOff`. Process quit = `MainWindow::onQuit` (`Window.cpp:1636`) | Process exit by signal: yes | `SignalStop(PowerOff)` -> ask sysbridge for `power.off` or close the session |
| **Liveness (`app.beat`)** | emulation loop `EmuThread::run` (`EmuThread.cpp:106,153`) | No | Same few-line patch as Azahar's `WatchdogBeat` |
| **Input** | SDL joystick + keyboard mapped in `InputConfig/`, per-instance keys in the TOML; touch from mouse/pointer (`EmuInstance::touchScreen`, `EmuInstanceInput.cpp:463`) | Yes: generate a per-device mapping | none |
| **Cheats, GBA slot, netplay** | out of scope | | |

## 2. Guest-side system state to keep in sync

### 2.1 DS mode (firmware flash)
Guest software reads these from the console's SPI firmware, copied to RAM at boot (GBATEK "DS Firmware User Settings", "DS Firmware Wifi Internet Access
Points"; RAM copy at 027FFC80h on DS, 2FFFC80h on DSi):

| Item | Where | Notes |
|---|---|---|
| Name (<=10 UTF-16), message (<=26) | User settings 0x06 / 0x1C | melonDS overrides from config (`customizeFirmware`) |
| Birthday month/day, favourite colour (0..15) | 0x03-0x04, 0x02 | same |
| Language | flags 0x64 bits 0-2; extended 0x75 for Chinese | same; DS has no region lock on language, the cart picks |
| Touch calibration (2 ADC + 2 pixel points) | 0x58-0x62 | melonDS' emulated touch maps 1:1; the NAND patch at `EmuInstance.cpp:1055-1115` forces an identity calibration. Our panels differ in size, so keep the identity map and scale in the frontend |
| Alarm | 0x52-0x56 | not exposed by sysbridge today; ignore |
| RTC offset, year | 0x66, 0x68 | follows the host clock when `RTC.SyncToHost` |
| Backlight level | flags bits 4-5 (DS Lite only) | not emulated visually (section 1.3) |
| Wi-Fi AP slots | 3 slots of 0x100 bytes at 3FA00h..3FCFFh, **open/WEP only** on DS (GBATEK "DS Firmware Wifi Internet Access Points"; WPA slots 1F400h..1F9FFh exist only on DSi firmware) | melonDS keeps them in a separate host file when firmware is generated (`EmuInstance.cpp:953-977`); our `wifi.slot_set` slots 1..3 (`security` open/wep/wpa/wpa2) cannot be written verbatim: WPA in DS mode must be refused or mapped to "slot unusable". The guest's AP is the fake `melonAP`, so the *stored* slot only has to look valid |
| Power chip: battery low flag, backlight enable | SPI Powerman reg 1 / reg 0 / reg 4 (GBATEK "DS Power Management Device") | `SetBatteryLevelOkay` |

Edit path: for generated firmware, change config; for a user-supplied firmware image, melonDS writes changes back through `Platform::WriteFirmware`
(`Platform.h:291`) into `<firmware>.<instance>` save-manager file (`EmuInstance.cpp:682-702`), so the user's original stays untouched.
CRC16 on each block must be recomputed (GBATEK, same sections).

### 2.2 DSi mode (NAND + BPTWL)
The DSi keeps System Settings in the eMMC, in two copies `\shared1\TWLCFG0.dat` and `TWLCFG1.dat` (16 KB each; newer update counter wins),
and mirrors the DS-style block into firmware flash and RAM (GBATEK "DSi SD/MMC Firmware System Settings Data Files"; dsibrew `Flash_Filesystem`: `nand:/shared1`).
Layout (GBATEK, offsets in file): SHA-1 over 088h..1AFh; config flags at 088h (bit3 Wi-Fi enable, bit24 EULA); country 08Dh; language 08Eh; RTC year/offset 08Fh/090h;
alarm 0A2h; **touch calibration 0B8h-0C2h**; favourite colour 0CCh; birthday 0CEh; nickname 0D0h; message 0E6h; **parental controls 11Ch-12Eh** (flags,
region, age rating, secret question, 4-digit PIN, secret answer). The Wi-Fi Enable flag only turns off the LED, transmission still works (same section).

melonDS reads and writes exactly this file: `NANDMount::ReadUserData/ApplyUserData` (`DSi_NAND.cpp:509,584`; "to both TWLCFG0.dat and TWLCFG1.dat", `DSi_NAND.h:100-104`), including `UpdateHash`. So a host-side
**guest-state writer** can: open the NAND offline (while the emulator is not running), set name/colour/birthday/language/Wi-Fi flag, and write back. It must never run while the
emulator has the NAND mounted (the image is opened read/write by melonDS).

| Item | Where | Notes |
|---|---|---|
| Wi-Fi WPA slots (DSi) | Wi-Fi slots 4-6 (1F400h..1F9FFh) in firmware flash, WPA/WPA2 capable; 1-3 open/WEP (GBATEK "DS Firmware Wifi Internet Access Points") | DSi mode can store WPA slots; our 3 sysbridge slots map to slots 4-6 (**unverified** that DSi System Settings lists them in that order) |
| Brightness | BPTWL reg 41h, 00h..04h, non-volatile (GBATEK "BPTWL Chip") | 5 guest steps; our schema is 1-100: map `round(1+3*(v-1)/99)`, never write 0 |
| Volume | BPTWL reg 40h, 00h..1Fh (same table) | host mixer is the truth; leave guest volume alone and set `Audio.DSiVolumeSync=false` |
| Battery | BPTWL reg 20h: bits 0-3 level (F=full, B, 7, 3, 1), bit 7 charging | `SetBatteryLevel/Charging` |
| Power button | BPTWL reg 10h/11h/12h/70h/80h/81h. Tap = reset to menu with `70h` warmboot flag, hold ~1 s = off, games may take the IRQ and finish writes first; GBATEK recommends emulators "signalize power-button and keep the emulation running until the game responds" | melonDS already does this (`DSi_I2C.cpp:160-233`); we must call it instead of killing the process, or a DSiWare save can be cut mid-write |
| Reset/boot flag | reg 70h bootflag, `DSi Autostart on Warmboot` 20h-byte area (GBATEK "DSi Autoload on Warmboot"); dsibrew `DSi_Menu`: menu boots the title ID at 02FFD204 if non-zero | the way an app can be launched at menu time; relevant to section 4 |
| Clock | RTC chip + `RTC year/offset` in TWLCFG | host clock via `RTC.SyncToHost`; no NAND write needed |
| Touch calibration | TWLCFG + firmware | identity map as DS mode |
| Parental controls | TWLCFG 11Ch.. | **not synced**: sysbridge has no parental model; leave the user's own. Only risk: a forgotten PIN locks DSiWare in the emulated menu; the user's own NAND image is theirs to reset |

## 3. Our hooks, row by row

Classes: **N** = no patch (config, host process or host tool only), **S** = small patch to melonDS (tens of lines, like `WatchdogBeat`),
**C** = new code (a new component, frontend-side or guest-side).
"Shared" = the same sysbridge command and store key as 3DS mode.

| # | sysbridge area | DS mode | DSi mode | Shared with 3DS mode | New code | Class |
|---|---|---|---|---|---|---|
| 1 | Wi-Fi: scan, status, connect, slots (`wifi.*`) | Guest uses the NAT (1.3), so host `wifi.connect` is all connectivity needs. Guest slot is cosmetic for traffic, but a connection the user saves in the DS menu or DSi Menu is read back and joined on the host (`docs/home-settings.md`) | Same, plus WPA slots are legal in DSi flash and `TWLCFG` Wi-Fi flag | `wifi.*`, NetworkManager, rfkill, the Wi-Fi page of the applet | Guest-state writer sets "a slot exists" (2.1, 2.2); tells the guest "not connected" when `wifi.status.linked=false`: the emulated access point goes silent (`melonds/patches/0008`, `docs/home-settings.md` "Connection test") (S) | C |
| 2 | Clock, zone (`time.*`, `time.zone`) | melonDS RTC syncs to host (1.3) | same RTC; NAND offset untouched | host `time.set`/NTP, store | set `TZ` at launch | N |
| 3 | Brightness (`display.brightness`) | host backlight only (DS Powerman bits not emulated) | host backlight; optional BPTWL 0x41 mirror | host backlight code, schema, overlay row | BPTWL mirror (S) | N (host) + S (guest mirror) |
| 4 | Volume, mute (`audio.volume`, `audio.mute`) | host mixer (leave `Audio.Volume`=256) | same; `DSiVolumeSync=false` | store, per-output volumes | none | N |
| 5 | Audio route, mic (`audio.status`, `audio.mic`) | SDL default sink follows host route; mic via `Mic.InputType/Device` at launch | same, plus DSi camera device name from profile | `audio.py` | live mic toggle: poll `audio.mic` and call `micOpen/micClose` | S |
| 6 | Power: battery % (`power.status`) | `SetBatteryLevelOkay` from `percent` (low <= ~10%) | `SetBatteryLevel/Charging` from `level` | `power.status` | emu-thread poll every ~5 s | S |
| 7 | Power off / reboot / sleep (`power.*`) | DS has no power button handling: closing the emulator = off; sleep = pause + `systemctl suspend`; on resume unpause | route `power.off` through `SetPowerButtonHeld` so the guest closes cleanly; sleep as DS | `power.*`, suspend path, overlay "Sleep" row | pause-on-sleep hook; BPTWL call | S |
| 8 | Buttons: system keys, overlay hotkey (`overlay.toggle`) | map physical keys -> DS A/B/X/Y/L/R/Start/Select/D-pad + hotkeys | same + `HK_PowerButton`, `HK_VolumeUp/Down` | the daemon, per-device `buttons.toml`, the reserved-key rule | a generated melonDS input mapping per device (TOML) | N |
| 9 | Overlay (quick settings, pause) | Qt popup in the melonDS frontend, per window, same rows from `overlay.rows` | same | `overlay_model.h`, `overlay_json.h`, `overlay_trigger.h`, `overlay.rows`, look tokens | `melonds/patches/overlay` (Qt glue like `eternalos_overlay.cpp`), `StyleDs()`; actions: pause, fast-forward, swap, save/load state | C |
| 10 | Settings applet | a DS homebrew `.nds` (section 4.1) | the same `.nds` as a DSi-mode title (4.2) | `settings-app/shared/*` | a DS/DSi `main.c`, mailbox transport, melonDS-side mailbox reader | C |
| 11 | OTA (`ota.*`) | host-side update, applet page unchanged | same | whole engine and Updates page | none | N |
| 12 | Screenshot | none in melonDS; use host capture (`grim`) or patch | same | overlay row | frame-grab patch if host capture is not enough | S |
| 13 | Save states | slots `.ml0-9` per game | same; needs the same NAND+BIOS | overlay row, schema | overlay calls `saveState/loadState`; per-mode slot dir | S |
| 14 | Screens: layout, swap, sizing (`screen.*`) | Window0 top-only + Window1 bottom-only; per-device map | same | `layout_fit.h`, `screen.*` keys, `screens.toml` | live apply of changed keys | S |
| 15 | Current mode for sysbridge's `report.*` commands | **Works** (VM) | `eternalos-mode` writes `/run/eternalos/mode` (`3ds`\|`ds`\|`dsi`) on every switch and at boot (`--boot` goes through the same switch); sysbridge defaults to `3ds` when absent |
| Liveness (`app.beat`) | emu thread tick | same | supervisor | one call | S |
| 16 | Diagnostics (`report.collect`) | add melonDS log and `melonDS.toml` to the tarball (never BIOS, firmware, NAND, SD, ROMs) | same | tar builder | extra file list | N |
| 17 | Guest user state (name, language, colour, birthday, touch, Wi-Fi slot, DSi `TWLCFG`) | firmware flash edit (2.1) | `TWLCFG` + firmware edit (2.2) | schema could gain keys later; today there are none | the guest-state writer (offline tool run before launch) | C |
| 18 | Mode and file management (which BIOS/NAND set) | section 5, 6 | same | installer file import | `modes.json` manifest, user-file picker | C |

Count (18 rows): **N = 5** (rows 2, 4, 8, 11, 16), **S = 7** (rows 5, 6, 7, 12, 13, 14, 15), **C = 5** (rows 1, 9, 10, 17, 18),
plus row 3 which is N for the host and S for the optional guest mirror (counted S below). Totals: **no patch 5, small patch 8, new code 5**.

## 4. Settings applet and overlay in DS and DSi

### 4.1 DS mode: what "native" means
A DS has no OS menu; the boot menu only picks a cartridge, the GBA slot or the settings screen (GBATEK "DS Firmware", boot menu is firmware code, not ours).
So "native" = **a DS homebrew `.nds` that EternalOS's own launcher starts like any other game**. Concretely:
- Our session starts melonDS with the applet `.nds` booted directly (the CLI takes the ROM as a positional argument, `CLI.cpp:41`). The applet exits by
  `SignalStop` or by reset (BlocksDS "Exit to loader protocol", docs/Internal documentation).
- Our launcher (a frontend screen before melonDS, or the melonDS ROM list) offers Games / Settings; "Settings" runs the applet ROM.
- Pressing the system key still opens the **overlay** (frontend), which works in any game and is the only in-game surface in DS mode.
So in DS mode the *applet is a ROM we ship* (it contains no Nintendo code; it is built from our shared C99 and BlocksDS libnds), and the overlay is host UI.

### 4.2 DSi mode: appearing on the DSi Menu without modifying Nintendo files
The DSi Menu lists titles it finds in NAND by title category (dsibrew `Title_list`: 00030004 = installed DSiWare; builtins 00030005; settings app is under 00030017
"System Menu" group). melonDS can *add* titles to a NAND image with `NANDMount::ImportTitle(app, tmd, readonly)` (`DSi_NAND.h:109-110`) and also create tickets
(`CreateTicket`, `DSi_NAND.cpp:917`), and the frontend does this itself in `TitleManagerDialog.cpp` (import `.app`/`.tmd`). A homebrew title would therefore be
imported **into the user's NAND image only**; no Nintendo file is edited, our file is added, and `nand:/title/00030004/<id>/content/<id>.app` shows up like any DSiWare.
**Result (spike D3, see `docs/ds-dsi-applets.md` section 1): listed, launch refused. Original risk note:** the real DSi Menu verifies title signatures through its own code. Whether melonDS' emulated hardware accepts an unsigned title depends on that
check running in guest code that melonDS does not patch. If it refuses, the fallback is
**not** to patch Nintendo's menu but to launch the applet via the documented autostart-at-warmboot hook (title ID at 02FFD204, dsibrew `DSi_Menu`; GBATEK "DSi Autoload on Warmboot") **or**
to boot the `.nds` directly (`Emu.DirectBoot` skips the menu, `Config.cpp:103,228`) from our launcher exactly as in DS mode. So: Slice D3 is a spike that decides this
before anything is built. The applet works either way; only the *Menu icon* is at stake.

### 4.3 Toolchain
**BlocksDS** (<https://blocksds.skylyrac.net/docs/>; current release at time of research v1.16.0 per the project's releases, **verify** since the project now lives on Codeberg):
libnds, **DSWifi**, filesystem docs ("Filesystem support", "DLDI in the ARM7"), "Wi-Fi" tutorial. It builds both DS-only and **DSi-enhanced/DSi-only `.nds`** (DSi mode gives
`sd:/` through the DSi SD controller, and 16 MB RAM). Alternatives: devkitARM+libnds (older, Docker image already used by the 3DS applet); BlocksDS is recommended since it is the
maintained one and still supports the NDS target. `settings-app/shared/` is C99 with no SDK dependency by design, so it compiles unchanged.

### 4.4 Talking to sysbridge (the transport seam, `sbtransport.h`: one request line -> one reply line)
Options, best first:

| Option | How | Pros | Cons |
|---|---|---|---|
| **A. Mailbox in guest main RAM, read by the emulator** | Applet reserves a fixed region (magic, length, request, reply, sequence) in a linker-script section of the ARM9 image. The melonDS patch reads it at VBlank through the core API (`nds->MainRAM`, `NDS.h:303`, or `ARM9Read8` `NDS.h:462`), forwards the line to sysbridge, writes the reply, bumps the sequence. Twin of `eos:sb` | No network, no filesystem, same on DS and DSi, same thread model as Azahar's service (do the socket on a worker thread); works with FreeBIOS | One melonDS patch (S); the region must survive the game, so it is applet-only |
| B. Wi-Fi to the NAT host | Applet speaks TCP over DSWifi to 10.64.0.1 (libslirp's host address, `Net_Slirp.cpp:42`); a tiny loopback bridge turns it into the sysbridge socket | No emulator patch | Whether guests can reach host loopback depends on libslirp config **(unverified)**; guest Wi-Fi would have to be "connected" and slow to start; exposes sysbridge on a TCP port (must be allowlisted) |
| C. Files in the SD image | Applet writes `req.txt` on the FAT image; host watches the synced folder (`DSi.SD.FolderSync`, `FATStorage`) | No patch for DSi | Sync is at image open/close, not live **(unverified)**; DS needs DLDI; high latency |

Recommendation: **A**, and the settings page code does not change; only `transport_melonds.c` (the applet) + `mailbox.cpp` (the patch) are new.

### 4.5 The overlay
Stays a frontend patch on top. melonDS' frontend can host it: `qt_sdl` is Qt6 Widgets (same stack as Azahar's `citra_qt`), windows are `MainWindow` objects in
`EmuInstance::windowList`, a popup can be parented to each (`Window.cpp`, `createWindow` `EmuInstance.cpp:188`). The pause/resume (`EmuThread::emuPause`), state save/load,
fast-forward and swap hooks all exist as functions (section 1.3). Differences from 3DS: no "Return to HOME" row (replace with "Reset" -> DSi power-button tap, or a DS reset),
a DS style (`StyleDs()`), and **the overlay can run while the DSi Menu or any title is up** because it is host-side. One thing to settle: on Wayland (cage/sway) Azahar needed an
`xdg_popup`-type window (`docs/overlay.md`); melonDS needs the same treatment since it also uses top-level Qt windows.

## 5. Mode switching

Mode is a **session-level choice** (a small manifest, `modes.json`: id, emulator command, config template, button profile, screens, user-file set), selected from the
EternalOS launcher or a boot-time one-shot flag, as `features.md` already describes ("each mode is a manifest plus an adapter; one settings store").

| | 3DS | DSi | DS |
|---|---|---|---|
| Emulator process | Azahar | melonDS, `Emu.ConsoleType=1` | melonDS, `Emu.ConsoleType=0` |
| Config source | Azahar config | `melonDS.toml` from template | `melonDS.toml` from template |
| Button profile | 3DS map | DSi map (+ power/volume keys) | DS map |
| Screen layout | 3DS (400x240 / 320x240) | 256x192 x2, `Window0 TopOnly`, `Window1 BotOnly` | same |
| Overlay style | `Style3ds` | `StyleDs` | `StyleDs` |

A switch stops the emulator process (graceful: DSi power-button hold so guest saves flush, `DSi_I2C.cpp:196-221`), writes the next mode's config, applies the guest-state
writer (2.1/2.2) and launches. The switch itself does not need a reboot of EternalOS.

**What survives a switch:** all of sysbridge's store (volume, brightness, zone, Wi-Fi slots on the host, appearance, overlay settings), host Wi-Fi link, OTA state, the user's files.
**Per mode (does not carry over):** save states (tied to console type and BIOS/NAND: a DSi state cannot load into a DS session), game saves (per cart/mode), DS firmware vs
DSi NAND settings (separate stores; the writer copies the shared fields (name, language, colour, birthday, Wi-Fi) into each at switch), and the 3DS NAND. Screen layout and
button profile are mode properties, with `screen.*` keys remembered per mode **(new schema keys: additive)**.

### Switch transition

Every `eternalos-mode <3ds|ds|dsi>` (and the relaunches the keeper does for HOME in DS mode and for the applet) runs behind an overlay, except `--boot` (the boot splash is already up) and `--no-transition` / `ETERNALOS_NO_TRANSITION=1`:
1. **Fade out** (250 ms, ease-out) both screens over the running system to the splash void colour.
2. **Logo**: the boot splash's animation (same `motion.h` curves and baked patches, `/etc/eternalos/splash.conf`) on both panels while the old emulator stops and the next starts. A fresh trace starts when the screen is opaque and the idle highlight loops for as long as it takes; at least 600 ms on screen.
3. **Fade in** (300 ms) once the new system drew a first real frame. The check is the boot splash's: a 64x1 strip in the middle of two rows is lit (at least 16 of 64 pixels with a channel >= 64), on every output; 3DS also waits for Azahar's NDM `ResumeDaemons` log line (or 25 s), as the boot does. The client punches those two strips as transparent holes in the logo over void-coloured pixels (invisible while the emulator behind is black) and only while the logo is opaque.
4. **Failure**: past `transition.timeout_s` (60, `modes.json`) without a first frame, the default system (3DS) starts under the same logo with a fresh timeout; the logo then fades out whatever happens, `eternalos-mode` exits 3 and prints `mode: 3ds`. The overlay client also fades out on stdin EOF or 150 s without a command, so it can never stay up on its own.

Route: `overlay.c` hooks `wlr_scene_output_create` inside the compositor and only runs at output creation, so it cannot overlay a live session. The overlay is a separate client, `eternalos-transition` (`stage/splash/transition.c`, built by `stage/splash/build.sh` from the same `motion.h`), on the wlr-layer-shell `overlay` layer of the kiosk's sway, one surface per panel in `splash.conf`. No layer shell (cage, single-screen dev runs) or no binary: the switch runs without a transition. `modes/common/transition.py` is the state machine (FADE_OUT, LOGO, FALLBACK, FADE_IN), driven with an injected clock and compositor in `modes/tests/test_transition.py`; `runtime.Overlay` is the real compositor. Each switch appends its timings to `/storage/eternalos/log/transition.log`. **Origin (homes design D5):** `mode.switch {mode, game?, origin?}` -> `eternalos-mode <mode> --game F --origin HOME`. The origin is the home the game was launched from; the table is `modes.json` `origins`, planned by `modelib.return_plan`:

| origin | HOME / Return / applet Close goes to | overlay row | in melonDS |
|---|---|---|---|
| `3ds` | 3DS HOME, `eternalos-mode 3ds` with the transition | Return to HOME Menu | DS and DSi: the keeper (HOME key) or the row (`mode.return`); the DSi power-button hotkey is left unbound |
| `dsimenu` | the DSi Menu | Return to DSi Menu | in DSi mode the power button (no restart); from DS mode a switch to DSi |
| `dscart` / `dsicart` | the Games cart (`applets/eternalos-games-{ds,dsi}.nds`) of that mode; cart not installed: that mode's own menu | Return to Games | a switch with `--game <cart>` |
| none, or unknown/invalid | this system's own menu, as before (DS: firmware relaunch; DSi: power button) | Return to menu / Return to DSi Menu | emulator shortcut |

State: `<storage>/eternalos/origin` is the record (survives a crash restart and a sleep to power-off); `/run/eternalos/origin` and `/run/eternalos/home.json` ({origin, mode, label, native}; the overlay's row and the keeper read it) are derived. `eternalos-mode return` (sysbridge `mode.return`) executes the plan and clears the origin; any switch without `--origin` clears a stale one, except the settings applet (`eternalos-settings-<mode>.nds`), which keeps it so its Close goes home. `--boot` into a melonDS mode with an origin on record means the session died with a game running (crash, supervisor restart, reboot): it boots the origin's home instead of a blank DS mode. A home that is off (its files are gone, `homes.status`) is never started: a switch or a game launch to it is refused (`home_off` from sysbridge, exit 2 from eternalos-mode); a `return` or a crash restart whose origin home is off goes to the first enabled home instead (none on: exit 4, nothing starts). DS mode's own home is the Games cart when installed (`return` with no origin boots it). A sleep (SIGSTOP/SIGCONT) touches nothing. A deep sleep that reboots keeps the storage copy, but the melonDS game resume itself is not wired (the boot lands on the origin's home). Tests: `modes/tests/test_origin.py`, `tests/unit/test_ds_applet.py`, `tests/melonds/hooks_test.cpp` (rows), `tests/mode-transition.sh` (VM). `tests/mode-transition.sh` runs it in the VM.

## 6. Files the user must provide, per mode

Roles only; the user supplies their own console's files and the installer never downloads or generates them. None enter the repo or the OTA image.

| Mode | File role | Required? | What breaks without it |
|---|---|---|---|
| DS | ARM9 BIOS (4 KB) | Optional | melonDS' built-in **FreeBIOS** (`Emu.ExternalBIOSEnable=false`, `EmuInstance.cpp:857-882`, `src/FreeBIOS.cpp`, source in `freebios/`) boots most software but is not bit-exact (some titles and the stock boot animation differ); **(unverified: compatibility list)** |
| DS | ARM7 BIOS (16 KB) | Optional | same |
| DS | Firmware (flash image, 128/256/512 KB; `DS.FirmwarePath`, checked `EmuInstance.cpp:559-588`) | Optional | melonDS generates one (`generateFirmware`, :946): works; boot menu/firmware settings app are melonDS's simplified ones and DS Wi-Fi slots live in a side file (:953) |
| DSi | ARM9i BIOS (64 KB) and ARM7i BIOS (64 KB) (`DSi.BIOS9Path`, `DSi.BIOS7Path`, `Config.cpp:246-247`) | Optional only for **direct boot** of a DSi-enhanced ROM; FreeBIOS also has TWL variants (`EmuInstance.cpp:902-927`) | With `DSi.ExternalBIOSEnable=false` melonDS uses FreeBIOS-TWL; booting the real menu needs the real ones **(unverified)** |
| DSi | Firmware (`DSi.FirmwarePath`, verified :591-615) | Required for non-direct DSi boot (`verifySetup` :640-680) | no real boot menu |
| DSi | **NAND image** (`DSi.NANDPath`, :618-636; mounts, TWLCFG, titles) | Required to boot the DSi Menu, DSiWare, System Settings, per-console features (`verifyDSiNAND(!extbiostwl || directboot)`: optional only with FreeBIOS or direct boot) | no DSi Menu, no TWLCFG to sync (so 2.2 is a no-op), DSiWare not installable |
| DSi | SD card image or folder (`DSi.SD.*`) | Optional (we can create an empty one) | DSiWare ".bin" import and the applet's SD files unavailable |
| Both | Game files (`.nds`, `.dsi`; own dumps) | Required to play | nothing to run |
| 3DS (reference) | the user's own 3DS system files | existing rule | |

### 6.1 The set Kyle supplied is the full list, and where melonDS reads each file
Checked against `verifySetup` (`EmuInstance.cpp:640-680`) and `loadFirmware` (:992-1010): **DS BIOS7 + BIOS9 + firmware (DS) and BIOS7i + BIOS9i + firmware + NAND (DSi) is everything each mode needs.** No other file is required (SD image and games are separate, section above).
One cross-mode rule: the DS BIOS pair is a *separate* switch (`Emu.ExternalBIOSEnable`) from the DSi pair, and `verifySetup` checks the DS BIOS files whenever that switch is on, **even in DSi mode**. So with the full set, install all of it and turn on both switches.

| Mode | `melonDS.toml` keys (`Config.cpp` line) | Value |
|---|---|---|
| DS | `Emu.ConsoleType` (:227) | `0` |
| DS | `Emu.ExternalBIOSEnable` (:238) | `true` |
| DS | `DS.BIOS9Path` / `DS.BIOS7Path` / `DS.FirmwarePath` (:240-242) | paths to the user's files |
| DS | `Emu.DirectBoot` (:228) | `false` to run the real firmware boot, `true` to skip it |
| DSi | `Emu.ConsoleType` | `1` |
| DSi | `Emu.ExternalBIOSEnable` + `DS.BIOS9Path` / `DS.BIOS7Path` | on, same DS paths (DSi mode still verifies them) |
| DSi | `DSi.ExternalBIOSEnable` (:244) | `true` |
| DSi | `DSi.BIOS9Path` / `DSi.BIOS7Path` / `DSi.FirmwarePath` / `DSi.NANDPath` (:246-249) | paths to the user's files |
| DSi | `Emu.DirectBoot` | `false` to boot the DSi Menu from the NAND |

Notes: melonDS opens the NAND read/write (`verifyDSiNAND`, :618-632), so it must sit on writable storage and be backed up before first use; changed firmware is saved to `<firmware path><instance suffix>` (:682-702, :1426-1432), and the original is only read. Files go under a private per-user dir outside the repo and image, never in OTA payloads or `report.collect`.

Regional note: the NAND carries the region; the DS and DSi firmware's language set follows the NAND. Mixing a NAND with a mismatched firmware is the user's problem; the
installer's file picker should read the headers and refuse obvious mismatches (new code, part of slice D7).

## 7. Open questions, ranked

1. **ANSWERED (listed, launch refused; direct boot it is). Does an unsigned homebrew title show on, and launch from, the emulated DSi Menu?** (4.2) Decides whether the applet has a Menu icon or only a launcher entry. Spike: import one trivially built `.nds` as a title into a user NAND, boot, observe. 1 run, needs a real NAND from the user.
2. **Guest-visible Wi-Fi and its slot semantics.** Answered: melonDS' built-in AP always accepted, so `melonds/patches/0008` silences it (scan, association, traffic, DS and DSi) while `wifi.status.linked=false`; still to check on a device (link down, up, and back mid-test). Also whether DSi System Settings lists WPA slots 4-6 as expected (2.2). Spike with a generated firmware + a user firmware, 1-2 runs.
3. **The mailbox transport (4.4 A) under the DSi menu and games:** can the applet's reserved RAM region be read reliably by the emulator when the applet is a DSi title (16 MB RAM, DSi memory layout) and when the DSi Menu is the foreground title? If not, fall back to B or C. 1 run.
4. **Quality of FreeBIOS on the device** for DS-mode games (unlisted compat; the user may need real BIOS/firmware). Needs a game test list the user provides.
5. Performance of melonDS on RK3568 (RG DS) with OpenGL vs software renderer; 2-window dual-screen vsync (`Screen.VSyncInterval`, `Config.cpp:55`). Device run.
6. Does a zone change (`time.zone`) apply live in melonDS or need relaunch? (1.3) Minor.
7. Camera on DSi: does the Duo's camera map cleanly to `DSi.Camera*.DeviceName`? Minor; device check.
8. Licence/packaging: melonDS is GPLv3 and has no Android build requirement, but an SDL/Qt dependency set on the Qualcomm image (Qt6 Multimedia) must ship. Check on first build.

## 8. Slice list for the later build (work step, not days)

| Slice | What | Runs |
|---|---|---|
| D1 | Pinned melonDS build + patches dir (`melonds/patches/`, same scheme as Azahar), VM boot of a DS game and DSi menu with FreeBIOS, dual window top/bottom | 2 |
| D2 | Config generator (TOML templates per mode, TZ, SD/NAND/firmware paths, input map from the profile) + `modes.json` + mode switch in the session | 2 |
| D3 | **Spike: unsigned title on the DSi Menu** and warmboot-launch fallback (open question 1) | 1-2 |
| D4 | Sysbridge client patch in melonDS (clock via TZ, battery poll, power-button/lid, `app.beat`, mic toggle, volume off `DSiVolumeSync`) = `0001`+`0003` equivalents | 2-3 |
| D5 | Overlay port (Qt glue, `StyleDs`, pause/ff/swap/state/screenshot actions, popup window type on cage/sway) | 3 |
| D6 | Guest-state writer: DS firmware blocks + DSi `TWLCFG` via `DSi_NAND::NANDMount` (offline tool, CRC/hash correct, tests with generated images) | 2-3 |
| D7 | DS/DSi applet: BlocksDS `main.c`, `transport_melonds.c`, mailbox reader patch, host unit test of the mailbox, install into mode's SD/NAND | 3-4 |
| D8 | Installer file import per mode (files list in section 6, header checks, no downloading) + `docs/installer.md` update | 1-2 |
| D9 | Integration tests: QEMU VM suite additions for each mode (boots, overlay, applet round trip) | 2 |
| D10 | RG DS / Duo device checks (performance, input, audio, suspend) | 2-3 |

Rough total **18-25 runs**; D1-D2 first, D3 early because it decides D7's shape, D4-D6 parallelisable after D2.

## 9. Not covered
No melonDS build was done and no Nintendo-dependent behaviour was run; every melonDS claim is from reading source at the pinned commit. Real-BIOS vs FreeBIOS compatibility,
the DSi title-signature behaviour, libslirp's host-loopback reachability and Qt's timezone caching are the facts to verify first (marked above).

## 10. Built: D1 (melonDS build), D2 (mode switch) and the script-reachable hooks of D4

Everything here is new files (`modes/`, `melonds/`, `tests/modes*.sh`, `tests/guest/*`) and **no melonDS source patch**: `melonds/patches/` was empty on purpose. The D4/D5 patch series (mailbox, beat, battery, lid, power button, brightness, overlay, state hooks) has since landed: `docs/melonds-patch.md`, rows below marked *patch*.
VM boot-to-menu (Mac, HVF, host idle): DS 11.6 s, DSi 10.7 s on the final run (8.2 / 8.3 s on an idle host, 28 s on a busy one); measured from `eternalos-mode` start, so it includes stopping the old emulator and writing the config.
Run it: `melonds/build.sh && melonds/extra-libs.sh && tests/modes.sh` (Mac, arm64 VM under HVF; needs the user's own DS/DSi files, see `tests/modes-disk.sh`).

| Piece | What | Where |
|---|---|---|
| Pinned build | melonDS `068ef39` (section 1 pin), Debian trixie arm64 container, same shape as `host/mac/build.sh`'s Azahar step; ccache volume shared with Azahar, build tree in docker volume `eternalos-melonds-build`, source in `$ETERNALOS_WORK/melonds-src` (all outside the repo) | `melonds/{PIN,Dockerfile,build.sh,container-build.sh,extra-libs.sh}` |
| Mode manifest | `modes.json`: `3ds`, `ds`, `dsi`; files per mode (roles, not names), HOME action, DS key map (Qt codes), gamepad map (**unverified**), melonDS binary and window titles | `modes/modes.json` |
| Config generator | `build_config()` -> `melonDS.toml` + launch env, per mode: console type, BIOS/firmware/NAND paths (both BIOS switches in DSi mode, section 6.1), two windows (`Window0` TopOnly, `Window1` BotOnly; one window with both screens on a one-output session), renderer and `gfx.resolution`, input, `Audio.Volume=256`, `DSiVolumeSync=false`, per-mode state/save dirs | `modes/common/modelib.py` (32 unit tests: `python3 -m unittest discover -s modes/tests`) |
| Switch | `eternalos-mode <3ds\|ds\|dsi> [--game f]`, `status`, `config`, `state save\|load`, `--boot`: refuses when files are missing (before stopping anything), closes the running emulator through sway (Qt shuts down normally; SIGTERM/SIGKILL only on timeout), writes the config, starts the next one inside the kiosk's sway, records the mode. Only the settings store survives | `modes/eternalos-mode`, `modes/common/runtime.py` |
| Files | Under `/storage/eternalos/system/{ds,dsi}/` (roles `bios9 bios7 firmware`, `bios9i bios7i firmware nand`), states under `/storage/eternalos/states/<mode>/`; none ever enters the repo, image or OTA | `modes/modes.json` |
| Keeper | One small process per melonDS session: sysbridge liveness, DS HOME, hybrid-sleep requests | `modes/common/agent.py` |

### Per-hook status (the D4 table of section 3, script-first)

| Hook | Status | How, and what is left |
|---|---|---|
| Boot DS firmware menu / DSi Menu, no game | **Works** (VM) | `melonDS -b always` with the generated config; DS BIOS/firmware, DSi BIOS/firmware/NAND from the user's files |
| `--game` | **Works** (VM, own homebrew test file `tests/guest/mkhomebrew.py`) | positional argument, `Emu.DirectBoot=true` |
| Two panels | **Works** (VM) | sway rules registered at run time through `swaymsg` (same scheme as Azahar's in `tools/screens_conf.py`), then melonDS's own fullscreen hotkey (F11, bound in the generated config) tapped once through uinput so the menu bars go too. **TODO (shared file, left alone):** put the two `for_window` lines in `tools/screens_conf.py` so the image carries them |
| Clock and zone | **Works** | `RTC.SyncToHost=true`; `TZ` from `settings.all` `time.zone` into the process environment. A zone change while melonDS runs needs a relaunch (open question 6: not measured) |
| Volume, mute, brightness | **Works with nothing added** | host-side (sysbridge mixer and backlight); melonDS stays at 256 and `DSiVolumeSync=false`. Guest-visible brightness (BPTWL 0x41) is D4 patch work |
| Sleep (suspend) | **Works** (VM: the hook run exactly as systemd-sleep calls it; a real suspend is **not testable on QEMU arm64**: no wakeable S3, `system_wakeup` is refused; `SLEEP_REAL=1 tests/modes.sh` tries it with an RTC alarm and can wedge the serial console) | `modes/common/sleep-hook` (systemd-sleep): SIGSTOP before, SIGCONT after. SIGSTOP was chosen over melonDS's pause hotkey: the hotkey is a toggle with no readable state and needs synthetic input while the session goes down |
| Sleep (deep: save, power off, load on boot) | **Patch answers `app.poll`/`app.ack` itself (VM, fake sysbridge); the keeper's uinput adapter is the fallback for a stock melonDS; not run against `sysbridge/sleep.py`** (branch `eternalos-sys-sleep`, not on main) | `agent.py` answers `app.poll` `save`/`load` with melonDS's own state shortcuts (Shift+F8 / F8 = reserved slot 8) and acks `app.ack`; `eternalos-mode state save\|load` is the same code. **TODO:** once `sleep.py` is on main run the hybrid-sleep VM test with a melonDS mode; the session start must read `<storage>/eternalos/mode` (`eternalos-mode --boot`) so a resume boots the right emulator. The resume marker has no mode field today |
| HOME tap | **Works** (VM) | the daemon taps B in every mode. DSi: melonDS binds B to its DSi power button, a tap resets the guest to the DSi Menu (same process). DS: the keeper sees B on evdev and relaunches the DS menu (a game is closed cleanly first). Long press opens nothing (overlay is D5) |
| Language, name, birthday, colour | **Works for DS, deferred for DSi** | `Firmware.*` override keys written from optional settings keys `user.name/language/birthday/colour` (none exist in the schema yet; bad values are ignored). In DSi mode melonDS applies them by writing the NAND, so it stays off until D6 |
| Liveness (`app.beat`) | **Patch: works** (VM, fake sysbridge: beats every 3 s, none during a 14 s loop hang, back after) | the patched emulator beats from `EmuThread::run`; the keeper (`agent.py`) stays quiet while `melonds-status.json` is fresh and keeps the process-alive stand-in only for a stock melonDS |
| Battery to the guest | **Patch: works** (VM) | `power.status` every 2 s into the DS Powerman bit / DSi BPTWL level and charging, re-asserted every 100 ms |
| Power button, lid | **Patch: works** (VM, via the control line) | `power hold/release/tap/off`, `lid open/closed` (close also sends `power.sleep`). **Left:** a caller (sleep hook / key daemon / logind glue) has to use the control socket; `power.status` has no `lid` field yet |
| Overlay, screenshot, save-state UI, fast forward | **Patch: works** (VM) | HOME-held `overlay.toggle` -> pause, popup over both windows, DS/DSi rows; own screenshot grab; states and the deep-sleep `app.poll`/`app.ack` protocol answered by the emulator itself. **Left:** native DS/DSi look pass, OpenGL-renderer screenshot, device run |
| Mailbox transport (applets) | **Patch: works** (VM, homebrew stub: request forwarded to the fake sysbridge, reply found in guest RAM) | `melonds/eternalos/mailbox.h`, guest header `mailbox_guest.h`; the applet's `transport_melonds.c` is still to be written |
| Guest-visible brightness (DSi) | **Patch: works** (VM) | one value both ways, `docs/melonds-patch.md` |
| Wi-Fi gating, mic toggle live, screen layout live | **Deferred** | not in this patch (sections 3 and 4) |

### First run in the DS and DSi homes (proven 2026-12-16, melonDS built from the pin, headless in a container, the user's own files, private screenshots)
Run: `modes/common/modelib.build_config` output as the home's `melonDS.toml`, `melonDS -b always` (the firmware menu), settings as a fresh first boot leaves them
(`user.nickname` EternalOS, `user.language` en, `user.birthday` 1-1, `time.zone` UTC), then the wizard's French. The check is the picture; nothing of the user's files is in the repo.

| Card | Home | Native first-run screen? | Values |
|---|---|---|---|
| DS only | DS | **No**: straight to the DS menu (a real console's firmware dump has valid user settings, both copies CRC-checked) | nickname EternalOS, language en; with the wizard's French the DS menu is French (fixed: the wizard language now also sets `user.language`). Clock follows the zone (UTC until set). Touch: melonDS' identity calibration, no screen |
| DSi only | DSi | **No**: straight to the DSi Menu | before the fix the NAND's own nickname and language showed whatever setup collected (override was off in DSi); now nickname and language from settings reach the NAND work copy (French menu, `16/12` date, nickname Ada in the run) |
| All homes | the first enabled (3DS), or the card's `start_home` | as above per home | `start_home` is seeded once into `session.mode` (`docs/firstboot.md`) |

Where a screen does appear: a **never-configured firmware** (user settings blank, a synthetic test, both copies erased) shows the firmware's own multilingual "System settings have been lost" screen in the DS
home even with EternalOS' overrides on; melonDS only edits fields of a valid block. Left as is (a console dump is always configured; a writer that builds a valid block into a firmware work copy is the fix if a user hits it).
A blank DSi *firmware* flash does not matter: the DSi Menu reads the NAND's TWLCFG. A blank NAND TWLCFG was not tried (it needs the NAND decrypted offline).
Setup itself (the wizard) does not run in these homes; see `docs/firstboot.md` ("What the first boot shows in each home").

### Wired into the image (was: TODO lines for shared code)
- **Install:** `modes/` at `/opt/eternalos/modes` (`/usr/local/bin/eternalos-mode` and `/usr/lib/systemd/system-sleep/eternalos-modes` are overlay symlinks), melonDS at `/opt/melonds/melonDS`, its runtime packages (`melonds-out/runtime-packages.txt`) apt-installed. Mac: `host/mac/build.sh` (copies `modes/` and `$ETERNALOS_WORK/melonds-out/melonDS` when present; run `melonds/build.sh` first), Linux: `MELONDS_DIR=<dir> image/build-system.sh`. `melonds/extra-libs.sh` is no longer needed for the image (VM-only leftover).
- **Session start:** the generated `sway.conf` runs `eternalos-boot` (`eternalos-mode --boot`, Azahar directly when the modes are not installed). The last-used system is the sysbridge setting `session.mode` (the `<storage>/eternalos/mode` file is the fallback and what the sleep path reads). The one-output `cage` path still starts Azahar only. `/run/eternalos` is created for the session user (tmpfiles), `kiosk.service` also kills a stuck melonDS on stop.
- **Sway rules:** `tools/screens_conf.py` carries the three melonDS `for_window` lines (windows `[w1]`/`[w2]`; fullscreen stays melonDS's own F11, tapped by the keeper). The run-time rules in `runtime.py` stay as a no-harm fallback.
- **uinput:** udev rule `70-eternalos-uinput.rules` (group `input`, 0660) and `modules-load.d/eternalos-uinput.conf`; the session user is in `input`.
- **sysbridge:** keys `session.mode` (3ds|ds|dsi), `user.language` (ja en fr de it es), `user.nickname` (max 10), `user.birthday` (`M-D`); commands `mode.current` -> `{mode, modes}` (the running mode from `/run/eternalos/mode`, else `session.mode`) and `mode.switch {mode}` (stores `session.mode`, starts `eternalos-mode <mode>` as the session user, detached). The request field is `mode`, not `id` (`id` is the request id). `user.colour` is still read when present but is not a schema key yet. Language/name/birthday are written to the DS firmware override only; in DSi mode they stay off (D6).
- **System files:** `/storage/eternalos/system/{ds,dsi}/` (was `files/`); `games/<mode>/`, `saves/`, `states/` are the card layout's other directories.
- **Test:** `tests/modes.sh` now runs on the image's own install (`tests/modes-disk.sh` only carries the user's files and the test homebrew); it also covers `mode.current`/`mode.switch` and a `kiosk` restart booting the last-used mode.
