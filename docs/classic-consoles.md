# Older consoles (classic games)

Optional, beta. Games for older consoles run in RetroArch cores on the RG DS's own aarch64 Linux. They show up as 3DS HOME tiles through the
forwarder system (`docs/forwarders.md`), so there is nothing to launch by hand. Code: `games/consoles.py` (the one table and the detection),
`modes/common/retro.py` (the config RetroArch is started with), `retroarch/` (the build), `tests/classic-vm.sh` (generated games), `tests/classic-motion.py` (homebrew).

## What the user sees

1. Files go into the card's `games/` folder (Connect, a card reader or USB), in any sub-folder except the top-level `3ds`, `ds` and `dsi`.
2. On the next sync each game that is recognised gets its own tile inside one HOME folder per console. New Game Boy and Game Boy Color tiles go into separate folders. Existing tiles keep their positions. Neo Geo Pocket Color uses `NGP Color` to fit the 17-character limit. The title comes from the file name (the
   `(...)` and `[...]` tags are dropped). The icon is drawn by us per console (`consoles.icon`, our own 3x5 pixel font, a Fold-style palette,
   no maker logo, no box art, no scraping, no network).
3. Tapping the tile plays the EternalOS transition, then the game runs full screen on the top screen. The bottom screen shows a small EternalOS
   panel: the console name and "HOME: back". The emulator's own menu is never shown. HOME returns to the home the tile came from.
4. Settings (key names are ours until the shared screen keys land on main, then repoint): Overlay > Classic Consoles in the 3DS settings app, Controls > Classic consoles in the DS and DSi apps (a sub-page, not a tile).

| Row | Values | RetroArch config |
|---|---|---|
| Screen (`classic.screen.mode`) | Fit / Fill | `aspect_ratio_index` (22 core-provided for Fit, 24 Full for Fill: positions in the pinned RetroArch's `enum aspect_ratio`, `modes.json` `retroarch.aspect`; they were 21/23 (Square pixel, Custom) until the arm64 VM run, 2026-12-16) |
| Integer scale (`classic.screen.integer`, default on) | Off / On; works with Fit, not with Fill (greyed in the 3DS app, which says "Not with Fill."; the DS/DSi apps show it and the launch ignores it with Fill) | `video_scale_integer` |
| Smoothing | Off / On | `video_smooth` |
| Handheld LCD look | Off / On (GB, GBC, GBA only) | `video_shader_enable` with `retroarch/shaders/eternalos-lcd.glslp`, our own shader |
| Save on exit | On / Off | `savestate_auto_save`, `savestate_auto_load` |
| Games found, Needs BIOS | read-only summaries | from `classic.status` (per console list in the reply) |

No per-core options, on purpose. Saves and states go to `<storage>/eternalos/saves/retro/<game id>` and `.../states/retro/<game id>`.
The config is written at every launch (`retro.build_cfg`, atomic, mode 0600); only the number of keys is ever logged.

## Cores (one set for every device; the user decides what is playable)

The cores are pinned by commit, one `.pin` file per core (`retroarch/cores/*.pin`, `mupen64plus/core.pin`: repo, commit, licence), copied from the maintainers' tested list, so
what was tested there is what runs here. `retroarch/pin-record.json` records the list entries the pins came from; `tools/sync-core-pins.py --check` and
`tests/unit/test_core_pins.py` fail when a pin was edited by hand or drifted from that record. To bump a core: bump it in the list, rerun the sync (maintainers only,
it reads the list from a private checkout set by `PIN_SOURCE_REPO`, `PIN_SOURCE_REF` and `PIN_SOURCE_FILE`), rebuild, rerun `tests/classic-vm.sh`.

| System | Core (lock id) | Pinned commit | Licence (per the lock) | Delivered as |
|---|---|---|---|---|
| NES | arqNES (`armnes`) | `0af33d4934` | GPL-2.0-or-later | `arqnes_libretro.so` |
| SNES | Supafaust (`supafaust`) | `642d1d1b66` | GPL-2.0-or-later | `mednafen_supafaust_libretro.so` |
| Game Boy, Color, GBA | mGBA (`mgba`) | `7a12d6d4b9` | MPL-2.0 | `mgba_libretro.so` |
| Genesis / Mega Drive | ClownMDEmu (`clownmdemu`) | `f839503654` | AGPL-3.0-or-later | `clownmdemu_libretro.so` |
| PC Engine | Beetle PCE Fast (`pce`) | `4eee99c451` | GPL-2.0-or-later | `mednafen_pce_fast_libretro.so` |
| PlayStation | PCSX ReARMed (`pcsx`), ari64 dynarec | `0509952862` | GPL-2.0-or-later | `pcsx_rearmed_libretro.so` |
| PSP | PPSSPP (`ppsspp`), libretro target, GLES | `30ac244e06` (v2.0) | GPL-2.0-or-later | `ppsspp_libretro.so` + `system/PPSSPP/` assets |
| Dreamcast | Flycast (`flycast`), libretro target | `5aa091fde6` (v2.7) | GPL-2.0-or-later | `flycast_libretro.so` |
| Saturn | Yaba Sanshiro (`yabasanshiro`) | `09ed8e5b2e` | GPL-2.0-or-later | `yabasanshiro_libretro.so` |
| N64 | mupen64plus-core (`n64`), **standalone app** | `dc1411a196` | GPL-2.0-or-later | `/opt/mupen64plus/` |
| Master System, Game Gear, SG-1000 | `gearsystem` | `0ec65baab3` | GPL-3.0-or-later | `gearsystem_libretro.so` |
| Atari 2600 | `stella` | `514efcfea1` | GPL-2.0-or-later | `stella_libretro.so` |
| Atari 7800 | `prosystem` | `8a88014287` | GPL-2.0-or-later | `prosystem_libretro.so` |
| Atari Lynx | `beetlelynx` | `fcdefcfb3c` | GPL-2.0-or-later | `mednafen_lynx_libretro.so` |
| Neo Geo Pocket, Neo Geo Pocket Color | `neopop` | `a50d5ac288` | GPL-2.0-or-later | `mednafen_ngp_libretro.so` |
| WonderSwan, WonderSwan Color | `cygne` | `4b01295838` | GPL-2.0-or-later | `mednafen_wswan_libretro.so` |
| ColecoVision | `gearcoleco` | `e8d9ed7ab1` | GPL-3.0-or-later | `gearcoleco_libretro.so` |
| Pokémon mini | `pokemini` | `132111b763` | GPL-3.0-or-later | `pokemini_libretro.so` |
| Intellivision | `freeintv` | `ef3e0fe322` | GPL-2.0-or-later | `freeintv_libretro.so` |
| MSX | `bluemsx` | `e3086eb5d3` | GPL-2.0-or-later | `bluemsx_libretro.so` |

The sync tool rejects non-commercial and GPLv2-only licences. The build includes hidden candidates so the next VM run can use the same binaries.
The old light cores (FCEUmm, bsnes-mercury, Gambatte) are gone; mGBA plays Game Boy and Game Boy Color too, too. The `arq*` cores marked
`optIn` in the lock (arqSNES, arqGBA, ...) are spike cores, not defaults, so they are not used here.
**Differences from the lock's builds:** the libretro cores are built from the pinned commits with **none of the lock's patches** (netplay and
rollback determinism, state-size and a few accuracy fixes such as clownmdemu's quick-timing and mGBA's block-transfer fix) and for plain Linux aarch64, not its
Android recipes; PPSSPP and Flycast are their upstream libretro targets, not standalone hosts. Adopting the accuracy patches is a follow-up.

**N64** is the stock Mupen64Plus run as its own app the way Azahar and melonDS run (`mupen64plus/`): the lock's mupen64plus-core commit, plus the 2.6.0 release of
`mupen64plus-ui-console` (the command-line frontend), `-video-rice` (OpenGL ES), `-audio-sdl`, `-input-sdl` and `-rsp-hle` (`mupen64plus/*.pin`, no lock
entry: the lock's N64 build runs ParaLLEl-RDP and ParaLLEl-RSP through host glue that is not carried over; rice is the less accurate and slower choice, a
follow-up). The same forwarder tile, `mode.switch {mode: retro}`, bottom panel, HOME and origin handling as every other classic system: `retro.launch_argv` starts
`/opt/mupen64plus/mupen64plus` (window app id set to RetroArch's so one sway rule covers both), `runtime.py` watches and stops both processes
(`retroarch.also_processes`). Cartridge saves (eeprom, sram, flash, controller pak) go to the same `saves/retro/<game id>` folder; **not supported for N64:**
"Save on exit" states, screen Fit/Fill, integer scale, smoothing and the LCD shader (the console frontend has no pause or state hook; a state needs a small
frontend of our own, a follow-up), and RetroAchievements (RetroArch's client only). Input uses mupen64plus's own SDL auto-config: the pad mapping is unverified.

Licence notes for Kyle: RetroArch is GPL-3.0 and mgba is MPL-2.0, arqNES/Supafaust/PCSX/PPSSPP/Flycast/Yaba Sanshiro/Beetle PCE Fast are GPL-2.0-or-later
(so GPL-3.0 combinations are allowed); ClownMDEmu is AGPL-3.0-or-later (network-use clause: nothing here serves it over a network). Faster cores exist whose
licence is not GPL-compatible (Snes9x, Genesis Plus GX, PicoDrive: non-commercial): **not shipped.** Every core's source (and its submodules where it
has some) is in the release source bundle through `licences/source-pins.toml` (both under `retro-cores`).

## Build

`retroarch/build.sh [--jobs N] [--cores a,b] [--no-frontend]` cross-compiles for aarch64 in docker on an x86_64 host (no qemu): Debian trixie
toolchain plus arm64 libraries (`retroarch/Dockerfile`), sources fetched at the pinned commits (`retroarch/PIN`, `retroarch/cores/*.pin`, one file per core
with its commit and build line), ccache in the docker volume `eternalos-retroarch-ccache`, work tree under `/mnt/build/eternalos-retroarch` (or `$RA_WORK`).
It fails unless `file` reports ARM aarch64 for every binary. Output: `retroarch`, `cores/*.so`, `runtime-packages.txt` (the Debian packages the image must
carry; merged by `image/build-system.sh` when `RETROARCH_DIR` is set, which also stages `/opt/retroarch/{retroarch,cores,shaders}`). `build.sh --clean`
removes the work tree, the volume and the image. `mupen64plus/build.sh` builds the N64 emulator in the same image (`MUPEN64PLUS_DIR` for `image/build-system.sh`, installed in `/opt/mupen64plus/`); a libretro core's PSP assets (`retroarch/ppsspp-assets.txt`, the lock's list) land in `out/system/PPSSPP`, installed as `/opt/retroarch/system/PPSSPP` and linked into the run's system folder. RetroArch is built for Wayland + EGL/GLES only, with its menus, networking, updater and Qt off.
Pins are in `licences/source-pins.toml` and `licences/components.toml` (`retroarch`, `retro-cores`), so `tools/source-release.py` bundles them. The image also
needs `swaybg` (added to `image/packages.txt`) for the bottom panel.

## Arm64 VM checks, 2026-12-17

The VM used the 12-16 two-screen disk with the branch code, RetroArch and arm64 cores staged over `/opt` in a disposable snapshot.
Games went through the USB file service and games sync. Each launch used the installed forwarder's game ID and `mode.switch` request.
We compared top-screen frames, sent HOME (B) and checked that RetroArch exited and Azahar returned. These results cover the VM only.

| System | Core | VM result | Beta |
|---|---|---|---|
| Master System (`.sms`) | gearsystem | Counter advanced, HOME returned | Shipped |
| Game Gear (`.gg`) | gearsystem | Counter advanced, HOME returned | Shipped |
| SG-1000 (`.sg`) | gearsystem | Moving sprite and changing colours, HOME returned | Shipped |
| Game Boy Color (`.gbc`) | mgba | Counter advanced, HOME returned | Shipped, separate folder |
| Atari 2600 (`.a26`) | stella | Pipes cursor moved and placed a pipe, HOME returned | Shipped |
| Atari 7800 (`.a78`) | prosystem | Scrolling colour bars, HOME returned | Shipped |
| Atari Lynx | beetlelynx | Launch stopped at `bios_missing` | Hidden |
| Neo Geo Pocket | neopop | No verified monochrome homebrew | Hidden |
| Neo Geo Pocket Color (`.ngc`, `.ngpc`) | neopop | Stargunner entered play, HOME returned | Shipped |
| WonderSwan (`.ws`) | cygne | Counter stripes changed, HOME returned | Shipped |
| WonderSwan Color (`.wsc`) | cygne | WonderCell dealt cards and responded to input, HOME returned | Shipped |
| ColecoVision | gearcoleco | Launch stopped at `bios_missing` | Hidden |
| Pokémon mini (`.min`) | pokemini | Moving LCD ramp, HOME returned | Shipped |
| Intellivision | freeintv | Launch stopped at `bios_missing` | Hidden |
| MSX | bluemsx | Exited during launch without a working machine configuration | Hidden |
| Sega CD | clownmdemu | Exited at startup on the 240p suite ISO. A verbose retry hit a glibc allocation assertion | Hidden |
| 32X | — | No pinned core supports it | Skipped |

### Repeating the motion check

Use the author links and ROM SHA-256 values in [the test list](../tests/classic-cards.tsv). Cache the files outside the checkout.
For the lock's GPL test programs, take the indicated prebuilt or run the linked Python generator in its pinned checkout with the output path as its argument.
The original 7800 program shows a static blue screen. For the motion test replace eight bytes at file offset 153 with
`e8 86 24 86 20 4c 19 c0` (increment X, wait one scanline, write X to the background register, loop). The list hashes this animated version.
Use the USA ISO from the author's Sega CD 1.32 archive and the `.mx1` extension for the MSX cartridge. No BIOS or game belongs in the image.

On a disposable, configured VM with the cores installed, copy the visible systems' test files into `games/classic/` via Connect.
After sync, run `R=<VM socket directory> SHOTS=<private directory> python3 tests/classic-motion.py` (Pillow required).
Optional arguments select system IDs. The check verifies the installed tiles, hashes, core and game paths, compares frames before and after input,
and checks HOME. Inspect the screenshots for game content before enabling a system. A transition alone can change the pixels.

## Detection (`games/consoles.py`)

By extension first, then by header fields or a checksum, never by comparing logo bytes: iNES magic (NES); header checksum at 0x14D (GB, GBC) and
complement at 0xBD (GBA); the internal header score at 0x7FC0 / 0xFFC0 with an optional 512-byte copier header (SNES); "SEGA" at 0x100 (Genesis);
size a multiple of 8192 (+512) (PC Engine); the three N64 byte orders; the system id in the sector 0 or ISO9660 volume descriptor for Saturn,
Dreamcast, PlayStation and PSP discs; `.cue` and `.gdi` files pull their images and tracks into one game (`companions`). A file that does not pass is
not indexed. A `.zip` is read for the cartridge systems only. PSP `EBOOT.PBP` files are read by their header (`games/consoles.py` `_pbp`: the eight section offsets must ascend inside the file; a DATA.PSAR that is a `PSISOIMG`/`PSTITLEIMG` image is a PlayStation package and is not indexed). Not detected yet: CHD images. At most 256 KiB of a file is read, symlinks are
refused. The games index gets `system`, `needs_bios`; titles, ids and paths never reach a log.

Open item: the gamemeta library (the maintainers' private game-metadata repo) already has readers for system detection, cart titles, disc ids, grouping
(multi-disc, cue/bin) and PSP art. It is meant to replace these checks. Today's code is the self-contained
version and keeps working without it.

## BIOS

The names, sizes and digests are the maintainers' BIOS catalog (it lists **MD5**, not SHA-1, so
`consoles.BIOS` checks MD5). Files go in `system/bios/<console>/` on the card, the user's own, never in a repo, image, log or screenshot.

| Console | Folder | Files (any one / every one) | Needed? |
|---|---|---|---|
| PlayStation | `ps1` | any one of `scph5500.bin`, `scph5501.bin`, `scph5502.bin`, `scph1001.bin`, `scph7001.bin`, `scph101.bin` (512 KiB, MD5 as the catalog lists) | yes |
| Saturn | `saturn` | any one of `saturn_bios.bin`, `sega_101.bin`, `mpr-17933.bin` (512 KiB; Yaba Sanshiro refuses to load without one; no digest known, size only) | yes |
| Dreamcast | `dc` | `dc_boot.bin` (2 MiB), `dc_flash.bin` (128 KiB); size only | no: Flycast boots on its HLE BIOS and uses real dumps when present |
| GBA | `gba` | `gba_bios.bin` (16 KiB, MD5 `a860e8c0...`) | no: mGBA has a built-in BIOS |
| Atari 7800 | `a78` | `7800 BIOS (U).rom` (4 KiB, MD5) or `7800 BIOS (E).rom` (16 KiB) | optional |
| Pokémon mini | `pokemini` | `bios.min` (4 KiB) | optional |
| Atari Lynx | `lynx` | `lynxboot.img` (512 bytes, MD5) | hidden, required |
| ColecoVision | `coleco` | `colecovision.rom` (8 KiB, MD5) | hidden, required |
| Intellivision | `intv` | both `exec.bin` (8 KiB) and `grom.bin` (2 KiB) | hidden, required |
| MSX | `msx` | `MSX.rom` (32 KiB, starts with F3 C3) | hidden, optional with C-BIOS |
| PSP, N64, NES, SNES, GB/GBC, Genesis, PC Engine, Sega, Atari 2600, Neo Geo Pocket, WonderSwan | | none | no |

A game whose required BIOS is missing still gets its tile; starting it shows "This console needs its BIOS file. Add it with EternalOS Connect."
(`mode.switch` answers `bios_missing`; the forwarder shows the text). The hash is never logged. At launch `retro.stage_bios` symlinks the verified files
(optional ones too) into a per-run system folder, plus PPSSPP's `PPSSPP/` asset folder for PSP. Read-only status: sysbridge `classic.bios` (each console
that takes a file, with an `optional` flag; only a required one can be in `missing`), and the USB/Wi-Fi bridge verb `CLASSIC` (0x23,
`installer/PROTOCOL.md`, `docs/usb-bridge.md`) so Connect can ask for the files when the card holds such games.

## RetroAchievements and hardcore

RetroArch's own RetroAchievements client is used with the same sign-in the settings apps keep for melonDS (`docs/retroachievements.md`: `token.json`,
0600). At launch `retro.build_cfg` writes `cheevos_enable`, `cheevos_username` and `cheevos_token` only when the user is signed in and Achievements is on;
a password is never written; `retro.describe` redacts the token and user name. **No live call to RetroAchievements has been made or tested.**

The "Hardcore" row (`ra.classic.hardcore`, default off, on the same page as the other RA rows in every applet) maps to `cheevos_hardcore_mode_enable` (a separate
key from the DS/DSi `ra.hardcore`, which runs in the melonDS DS core: `retroachievements.md`) and turns `savestate_auto_load` off. In hardcore the overlay model (`sysbridge/overlay.py`,
`rows(schema, hardcore=True)`) shows these rows unavailable with "Off in hardcore": loading a saved state, cheats, rewind, slow motion and frame advance.
That list is taken from RetroArch's source (libretro/RetroArch at the pinned commit): state loading, rewind, slow motion (ratio below 1), frame advance and
seeking are refused by the core runtime in hardcore; applying a cheat drops hardcore for the session. Saving a state and fast forward at 1x or faster stay
allowed. RetroArch enforces hardcore itself; there is no RetroArch overlay frontend, the model only keeps our own rows honest.

## Art slot (for the scraper)

The art root is `<storage>/art/<game id>/icon.png` and `banner.png` (`/storage/eternalos/art`, a bridge root; rules in `games/art.py`, the `ART` verb and the write checks in `docs/usb-bridge.md`). Older-console tiles prefer it over our per-console art; any other game (DS, 3DS homebrew) uses it only when it has no icon of its own, so a game's own art always wins. Icon: a PNG up to 48x48 (the 24x24 small icon is made from it by box filtering); banner: a 256x128 PNG (accepted and validated,
**not yet written into the forwarder's banner**; the 3DS banner format needs its own encoder). PNGs may use any row filter (a browser's export decodes). Only regular files up to 1 MiB are read, and symlinks are refused. The index entry lists the filled slots (`art`), so an arrival is a change and the tile rebuilds. Embedded art (a PSP game's ICON0) would fill the same slot; that needs gamemeta.

## Beta status (RG DS, 2026-12-16)

One run per system on the RG DS (kernel 7.3.5, EternalOS image of 12-16, with this branch's `modes/` laid over it), launched through the sysbridge `mode.switch {mode: retro, game, origin: 3ds}` the forwarder sends, one free test game each (homebrew or public test ROMs from the lock's test data), about 30 s per title. Picture = a screenshot of the top screen (DSI-2). Pad = a press injected into the pad node RetroArch reads (SDL index 2), not a physical button.

| System | Core | Test game | Picture (top screen) | Pad | HOME back | Result |
|---|---|---|---|---|---|---|
| NES | arqNES | homebrew game | ok, 640x480 core-provided 4:3 | screen changes on Start/A | ok | **pass** |
| SNES | snes9x/bsnes | homebrew test | ok ("press start") | not confirmed (the screen did not change; may have resumed a saved state) | ok | **pass** (input to re-check) |
| Game Boy | mGBA | homebrew game | ok, 160x144 at 3x (480x432) | progressed past the title | ok | **pass** |
| Game Boy Color | mGBA | homebrew test | ok | screen changes | ok | **pass** |
| GBA | mGBA | audio test ROM | ok (text) | not exercised | ok | **pass** |
| Genesis | Genesis Plus GX | homebrew game | ok (menu) | not exercised | ok | **pass** |
| PC Engine | Beetle PCE | test ROM | ok (test pattern) | not exercised | ok | **pass** |
| PSP | PPSSPP | homebrew (as a `PSP GAME` ISO) | ok (animated) | not exercised | ok | **pass**; the bottom-screen text is clipped to "OME: BAC" (cosmetic, 3-letter console names) |
| N64 | mupen64plus (standalone) | public test ROM | **crash**: segfault right after the video plugin and the R4300 start (dynarec and cached interpreter) | none (no pad config for our pads either) | n/a | **fail, hidden in the beta** (below) |
| PlayStation | PCSX ReARMed | none | not run | | | **not run**: needs the user's BIOS; no free disc, the BIOS stays off the device |
| Saturn | Yabasanshiro | none | not run | | | **not run**: needs the user's BIOS; no free disc |
| Dreamcast | Flycast | free homebrew `.cdi` disc | **never reaches a first frame**: the switch waits ~145 s and falls back to 3DS HOME (RG DS, ft25, 2026-12-18) | n/a | n/a | **fail, hidden in the beta** (`consoles.HIDDEN`) |

Readings:

- **N64 is hidden in the beta** (`consoles.HIDDEN`, `consoles.SHOWN`): the system stays in the table, `modes.json`, the pins and the build, but `consoles.detect` never returns it, so a `.z64/.v64/.n64` file makes no index entry, no tile and no `classic.status` / `classic.bios` row. Why: mupen64plus' Rice video plugin is desktop OpenGL; the device's Mali stack is GLES only, the plugin picks llvmpipe and the process segfaults at the first frame. Back in when a GLES video plugin (or a libretro N64 core) runs. The retro app path was only ever checked up to the launch.
- **Why the top screenshot was black in the VM** (this was the open item below): not the compositor or the video driver. The VM's dummy Game Boy lacked the four logo bytes at 0x104 that mGBA's `GBIsROM` needs, so RetroArch said "Failed to load content", stayed up with its own dummy core, and `pgrep` still passed. `tests/guest/mkclassic.py` now writes them (a test pins it). Seen on the host (pinned RetroArch + mGBA under headless sway), and on the device, with the picture lit:

| Scale | Picture of the 160x144 game |
|---|---|
| Fit + Integer | 480x432 (3x), centred; black bars |
| Fit, Integer off | 533x480 (4:3-corrected height fit) |
| Fill (Integer off, what a Fill launch writes) | the whole 640x480 panel is covered |

  The config written for each was read back (`aspect_ratio_index` 22 for Fit, 24 for Fill; `video_scale_integer` true only for Fit + Integer).
- **The launch used to hold the Fold logo 21-37 s, and a game with a dark opening 60 s and then fell back to the 3DS.** The overlay waited for a lit strip on the top screen. RetroArch's window is mapped about 1 s after start, so a retro launch is now ready when sway has a window with RetroArch's app_id (`runtime.window_mapped`, `Overlay(windows=...)`); the first picture arrives about 6 s after the tap (logo 3.8-5.6 s). Tests: `modes/tests/test_transition.py` `WindowReady`.
- The device image was older than this branch (aspect 21/23, app_id `retroarch`, no N64 `standalone`): the run laid this branch's `modes/` and `modes.json` over `/opt` (volatile). A fresh image from this branch does not need it.
- **PSP**: an `.iso` with the `PSP GAME` system id, a `.cso` and a PSP `.pbp` are detected. A PlayStation `.pbp` (PSX package) is not indexed.
- **Saves**: auto save-state files were written on exit (`/storage/eternalos/states/retro/<game>`); an explicit in-game save and reload round trip was not run. Not tested with Hardcore or RetroAchievements.
- **Physical buttons** (A/B positions, shoulder buttons) were not pressed by hand; the mapping was driven through the pad node and the padmap.
- **Azahar crashed once after HOME** (a `unique_ptr` assertion, coredump kept by `corehook.sh`), and came back by itself; not from our code, not reproduced, still open.
- Speed beyond "the picture moves" is unmeasured (no frame counter); PSP and Flycast are the ones to watch.

## Unhide pass, 2026-12-17 (nothing unhidden)

The RG DS was unreachable all day (off the USB bus, no EternalOS image staged: the fulltest.12 release did not build), so no hidden system was
checked on the device and all stay hidden. Ready for the next device run, all project-owned or homebrew test files from the test-data lock:
Lynx `treejumper.lnx` and ColecoVision `ce-cv-test.col` (check: `bios_missing`, nothing starts), Intellivision `ce-intv-test.int` with the lock's
stand-in `ce-intv-exec.bin` / `ce-intv-grom.bin` (size-checked, so they pass `consoles.BIOS`; the only hidden system that can play without a user BIOS), PSP `.pbp`
homebrew from the cache. MSX needs blueMSX's `Machines/` and `Databases/` (C-BIOS) shipped in the image first; Sega CD and N64 crash in the core;
monochrome NGP has no verified test file.

## Limits and not done

- `tests/classic-vm.sh` (arm64 VM, HVF, llvmpipe) starts a generated dummy game per light core through its forwarder entry and checks HOME returns; with the fixture fix above it also measures the Fit / Fill / Integer picture. It was last run before the core swap; re-run it on the new cores when the Mac has the room (a 50 GB VM disk).
- The N64 app part of `tests/classic-vm.sh` is not run: N64 is hidden in the beta.
- `forwarder/source/main.c` (the BIOS message) was edited but the forwarder template was not rebuilt.
- The sleep-state protocol is not wired for RetroArch; "Save on exit" covers progress.
- PlayStation, Saturn and Dreamcast have not run a game on the device (no free disc, BIOS stays off the device).
