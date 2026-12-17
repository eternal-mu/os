# EternalOS

EternalOS is a free and open source operating system for dual-screen handhelds. It boots straight into the real DS menu, DSi Menu, 3DS HOME Menu or PSP menu, using your own console's system files. The PSP menu is optional.

Play your own DS, DSi and 3DS games with melonDS, TWiLight Menu++ and [Azahar](https://github.com/azahar-emu/azahar),
or play older console games, from the NES to the PSP, through RetroArch cores. Settings, sleep and resume, RetroAchievements,
bug reports and signed over-the-air updates are built in.

**Status: beta, first target the Anbernic RG DS** (RK3568, two screens). Other devices are not supported yet.

**EternalOS ships no Nintendo firmware, keys or games** and this repository contains none. You bring your own dumps from hardware you own. EternalOS is
not affiliated with or endorsed by Nintendo or any other console maker; console names are used only to say what a file is compatible with.

## Install

1. Open [EternalOS Connect](https://eternal.mu/os/) on a computer. Use a spare microSD card (16 GB or more) and a card reader. Writing the image erases the selected card.
2. Follow Connect to write the RG DS image to the card.
3. Right after the card is written, put your system files and games on the `ETERNALOS` drive of the card. Choose **Web install** and Connect copies them for you (Chrome or Edge), or choose **Manual** and copy them yourself with the card reader.
4. Put the card in the RG DS and start it. The first start takes longer while EternalOS makes the `ETERNALOS` drive as big as the card, then the console's own first-run starts. Connect can set the language and Wi-Fi while it writes the card, so EternalOS asks for neither. To go back to the stock system, power off and remove the card.

See [install](docs/user/install.md), the [FAQ](docs/user/faq.md), [known issues](docs/user/known-issues.md) and [recovery steps](docs/user/recovery.md).

## Build and develop

| What | Where |
|---|---|
| Release build of the card image and update pieces | `tools/rc-build.sh` (`docs/release-rgds.md`, `docs/ci.md`); CI is `ci/github/` |
| Bug-report endpoint (build config, not in the repo) | env `ETERNALOS_REPORT_URL`, `ETERNALOS_REPORT_ANON_KEY`, or `~/.config/eternalos-secrets/report.env`; `tools/gen-report-config.py` |
| System image, overlay, boot | `docs/image.md`, `docs/os-base.md`, `docs/rgds-card-boot.md` |
| Device notes (RG DS) | `docs/dev.md`, `devices/rgds.md` |
| Unit tests | `python3 -m unittest discover -s tests/unit` (or one module: `python3 -m unittest tests.unit.test_report`) |
| Check a repo before publishing it | `python3 tools/public-repo-check.py <repo>` |
| Feature docs | `docs/features.md`, `docs/games.md`, `docs/classic-consoles.md`, `docs/ota.md`, `docs/settings-app.md` |

## Licence

EternalOS's own code is **GPL-3.0-or-later**, copyright The EternalOS contributors; see [`LICENSE`](LICENSE). It is distributed together with other
people's software under their own licences.

- Every third-party component on the card, its version, licence, source and licence text: `licences/components.toml` and `licences/texts/`
  (the card carries the same list under `licences/`; the settings app shows it). How it is built: `docs/licences.md`.
- Main ones: Linux kernel (GPL-2.0-only), U-Boot (GPL-2.0+), Azahar (GPL-2.0+, with our patches), melonDS (GPL-3.0, with our patches),
  TWiLight Menu++ and nds-bootstrap (GPL-3.0), RetroArch (GPL-3.0) and its cores (GPL, MPL, AGPL per core), Qt 6 (LGPL-3.0/GPL-3.0), BusyBox
  (GPL-2.0), ewdb (Apache-2.0), rcheevos (MIT), Inter and Outfit fonts (OFL-1.1), Lucide icons (ISC/MIT), BlocksDS and libctru (zlib), and the
  Debian 13 userland (mixed, per package).
- Proprietary pieces redistributed unmodified under their own terms: Arm Mali userspace driver (libmali), Rockchip DDR blob, Realtek Wi-Fi and
  Bluetooth firmware.
- **Source for everything GPL we ship** (kernel, U-Boot, Azahar and melonDS with our patches, Debian sources, build scripts) is published with
  each release as the source bundle, built by `tools/source-release.py` (`docs/source-release.md`).
