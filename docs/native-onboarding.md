# Native onboarding: the first boot is the start home's own first-run

After the first run, the same read-back keeps going for every later change a home makes: `docs/home-settings.md`.

Kyle 2026-12-16: "I don't want our own startup on the device. I want it to start with the home onboarding from the beginning."
So the device has **no EternalOS setup screen**. The first boot starts in the card's start home (`system/setup.json` `start_home`, else the first
enabled home; `docs/firstboot.md`), and that home shows its own first-run: the 3DS initial setup, the DS firmware's settings screen, or the DSi
initial setup. Only the start home does. EternalOS reads back what that first-run wrote and syncs it to the device and the other homes.

What is left of EternalOS' own client on the device: the **install** progress screen (processing the 3DS files that came with the install) and the **files-missing** screen (no home
has its files: the card is broken or swapped; it says to set the card up again with EternalOS Connect, with one Retry). Both are progress or error states, not onboarding,
and **the device never asks for system files**: Connect's install flow collects them (a Requirements step: any one home's files are required, the others optional and addable later from Connect Manage). Crash-report consent is not asked at first boot: `reports.auto` stays "ask" and
the question comes with the first report (`docs/crash-reports.md`).

## How each home is made to run its own first-run

Every write goes to a EternalOS work copy. The user's own files on the card (`system/3ds`, `system/ds`, `system/dsi`) are only ever read.
Code: `modes/common/guestcfg.py` (formats, pure bytes), `sysbridge/firstboot.py` `FirstBoot.onboard_*` (state, files, sync).

| Home | Work copy | Marked "setup not done" by | Read back from | Source of the layout |
|---|---|---|---|---|
| 3DS | Azahar's config savegame `azahar-emu/nand/data/<32 zeros>/sysdata/00010017/00000000/config` (Azahar's own data, made by the install from the user's files) | block `0x00110000` (system setup required) set to 0; no config yet: a new 0x8000-byte config with only that block (Azahar fills the rest from its defaults on first use) | blocks `0x000A0000` name, `0x000A0001` birthday, `0x000A0002` language, `0x000B0000` country, `0x00030001` user time offset, `0x00080000..2` Wi-Fi slots; done = block `0x00110000` no longer 0 | azahar-src `src/core/hle/service/cfg/cfg.{h,cpp}` (`IsSystemSetupNeeded`: `(v & 0xFFFF) == 0`, default 1), `cfg_defaults.cpp` |
| DS | `<card>/eternalos/state/ds/firmware.bin` (new: `modes.json` `fwcopy`) | both user-settings copies (header `0x20` x8, 2 x 0x100) erased to `FF` | the newer copy with a valid CRC16 (init FFFFh over 0x00..0x6F at 0x72); access points: 3 slots at user offset - 0x400 (CRC16 init 0 at 0xFE) | melonDS `src/SPI_Firmware.{h,cpp}`, GBATEK "DS Firmware User Settings" / "Wifi Internet Access Points" |
| DSi | the NAND work copy `state/dsi/nand.bin` (TWLCFG0/1.dat in `shared1`), plus `state/dsi/firmware.bin` for the Internet settings | SHA-1 of both TWLCFG copies zeroed, through `melonDS --eternalos-dsi-nand twlcfg-get/twlcfg-put DIR` (new verbs, `melonds/eternalos/dsi_launch.cpp`; 16 KB files only) | the newer valid copy (SHA-1 over 0x88..0x1AF, counter 0x81): language 0x8E, country 0x8D, RTC offset 0x90, colour 0xCC, birthday 0xCE, nickname 0xD0; Wi-Fi from the DSi firmware's 3 WPA-capable slots (user offset - 0xA00, second CRC16 at 0x1FE) | melonDS `src/DSi_NAND.h` `DSiFirmwareSystemSettings`, `DSi_NAND.cpp` `ReadUserData`/`UpdateHash` |

Found on the way: melonDS writes the guest's firmware changes back to `DS.FirmwarePath` / `DSi.FirmwarePath` (instance 0 has no file suffix,
`EmuInstance.cpp` `firmwareSave`). Those were the user's own `firmware.bin` files. DS, DSi and TWiLight now run on a firmware copy
(`workcopy.prepare_firmware`, copied again only when the user replaces their file, same rule as the NAND copy).

While the start home onboards, melonDS' settings override (`Firmware.OverrideSettings`) is off for it (`build_config(onboarding=True)`): the
override would write a valid user block or TWLCFG hash back and skip the first-run, and it would put EternalOS' defaults over the user's answers.

## When it happens

1. `eternalos-mode --boot` calls `firstboot.seed_start` (as before). It now also records the onboarding home once, as soon as a home is enabled:
   `firstboot.json` `onboard = {home, state: pending}` (`none` for the 3DS apps and TWiLight homes, which have no first-run, and for a card whose state shows the old wizard
   finished: an existing device keeps its settings, and VM test images that mark setup done boot straight to HOME as before).
2. Before the home starts, its work copy is marked once (`firstboot.onboard_arm {home}`, state `armed`): eternalos-mode for DS and DSi
   (`modelib.switch`, after the work copies are made), `eternalos-azahar` for 3DS (after the install, not for the 3DS apps home). Other homes get `onboarding: false` and are not touched.
3. Read-back (`firstboot.onboard_sync {home}`): eternalos-mode after every stop, `eternalos-azahar` before every Azahar start, and a sysbridge
   thread every 10 s while the 3DS or DS first-run is under way (their files can be read while the emulator runs). The DSi is read only after
   melonDS stopped: its TWLCFG is inside the NAND melonDS holds open. Nothing changes until the home wrote valid settings; then they are synced once (state `done`).

## What is synced, and where it goes

The user is asked once: what the start home's first-run answered is stored as the user's own and given to every other home at its next start (`docs/home-settings.md`); a default is never given. Date and time set later in any home move the handheld's clock.

| Answer | 3DS | DS | DSi | Goes to |
|---|---|---|---|---|
| Language | yes | yes | yes | `user.language` when it is one the DS/DSi can show (ja en fr de it es); a DS/DSi start hands it to the 3DS home once (`language_pending`, patch 0005) |
| Nickname, birthday | yes | yes | yes | `user.nickname`, `user.birthday` (the guest-state writer, `modelib._user_overrides`, gives them to the other homes) |
| Colour, country | read | colour | both | read only: no settings key yet |
| Date and time | `0x00030001` (ms, **unverified** in Azahar) | RTC offset 0x68 (s) | RTC offset 0x90 (s) | time zone and clock, below |
| Wi-Fi access point | slots (CRC32-checked; layout from 3dbrew, **unverified**) | open/WEP slots | WPA/WPA2 slots (password, else the PSK as hex) | the first one -> `wifi.slot_set` slot 1, then `wifi.connect` in the background |

Time zone and clock (the first-runs ask for a local time, never a zone):
- the card's `system/setup.json` `"time_zone"` (Connect writes it) wins. If the entered time is more than 2 minutes from what that zone says,
  the clock is set to the user's time (`time.set`).
- otherwise the zone is derived from the entered local time: offset from the host's UTC, rounded to whole hours, `Etc/GMT-N` (POSIX signs are
  inverted). Half-hour zones round to the nearest hour, and there is no daylight saving until the user picks a real zone in Settings.
- the guest clocks follow the host clock (melonDS `RTC.SyncToHost` and `TZ`), so the first-run's offset is the zone offset.

## What has been checked

- Formats: `tests/unit/test_onboarding.py` (synthetic bytes only): the 3DS config (blank, mark, add a missing block, large blocks, read-back,
  Wi-Fi CRC32), DS user settings (CRC, newer copy, corrupt copy skipped, mark leaves the rest of the file byte-identical, bad header refused),
  DS and DSi access points, TWLCFG (hash, invalidate, newer counter). Routing: start home once, others untouched, originals never written,
  a symlinked work copy refused, sync waits, zone and clock rules, hooks that fail do not stop the sync, DSi never read while running.
- The user's own DS and DSi firmware (2026-12-16, read-only, nothing saved): both parse with valid CRCs, the effective copy has a known language,
  nickname and birthday; marking changes only the user-settings area. Neither holds a configured access point, so AP read-back is checked on synthetic data only.
- The DS firmware's own "settings lost" screen with both copies erased was already seen in the DS home (`docs/ds-dsi-integration.md`, "First run").

## Open (needs the VM or the headless container, the user's files)

- **3DS proof**: an install, then Azahar with the marked config: does HOME start System Settings' initial setup, and does finishing it land on
  HOME with block `0x00110000` set to 1? Also: the region is pinned to the installed HOME (`docs/firstboot.md`), so the setup's country list is that region's. Check
  `0x00030001` units and that the setup's date/time screen writes it in Azahar (Azahar's clock may ignore it).
- **DSi proof**: does a NAND with both TWLCFG hashes zeroed start the DSi's initial setup (rather than an error), and does finishing it write
  both copies back valid? The `twlcfg-*` verbs build with melonDS (`melonds/build.sh`), not compiled here (syntax-checked against melonDS' headers only).
- **DS proof of completion**: finish the settings screen, check the work copy holds a valid block, and that the DS menu follows.
- 3DS Wi-Fi slot layout (3dbrew): a wrong guess reads as no access point (the CRC32 fails), never a wrong one. Verify with a slot the setup wrote.
- `firstboot/` (the client) is now only the two screens (the wizard and the files step are gone). Its sysbridge wizard commands (`firstboot.options`, `firstboot.complete`, `detect_zone`) have no caller on the device any more; removing them with their tests is a clean-up for later.
- Pre-answering HOME's Theme Shop notices (`docs/firstboot.md`) is unchanged.

## What Connect's install flow should still ask

- **Start home** (`start_home`): which home the first boot opens, so which first-run the user sees.
- **Time zone** (`time_zone`, a tz name such as `Europe/Paris`): none of the three first-runs asks for one. Without it the zone is a whole-hour UTC offset.
- **Wi-Fi** is optional: only if the files are to download over the air on the device. Otherwise the user enters it in the home's own Internet settings.
