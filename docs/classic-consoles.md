# Older consoles (classic games)

Optional, beta. Games for older consoles run in RetroArch cores on the RG DS's own aarch64 Linux. They show up as 3DS HOME tiles through the
forwarder system (`docs/forwarders.md`), so there is nothing to launch by hand. Code: `games/consoles.py` (the one table and the detection),
`modes/common/retro.py` (the config RetroArch is started with), `retroarch/` (the build), `tests/classic-vm.sh` (VM check, not run yet).

## What the user sees

1. Files go into the card's `games/` folder (Connect, a card reader or USB), in any sub-folder except the top-level `3ds`, `ds` and `dsi`.
2. On the next sync each game that is recognised gets its own tile inside one HOME folder per console (NES, SNES, Game Boy, GBA, Genesis,
   PC Engine, N64, PlayStation, PSP, Saturn, Dreamcast; Game Boy and Game Boy Color share one). The title comes from the file name (the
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

The cores are **our**: the same repos at the same pinned commits as our `pin-list.json` (the one source of truth), so what was
tested there is what runs here. `tools/sync-core-pins.py [--ce <pin-source checkout>] [--ref origin/epic/shell]` copies repo, commit and
licence into every pin file that carries `upstream=<id>` (`retroarch/cores/*.pin`, `mupen64plus/core.pin`) and records the lock entries it used and the CE
commit in `retroarch/upstream-lock.json`; `tools/sync-core-pins.py --check` and `tests/unit/test_core_pins.py` fail when a pin was edited by hand or drifted
from that record (and, with a CE checkout next to this one, when the record is not what the lock said at that commit). To bump a core: bump it in the list,
rerun the sync, rebuild, rerun `tests/classic-vm.sh`. Last sync: CE `a59be0af5a` (`origin/epic/shell`).

| System | Core (id) | Pinned commit | Licence (per our lock) | Delivered as |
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

No non-commercial or GPLv2-only licence anywhere (the sync tool refuses one). also lists Gearsystem (Master System, Game Gear, SG-1000), and it has
more cores for systems EternalOS does not index (Atari, Lynx, Neo Geo, ...): EternalOS has no table row, detection or icon for them yet, so they are not in the image.
The old light cores (FCEUmm, bsnes-mercury, Gambatte) are gone; mGBA plays Game Boy and Game Boy Color too, as in upstream. our `arq*` cores marked
`optIn` (arqSNES, arqGBA, ...) are spike cores, not its defaults, so they are not used here.
**Differences from our builds:** the libretro cores are built from the pinned commits with **none of our `cores/patches/*.patch`** (netplay and
rollback determinism, state-size and a few accuracy fixes such as clownmdemu's quick-timing and mGBA's block-transfer fix) and for plain Linux aarch64, not its
Android recipes; PPSSPP and Flycast are their upstream libretro targets, not our `kind: standalone` hosts. Adopting the accuracy patches is a follow-up.

**N64** is the stock Mupen64Plus run as its own app the way Azahar and melonDS run (`mupen64plus/`): our mupen64plus-core commit, plus the 2.6.0 release of
`mupen64plus-ui-console` (the command-line frontend), `-video-rice` (OpenGL ES), `-audio-sdl`, `-input-sdl` and `-rsp-hle` (`mupen64plus/*.pin`, no matching
entry: runs ParaLLEl-RDP and ParaLLEl-RSP through its own host glue, which is not carried over; rice is the less accurate and slower choice, a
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
removes the work tree, the volume and the image. `mupen64plus/build.sh` builds the N64 emulator in the same image (`MUPEN64PLUS_DIR` for `image/build-system.sh`, installed in `/opt/mupen64plus/`); a libretro core's PSP assets (`retroarch/ppsspp-assets.txt`, our list) land in `out/system/PPSSPP`, installed as `/opt/retroarch/system/PPSSPP` and linked into the run's system folder. RetroArch is built for Wayland + EGL/GLES only, with its menus, networking, updater and Qt off.
Pins are in `licences/source-pins.toml` and `licences/components.toml` (`retroarch`, `retro-cores`), so `tools/source-release.py` bundles them. The image also
needs `swaybg` (added to `image/packages.txt`) for the bottom panel.

## Detection (`games/consoles.py`)

By extension first, then by header fields or a checksum, never by comparing logo bytes: iNES magic (NES); header checksum at 0x14D (GB, GBC) and
complement at 0xBD (GBA); the internal header score at 0x7FC0 / 0xFFC0 with an optional 512-byte copier header (SNES); "SEGA" at 0x100 (Genesis);
size a multiple of 8192 (+512) (PC Engine); the three N64 byte orders; the system id in the sector 0 or ISO9660 volume descriptor for Saturn,
Dreamcast, PlayStation and PSP discs; `.cue` and `.gdi` files pull their images and tracks into one game (`companions`). A file that does not pass is
not indexed. A `.zip` is read for the cartridge systems only. Not detected yet: CHD and PBP images. At most 256 KiB of a file is read, symlinks are
refused. The games index gets `system`, `needs_bios`; titles, ids and paths never reach a log.

Open item: the gamemeta library (github private/game-metadata) already has readers for system detection, cart titles, disc ids, grouping
(multi-disc, cue/bin) and PSP art. Kyle asked to use it instead of these checks; see "Follow-ups" in the task report. Today's code is the self-contained
version and keeps working without it.

## BIOS

The names, sizes and digests are our BIOS catalog (`rust/upstream-bios/src/catalog.rs` in the pin-source repo; it lists **MD5**, not SHA-1, so
`consoles.BIOS` checks MD5). Files go in `system/bios/<console>/` on the card, the user's own, never in a repo, image, log or screenshot.

| Console | Folder | Files (any one / every one) | Needed? |
|---|---|---|---|
| PlayStation | `ps1` | any one of `scph5500.bin`, `scph5501.bin`, `scph5502.bin`, `scph1001.bin`, `scph7001.bin`, `scph101.bin` (512 KiB, MD5 as lists) | yes |
| Saturn | `saturn` | any one of `saturn_bios.bin`, `sega_101.bin`, `mpr-17933.bin` (512 KiB; Yaba Sanshiro refuses to load without one; no digest known, size only) | yes |
| Dreamcast | `dc` | `dc_boot.bin` (2 MiB), `dc_flash.bin` (128 KiB); size only | no: Flycast boots on its HLE BIOS and uses real dumps when present |
| GBA | `gba` | `gba_bios.bin` (16 KiB, MD5 `a860e8c0...`) | no: mGBA has a built-in BIOS |
| PSP, N64, NES, SNES, GB/GBC, Genesis, PC Engine | | none | no |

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

## Limits and not done

- Ran in the arm64 VM (with the cores as they were before the core swap: re-run `tests/classic-vm.sh` on the new cores) on the Mac (2026-12-16, `tests/classic-vm.sh`, HVF, llvmpipe): the six light cores (NES, SNES, GB, GBC, GBA, Mega Drive, PC Engine) start a generated dummy game through their forwarder entry (`mode.switch {mode: retro, game, origin: 3ds}`) and HOME returns to the 3DS home with RetroArch gone; the Classic page rows are accepted, read back and refused when wrong. Found and fixed there: RetroArch's Wayland app_id (`com.libretro.RetroArch`, not `retroarch`: the window was never moved to the upper panel), the aspect indexes (22/24, not 21/23), mGBA refusing a dummy ROM without the entry branch. **Not yet proven:** the Fit / Fill / Integer scale picture size (the top-panel screenshot of the running core is still black in the VM, cause not found; the config values are right), a device run, core speed.
- The N64 app part of `tests/classic-vm.sh` has not run in a VM. The cores are built for aarch64 and checked for the libretro entry points, nothing more.
- `forwarder/source/main.c` (the BIOS message) was edited but the forwarder template was not rebuilt.
- The sleep-state protocol is not wired for RetroArch; "Save on exit" covers progress.
- Core speed on the device is unmeasured.
- The aspect-ratio indexes are now checked against the pinned RetroArch enum (host test); what they do to the picture still needs a visible frame (see above).
