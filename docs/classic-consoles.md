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

| System | Core | Licence | In the first build |
|---|---|---|---|
| NES | FCEUmm | GPL-2.0 | yes |
| SNES | bsnes-mercury (performance) | GPL-3.0 | yes |
| Game Boy, Color | Gambatte | GPL-2.0 | yes |
| GBA | mGBA | MPL-2.0 (GPL-compatible) | yes |
| Genesis / Mega Drive | ClownMDEmu | AGPL-3.0 | yes |
| PC Engine | Beetle PCE Fast | GPL-2.0 | yes |
| N64 | Mupen64Plus-Next | GPL-3.0 | **not built yet** (pin file still to add) |
| PlayStation | PCSX ReARMed | GPL-2.0 | **not built yet** |
| PSP | PPSSPP | GPL-2.0+ | **not built yet** |
| Saturn | Beetle Saturn | GPL-2.0 | **not built yet** |
| Dreamcast | Flycast | GPL-2.0 | **not built yet** |

The heavy cores are in the tables (`modes.json`, `consoles.py`) and their candidate pins are noted in the task report, but their build recipes are not in
`retroarch/cores/` yet: a system whose core is not in the image has tiles that start nothing useful, so ship them before turning this on for users.
Faster cores exist whose licence is not GPL-compatible (Snes9x, Genesis Plus GX, PicoDrive: non-commercial): **not shipped; a licence decision for Kyle.**
Licence caveat for Kyle: FCEUmm, Gambatte and Beetle PCE Fast are GPL-2.0 (`-only` for the first two) and RetroArch is GPL-3.0; they are separate
files loaded at run time, the usual libretro arrangement, but "GPL-2.0-only plus GPL-3.0 in one process" is a question to settle.

## Build

`retroarch/build.sh [--jobs N] [--cores a,b] [--no-frontend]` cross-compiles for aarch64 in docker on an x86_64 host (no qemu): Debian trixie
toolchain plus arm64 libraries (`retroarch/Dockerfile`), sources fetched at the pinned commits (`retroarch/PIN`, `retroarch/cores/*.pin`, one file per core
with its commit and build line), ccache in the docker volume `eternalos-retroarch-ccache`, work tree under `/mnt/build/eternalos-retroarch` (or `$RA_WORK`).
It fails unless `file` reports ARM aarch64 for every binary. Output: `retroarch`, `cores/*.so`, `runtime-packages.txt` (the Debian packages the image must
carry; merged by `image/build-system.sh` when `RETROARCH_DIR` is set, which also stages `/opt/retroarch/{retroarch,cores,shaders}`). `build.sh --clean`
removes the work tree, the volume and the image. RetroArch is built for Wayland + EGL/GLES only, with its menus, networking, updater and Qt off.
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

PlayStation, Saturn and Dreamcast games need the user's own BIOS files, in `system/bios/<console>/` on the card (`ps1`, `saturn`, `dc`), never in a
repo, log or screenshot. A game whose BIOS is missing still gets its tile; starting it shows "This console needs its BIOS file. Add it with EternalOS
Connect." (`mode.switch` answers `bios_missing`; the forwarder shows the text). The check is size plus MD5 against `consoles.BIOS`
(**the MD5 values were written from memory of the libretro documentation and are not verified**), and the hash is never logged. At launch
`retro.stage_bios` symlinks the verified files into a per-run system folder. Read-only status: sysbridge `classic.bios`, and the USB/Wi-Fi bridge verb
`CLASSIC` (0x23, `installer/PROTOCOL.md`, `docs/usb-bridge.md`) so Connect can ask for the files when the card holds such games.

## RetroAchievements and hardcore

RetroArch's own RetroAchievements client is used with the same sign-in the settings apps keep for melonDS (`docs/retroachievements.md`: `token.json`,
0600). At launch `retro.build_cfg` writes `cheevos_enable`, `cheevos_username` and `cheevos_token` only when the user is signed in and Achievements is on;
a password is never written; `retro.describe` redacts the token and user name. **No live call to RetroAchievements has been made or tested.**

The "Hardcore" row (`ra.classic.hardcore`, default off, on the same page as the other RA rows in every applet) maps to `cheevos_hardcore_mode_enable` (a separate
key from the DS/DSi/3DS `ra.hardcore`, which another task owns) and turns `savestate_auto_load` off. In hardcore the overlay model (`sysbridge/overlay.py`,
`rows(schema, hardcore=True)`) shows these rows unavailable with "Off in hardcore": loading a saved state, cheats, rewind, slow motion and frame advance.
That list is taken from RetroArch's source (libretro/RetroArch at the pinned commit): state loading, rewind, slow motion (ratio below 1), frame advance and
seeking are refused by the core runtime in hardcore; applying a cheat drops hardcore for the session. Saving a state and fast forward at 1x or faster stay
allowed. RetroArch enforces hardcore itself; there is no RetroArch overlay frontend, the model only keeps our own rows honest.

## Art slot (for the scraper)

The forwarder build prefers `<storage>/art/<game id>/icon.png` and `banner.png` when they exist and are valid, else our per-console art. DS and 3DS games
keep their own embedded art. Icon: a PNG up to 48x48 (the 24x24 small icon is made from it by box filtering); banner: a 256x128 PNG (accepted and validated,
**not yet written into the forwarder's banner**; the 3DS banner format needs its own encoder). Only regular files up to 1 MiB are read, and symlinks are
refused. Embedded art (a PSP game's ICON0) would fill the same slot; that needs gamemeta.

## Limits and not done

- Ran in the arm64 VM on the Mac (2026-12-16, `tests/classic-vm.sh`, HVF, llvmpipe): the six light cores (NES, SNES, GB, GBC, GBA, Mega Drive, PC Engine) start a generated dummy game through their forwarder entry (`mode.switch {mode: retro, game, origin: 3ds}`) and HOME returns to the 3DS home with RetroArch gone; the Classic page rows are accepted, read back and refused when wrong. Found and fixed there: RetroArch's Wayland app_id (`com.libretro.RetroArch`, not `retroarch`: the window was never moved to the upper panel), the aspect indexes (22/24, not 21/23), mGBA refusing a dummy ROM without the entry branch. **Not yet proven:** the Fit / Fill / Integer scale picture size (the top-panel screenshot of the running core is still black in the VM, cause not found; the config values are right), a device run, core speed.
- `forwarder/source/main.c` (the BIOS message) was edited but the forwarder template was not rebuilt.
- The sleep-state protocol is not wired for RetroArch; "Save on exit" covers progress.
- Core speed on the device is unmeasured.
- The aspect-ratio indexes are now checked against the pinned RetroArch enum (host test); what they do to the picture still needs a visible frame (see above).
