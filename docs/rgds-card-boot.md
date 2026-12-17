# RG DS standalone card image: boot chain, licences, source release, build plan (2026-12-15)

Research and plan for rows 1 and 8 of `docs/release-rgds.md`. Nothing here ran on a device. Upstream facts were read from
GitHub on 2026-12-15 (ROCKNIX tag `20261202`, commit `1f458414f03e0ae6ce946c742f1580d1421c93b8`); "read" means the file, not a run.
Today's `devices/rgds/boot/build.sh` copies the U-Boot blob, kernel, modules, firmware and libmali out of a downloaded ROCKNIX
image. The launch image must instead build each piece from public source (or fetch a public redistributable blob by pinned
URL + sha256), and no ROCKNIX image is unpacked at build or run time.

## 1. Boot chain

### What the stock device does (from `devices/rgds.md` Q3, a dump of the eMMC U-Boot; untested with a real card)
- Stock: Rockchip U-Boot 2017.09 in eMMC, `bootcmd=boot_android ...;boot_fit;bootrkp;run distro_bootcmd`, `boot_targets=mmc1 mmc0 ...`
  (mmc1 = the microSD slot, `&sdmmc0`).
- `rkimg_bootdev` picks the SD only if `rkimgtest` finds the **Rockchip idblock magic `0xfcdc8c3b` at SD LBA 64** (and a zero word
  at byte 0x268). So a card must carry an idbloader at LBA 64 even if the stock U-Boot is the one that ends up running. No such
  card -> eMMC Android, so pulling the card always returns the stock system and nothing internal is written.
- Then `distro_bootcmd` scans partitions for `boot.scr` / `extlinux/extlinux.conf`.
- **Open (first device try answers it):** which U-Boot runs from a card, the stock 2017.09 from eMMC or the one on the card. The
  RK3568 boot ROM tries SPI NOR, then eMMC, then SD, so with a valid idblock in eMMC the stock SPL probably runs and our idbloader
  at LBA 64 is only the marker. ROCKNIX works on this device, so one of the two paths works. Design for both: `boot.scr` must only
  use commands that exist in 2017.09 (`load`, `env import -t`, `fatwrite`, `sysboot`, `setexpr` all do) and the card carries a
  complete 2026.01 loader anyway, so a bootrom-first or SD-first device behaves the same. Preflight cannot tell; step 1 of the
  device try reads the U-Boot banner on the serial console (`ttyS2`, 1500000 baud): 2017.09 is stock, 2026.01 is ours.

### Card layout (per `docs/image.md`, extended for the loader)
| LBA | What |
|---|---|
| 0 | GPT (protective MBR + header) |
| 64 | `idbloader.img` (Rockchip TPL DDR init + U-Boot SPL) |
| 16384 | `u-boot.itb` (FIT: U-Boot proper + TF-A `bl31.elf`) |
| 32768 (16 MiB) | partition 1 `esp` (FAT, `boot.scr`, `eternalos/env.txt`) then `boot_a`, `boot_b`, `system_a`, `system_b`, `data` |

ROCKNIX's own `rkhelper` writes `idbloader.img` at LBA 0 of `uboot.bin` (= SD LBA 64 after `dd seek=64`), `u-boot.itb` at +16320
(= LBA 16384) and `trust.img` at +24512 only on old SoCs (RK3326/RK3399); on RK3568 the FIT carries BL31 (`BL31=` env at make time).
The GPT first usable LBA is 34, so LBA 64..32767 sits inside the unpartitioned gap the table already leaves if `esp` starts at
LBA 32768; sfdisk `first-lba: 34` and an explicit `start=32768` for `esp` keeps the loader safe. Never `sgdisk -Z` after writing the loader.

### U-Boot (what ROCKNIX uses for the RG DS)
- ROCKNIX RK3566 builds **two** loaders: `u-boot-Generic` and `u-boot-Specific`. The RG DS image is the **Specific** one (`FDT` line
  in `extlinux.conf`; `bootloader/update.sh` picks Specific when the file has an `FDT` line). Our `build.sh` already takes the
  Specific image.
- Recipe, read from `projects/ROCKNIX/devices/RK3566/packages/u-boot-Specific/package.mk`:
  - Source: `https://github.com/u-boot/u-boot/archive/v2026.01.tar.gz`, sha256 `03bb43c58d2343ee48dd191e0f181f0108425b179d84519add3a977071c3f654` (mainline, GPL-2.0+).
  - Config: **`quartz64-a-rk3566_defconfig`** (no RG DS board: the loader only has to find an SD and run extlinux; the DTB comes from the card).
  - Two patches: `001-fix-defconfig.patch` (`CONFIG_ROCKCHIP_RK8XX_DISABLE_BOOT_ON_POWERON=y`) and `002-boot-order.patch`
    (`u-boot,spl-boot-order = &sdmmc0, &sdhci` in `rk3566-quartz64-a-u-boot.dtsi`: SD before eMMC). Copy both from
    `https://github.com/ROCKNIX/distribution/tree/20261202/projects/ROCKNIX/devices/RK3566/packages/u-boot-Specific/patches`
    into our tree (two tiny GPL-2.0 diffs; copying them is fine, they are not binaries and not Nintendo).
  - Make: `make quartz64-a-rk3566_defconfig u-boot.dtb u-boot.img tools`, then `make BL31=<bl31.elf> ROCKCHIP_TPL=<rk3568_ddr_1560MHz_v1.26.bin>`.
  - TF-A: `https://github.com/TrustedFirmware-A/trusted-firmware-a/archive/v2.15.0.tar.gz`, sha256 `67b772aa...f821a10`
    (BSD-3-Clause), `PLAT=rk3568`, `bl31.elf` from `build/rk3568/release/bl31/`.
  - DDR init blob (**proprietary**): `rkbin` commit `74213af1e952c4683d2e35952507133b61394862` (`https://github.com/rockchip-linux/rkbin`,
    branch tag "linux-6.1-stan-rkr6"), file `bin/rk35/rk3568_ddr_1560MHz_v1.26.bin`. ROCKNIX marks it `LicenseRef-nonfree`.
  - idbloader: `tools/mkimage -n rk3568 -T rksd -d <ddr.bin>:spl/u-boot-spl.bin -C bzip2 idbloader.img`.
- The older stock-style options (U-Boot with SPL needing no rkbin blob) do not exist for RK3568: the DRAM training blob is required
  by mainline U-Boot too (`ROCKCHIP_TPL`). No public-source-only path.

### Kernel, DTB, config
- ROCKNIX does not use a vendor tree for RK3566: it uses **kernel.org tarballs plus its patch set**. Version pin in `packages/linux/package.mk`
  at tag `20261202`: `7.1.2` (`https://www.kernel.org/pub/linux/kernel/v7.x/linux-7.1.2.tar.xz`, sha256 `37198c93...5883f`), but the
  image we run reports `7.3.5` (`Linux/arm64 7.3.5` in `devices/RK3566/linux/linux.aarch64.conf`; `docs/gpu.md` section 6). The
  tag's package file and its own config disagree: **the builder must pin the version from the image it replaces** (`unsquashfs`
  of `SYSTEM` -> `usr/lib/kernel-overlays/base/lib/modules/<ver>`), then use the same kernel.org tarball version, and check
  that the 33 RK3566 patches apply (they are numbered against one kernel and may not apply to the other; this is the first thing the builder tries).
- Patch set: `projects/ROCKNIX/devices/RK3566/patches/linux/*.patch` (about 35 files: CPU OPPs, rk817 power supply, panel timings, wifi SDIO
  fixes, aw88166 amp, goodix touch usability, `1012-pmdomain-rockchip-let-mali_kbase-own-the-rk3568-GPU-clocks.patch`, the mali-bifrost DT
  node `0008-...-add-support-for-mali-bifrost-driv...`) and the project-level `projects/ROCKNIX/patches/linux` if present. Plus the
  device trees `devices/RK3566/linux/dts/rockchip/rk3568-anbernic-rg-ds.dts` and `.dtsi` (overlay files copied into
  `arch/arm64/boot/dts/rockchip/`). Config: `devices/RK3566/linux/linux.aarch64.conf` (copy verbatim, it is the kernel config that
  is part of the GPL corresponding source).
- **Both screens:** ROCKNIX's RG DS DTS describes the two DSI panels as `compatible = "rocknix,generic-dsi"` with a `panel_description`
  property: this is an **out-of-tree driver** (`projects/ROCKNIX/packages/linux-drivers/generic-dsi`, from
  `https://github.com/stolen/overlay_server`, commit `04e5e55b82d30c5c03d060f44cb6d7cd8840f531`, GPL, built as a module) that reads
  the panel init sequence from the DT. The mainline DT (`rk3568-anbernic-rg-ds.dts` in Linux master, compatible `anbernic,rg-ds`,
  `jadard jd9365da-h3` panel driver, `devices/rgds.md` Q2) is an alternative that needs no out-of-tree panel driver, but it has
  not been run on this unit, and it does not give us `mali_kbase` OPP/clock handling. Decision for the first card: **use ROCKNIX's DTS and
  patch set** (known to bring up both panels on this exact device, `devices/rgds.md` "Screens and touch"); the mainline DTS is a later step.
  DRM names: DSI-1 = bottom (`dsi0`, DT `panel0`), DSI-2 = top (`dsi1`, DT `panel1`).
- **Touch:** two `goodix,gt911` on i2c5 (`fe5e0000`, bottom) and i2c3 (`fe5c0000`, top, DT-inverted). Driver `goodix_ts` is in the kernel
  config; ROCKNIX patch `1011-input-touchscreen-goodix-usability-fixes`. The screens map in `devices/rgds.screens.toml` matches by I2C path already.
- **GPU:** Mali-G52 via out-of-tree `mali_kbase` (`https://github.com/ROCKNIX/mali_kbase`, commit `39da994bb6fc8819e5e8c1873907dd21d17e53c1`,
  sha256 `f947b99a...fa66`, GPL-2.0, built against the same kernel as an external module) plus libmali userspace (section 2). Panfrost
  is unusable for Azahar (Vulkan 1.0 only, `docs/gpu.md`). `PKG_IS_KERNEL_PKG` means it must be built with the exact kernel tree/config used for the image.
- **Wi-Fi:** SDIO, **Realtek RTL8821CS** (`realtek,rtl8821cs-bt` node in the DTS; `rtw88` in mainline has `rtw88_8821cs`; ROCKNIX also builds
  `lwfinger/rtw88` commit `74e7d03cec5b278a0475b30e80cb8af204ba2c2b` as an out-of-tree option and ships a `modprobe.d/rtw88.conf`: read that
  file to see which one they load before choosing). Firmware: `rtw88/rtw8821c_fw.bin` and Bluetooth `rtl_bt/rtl8821cs_fw.bin`/`_config.bin` from
  `https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git` (Realtek's licence file `LICENCE.rtlwifi_firmware.txt`: redistribution
  allowed unmodified, with the licence). `BT`: UART with `rtl8723bs-bt` hci_uart driver.
- **Audio:** the RG DS uses the **rk817 codec** (`rockchip,rk817`, `simple-audio-card` name `rk817_ext`): no firmware blob. (The aw88166
  amp is the *RG DS Plus* only; the UCM files in ROCKNIX's tree under `RG-DS-Plus/` are not ours.) ALSA UCM from
  `devices/RK3566/filesystem/usr/share/alsa/ucm2/conf.d/simple-card/rk817_hp.conf` (GPL-2.0, ours to copy; check the RG DS has its own file, only DS-Plus is listed).
- **Kernel command line** (read from `extlinux.conf` upstream and ours): `console=ttyS2,1500000 console=tty0 quiet`, our `eternalos.slot=` added by `boot.scr`. The shipped card's own line (`boot.cmd`, `extlinux.conf`) also has `eternalos.wdt=1 watchdog.handle_boot_enabled=0 panic=5`: a hang or panic resets the card (devices/rgds.md, docs/ota.md).
- Firmware that mali needs: `arm/mali/*` (`mali_csffw.bin`, Valhall only; Bifrost G52 needs none: check the `firmware` dir in `devpack`; the
  existing devpack copies `arm/mali/*`, which is fine to omit if the dir is empty).

### Boot flow we ship
1. BootROM -> idbloader (TPL DDR init, SPL) -> `u-boot.itb` (BL31 + U-Boot 2026.01), or the stock path above.
2. U-Boot `distro_bootcmd` finds `boot.scr` on partition 1 (`esp`, `bootable`), runs our slot script (`devices/rgds/boot/boot.cmd`, A/B per `docs/ota.md` "UBootEnv").
3. The script loads `Image`, `initrd.img`, `dtb/rk3568-anbernic-rg-ds.dtb` from `boot_a` or `boot_b` itself and `booti`s them with `eternalos.slot=<slot>` (no `sysboot`: `${boot_slot}` in an extlinux APPEND is unproven). `extlinux/extlinux.conf` stays in the piece, kept equal to the script's arguments by a test.
4. Initramfs (`image/initramfs/init`) mounts `system_<slot>` squashfs, `data`, overlays the devpack, `switch_root`.

## 2. Licences and redistribution

Rule from Kyle (repo) and the spec: nothing Nintendo. Everything below is a *system* component, not a Nintendo one.
"Ship with notice" = ship, and put the licence text and copyright notices where the user can read them (Settings > About > Licences) plus in the source release (section 3).

| Piece | Licence | Verdict | Licence text |
|---|---|---|---|
| U-Boot 2026.01 | GPL-2.0-or-later | OK to ship; **source release required** | `Licenses/gpl-2.0.txt` in the U-Boot tarball |
| TF-A (`bl31.elf`) v2.15.0 | BSD-3-Clause | OK to ship, with notice | `docs/license.rst` in the tarball |
| Rockchip DDR init blob `rk3568_ddr_1560MHz_v1.26.bin` (inside `idbloader.img`) | Rockchip, no licence file in rkbin (ROCKNIX tags it `LicenseRef-nonfree`) | **Open, probably tolerated, not confirmed.** Every RK3568 distro that ships a bootable image (Armbian, Debian rockchip, ROCKNIX, Radxa) redistributes it; Rockchip's `rkbin` repo is public and its README has no restriction. No written grant. Risk: low, but it is not "OK" until Rockchip says so. Mitigation: the user's own device already has the same blob in eMMC; if the stock loader is the one that runs (section 1 open item), a **minimal idblock marker** is enough and we could ship no Rockchip blob at all (verify on the device first). | none to copy |
| Linux kernel 7.x + ROCKNIX patches + `mali_kbase` + `generic-dsi` + `rtw88` | GPL-2.0 (`mali_kbase` GPL-2.0 with Arm's dual-licence header; `generic-dsi` GPL) | OK to ship; **source release required** (kernel tarball, our patch set, `.config`, the external modules' source) | `COPYING` in the kernel tarball |
| **libmali** `g29p1` (Mali userspace: `libmali.so.1`, `libMaliVulkan.so.1`), from `https://github.com/JeffyCN/mirrors` commit `4233031d818e97a19e8a9cdbbd5c15795ededd93` (ROCKNIX also carries `ROCKNIX/libmali` at `0fe30426...`, used for other SoCs) | Arm **LES-PRE-20769** "End User Licence Agreement for the Mali userspace driver", file `END_USER_LICENCE_AGREEMENT.txt` at the root of that commit (read in full: clauses 1.1, 1.2) | **Ship with notice.** Clause 1.1(ii) grants a non-exclusive, non-transferable, **revocable**, worldwide right to "distribute the whole of the Software, and/or the whole or any part of the Software together with, or as incorporated into, Applications", where **"Applications" means applications for use solely in conjunction with Mali-based products manufactured under licence from Arm**. Our image runs only on the RG DS's Mali-G52, so it qualifies. Clause 1.2: keep all copyright notices, **include a copy of the Licence with the redistribution**, do not use Arm's names/logos to market. Clause 2: no reverse engineering, no benchmarking that disparages Arm. Caveats: (a) the licence is "revocable" and "non-transferable"; (b) the blob is Rockchip's repackaging (JeffyCN mirror) of Arm's driver, we rely on the licence text shipped with it and not on a direct agreement with Arm; (c) it must stay one image for Mali devices only, never installed on an x86/Adreno image. **Correction for `devices/rgds/boot/build.sh` and `devices/rgds.md`:** both say "never put it in a public download / fetch it at install time". The licence text says otherwise for this use. ROCKNIX does redistribute it. Recommend: ship it in the `boot_*` devpack with the full EULA text next to it (`/usr/share/licenses/libmali/LES-PRE-20769.txt`) and in Licences. Build variant: the card needs the **Wayland/GBM** Vulkan WSI (the current image uses libmali with `VK_KHR_wayland_surface` and `PLATFORM=""` + `vulkan-wsi-layer`, per ROCKNIX's `libmali/package.mk` for RK3566; `PKG_PATCH_DIRS += next` carries two patches, `001-map-loader-gap-at-runtime.patch` and `next.patch`). The builder must reproduce that package build (meson, `-Dwrappers=true`, `DRIVER_VERSION=g29p1`) from the pinned mirror and diff the resulting `libmali.so.1` against the one in the ROCKNIX image before first use. |
| `extra-firmware` RK3566 dir (`https://github.com/ROCKNIX/extra-firmware` commit `8834a0c80f5b24fee5ed9e18c1560dc48a6f1bd9`) | `proprietary` (ROCKNIX's own label; per-file origins unknown) | **Not OK until each file is traced.** For the RG DS (rk817 audio, no aw88166, RTL8821CS) the only blobs needed should be Realtek Wi-Fi/BT, which come straight from `linux-firmware.git` below. Do not copy this repo wholesale. | per file |
| Realtek `rtw8821c_fw.bin`, `rtl8821cs_fw.bin`/`_config.bin` from `linux-firmware.git` | Realtek redistribution licence (`LICENCE.rtlwifi_firmware.txt`, `LICENCE.rtlbt`) | OK to ship, with notice, **unmodified**, licence text next to the files | in `linux-firmware.git` |
| Azahar (our build + patches) | GPL-2.0-or-later | OK to ship; **source release required**, including our patches | `LICENSE.txt` in the source |
| melonDS (our build + patches) | GPL-3.0 | OK to ship; **source release required**, including patches. GPL-2.0-or-later (Azahar) and GPL-3.0 (melonDS) are separate programs in one image, no linking, fine. | `LICENSE` in the source |
| **ewdb** (`ewdbd`) | **Apache-2.0** (not GPL: the spec and checklist row 8 list it with GPL items) | OK to ship with `LICENSE` + `NOTICE`; publishing its source is not required, but our patch `0001-ffs-ms-os-winusb.patch` should go in the source bundle anyway (cheap, keeps one rule) | `third_party/ewdb/LICENSE`, `NOTICE` |
| Debian userland in `system_*` (bash, coreutils, systemd, glibc, util-linux, Qt, Mesa, ...) | mixed: GPL-2.0/3.0, LGPL, MIT, others | OK; **GPL packages also need corresponding source** (section 3). LGPL (Qt, glibc): link dynamically (already the case), keep the licence text. | `/usr/share/doc/<pkg>/copyright` (already in the image if not stripped: check `image/build-system.sh`) |
| Our own code (sysbridge, settings-app, overlay) | ours | Not required to publish; but anything GPL-derived stays GPL | |
| Kyle's system files / games / BIOS / firmware of any Nintendo console | Nintendo | **Never in the image or repo** (unchanged) | |

Ordering of risk for launch: libmali (ship with notice, text read, revocable) < Rockchip DDR blob (no written grant, widely redistributed) < `extra-firmware` (do not use).

## 3. GPL source release

### What a release must publish (per version, per binary image)
For every GPL/LGPL binary in the `.img.xz` and the OTA payload (boot piece + system image + loader):
1. **U-Boot:** `u-boot-2026.01.tar.bz2` (or our `git` pin), our two patches, the exact `.config`, build commands, and the TF-A source (BSD, not required but include the pin). The rkbin blob is binary only; record its pin.
2. **Kernel:** `linux-<ver>.tar.xz` upstream tarball, the whole ROCKNIX RK3566 patch set we applied, the DTS/DTSI files, the final `.config`, the `mali_kbase`, `generic-dsi`, `rtw88` sources at their pinned commits, build script.
3. **Azahar** and **melonDS:** upstream source at the pinned commit + our patches (`azahar/`, `melonds/` patch dirs) + the build flags.
4. **Debian packages** in the system image that are GPL/LGPL: the `.dsc` + source tarballs for every package in `packages.txt` plus dependencies (`apt-get source` against the pinned snapshot, or `dpkg-query` list + `snapshot.debian.org` URLs).
5. **Licence notice file** for everything (GPL requires the text of the licence with the binary).
6. Build scripts (`image/`, `devices/rgds/card/`) needed to reproduce the images ("scripts used to control compilation and installation").

### Recommendation: a source tarball set next to each release on R2, not a public mirror repo
- Publish `<channel>/<version>/source/` next to the image on the same R2 bucket and custom domain (the OTA layout in `docs/release.md`): `eternalos-<ver>-source.tar.zst` (our patches, build scripts, configs, pins: small, 5-50 MB), `third-party-sources.tar` (upstream tarballs we built from: kernel ~150 MB, U-Boot ~20 MB, Azahar ~200 MB with submodules, melonDS ~10 MB, Debian sources ~1-2 GB), and `SOURCES.txt` (name, version, licence, URL, sha256 of every GPL component). Sign `SOURCES.txt` with the release key and list its sha256 in the manifest. Cost is storage only (R2 has no egress fee).
- Why not a public mirror repo: the repo is private and stays private; a public repo would mean publishing a second tree, pushing on every release, and keeping it in sync, and a mirror of just patches does not satisfy GPL by itself if the upstream tarball later vanishes. Tarballs next to the binary satisfy GPLv2 section 3(a) ("accompany it") and GPLv3 section 6 ("a physical product ... accompanied by"): the source is available from the same place as the binary for as long as the binary is. They also work for OTA: a device that updates fetches only the binary; users find source from the release page and Settings > About > Licences (link only, no download from the device).
- Fallback if size/retention becomes a problem: GPL's written-offer route (3(b)): keep the upstream tarballs for at least three years and put the offer text in Licences, but hosting alongside the release is simpler and safer; do that first.
- Do **not** create any public repo (Kyle decides). If Kyle wants one later, it can be a read-only mirror made from the same source tarball; nothing in this plan blocks it.
- Retention: keep the source set for every version ever published (same bucket, never deleted when an image is pruned).
- Process fit: add a `tools/release-sources` step to `docs/release.md` that builds the three files and fails if any binary in the image lacks an entry (checklist row 8).

## 4. Build plan: `devices/rgds/card/`

Hand-off to a teammate (below). The architecture is chosen to run on the Linux build host with no root on the host:
a pinned **Debian 13 container** (`devices/rgds/card/Dockerfile`, `podman` or `docker`) that has `gcc-aarch64-linux-gnu`, `bison`, `flex`,
`swig`, `python3-pyelftools`, `libgnutls28-dev`, `device-tree-compiler`, `squashfs-tools`, `dosfstools`, `mtools`, `e2fsprogs`, `fdisk`/`sfdisk`, `xz-utils`, `u-boot-tools`,
`meson`/`ninja` (for libmali), `kmod`. Outputs into `out/rgds-card/`.

### Sizes (card image, from `docs/image.md` numbers)
| Region | Size |
|---|---|
| gap + loader (LBA 0..32767) | 16 MiB |
| `esp` | 64 MiB |
| `boot_a`, `boot_b` | 256 MiB each (piece 78 MB) = 512 MiB |
| `system_a`, `system_b` | 320 MiB each (system 244 MB + slack, rounded to 16 MiB) = 640 MiB; add about 120 MiB per slot for melonDS and its settings applet. **Check the real size at build time**, formula image + 512 MiB rounded to 16 MiB. |
| `data` | image ships 512 MiB ext4 `eternalos-data`; first boot grows it to the card (needs `growpart`/`resize2fs` in the initramfs or a first-boot unit: not in `image/` today) |
| total image | about 1.9 GiB raw; `.img.xz` about 350-400 MB (squashfs and the firmware are already compressed; the empty data compresses to nothing) |

### Steps (each step has a check; stop at the first failure)
1. `docker build`/`podman build` of the builder image; record the digest. No network after this except the pinned fetches in step 2.
2. `fetch.sh`: download each pin to `cache/` and verify the sha256 written in `pins.txt` (U-Boot, TF-A, rkbin, kernel, ROCKNIX patch + DTS files via `git archive` of `ROCKNIX/distribution` at a pinned commit (not its release image), `mali_kbase`, `generic-dsi`, `rtw88` if used, libmali mirror, linux-firmware rtl files). Fail on a mismatch; never fetch `ROCKNIX-*.img.gz`.
3. `uboot.sh`: apply the two patches, `quartz64-a-rk3566_defconfig`, build TF-A (`PLAT=rk3568`), build U-Boot with `BL31` and `ROCKCHIP_TPL`, produce `idbloader.img` and `u-boot.itb`. Output `uboot-rgds.bin` laid out for `dd seek=64` (idbloader at +0, `u-boot.itb` at +16320 sectors).
4. `kernel.sh`: unpack the pinned kernel, apply the patch set in order (`patch -p1 --dry-run` first), copy the DTS/DTSI, use the pinned `.config`, `make olddefconfig` (must produce no diff against the pinned config: fail otherwise), `make Image dtbs modules`, build `mali_kbase`, `generic-dsi` against it, `modules_install` into a staging dir. Outputs `Image`, `rk3568-anbernic-rg-ds.dtb`, modules. Record `KVER`.
5. `gpu.sh`: build libmali `g29p1` (Wayland variant) from the pinned mirror, matching ROCKNIX's meson options, `-Dwrappers=true`; package `libmali.so.1`, `libMaliVulkan.so.1`, the ICD json and `END_USER_LICENCE_AGREEMENT.txt` into `devpack`. Check: `readelf -d` shows `libwayland-client` needed; `nm -D` has `vkCreateWaylandSurfaceKHR`.
6. `firmware.sh`: copy the Realtek firmware files from the pinned `linux-firmware` with their licence files; list the files in `devpack/firmware.lst`.
7. Reuse `devices/rgds/boot/build.sh`'s steps 4 and 5 unchanged (`screens_conf.py`, `make_devpack`, `mkinitramfs.sh`, `boot-lib.sh`'s `make_fat`) but feed them from steps 3-6 instead of a ROCKNIX image. **Do not edit `devices/rgds/` while 48dc owns it**: put the card variant in `devices/rgds/card/` and call into the shared `image/` helpers; merge the two recipes only after that agent lands.
8. `assemble.sh`: `sfdisk` GPT with `first-lba:34`, `esp` at LBA 32768, then the six partitions per `docs/image.md` with GPT names `esp boot_a boot_b system_a system_b data`; `dd` the loader at 64; fill `esp` (`boot.scr`, `eternalos/env.txt` with `boot_slot=a boot_try=3 boot_ok=1`), `boot_a` (and `boot_b` empty, never copy: the OTA copies it), `system_a` (the shared squashfs from `image/build-system.sh`), `data` (`mkfs.ext4 -L eternalos-data`), no Nintendo files anywhere. `xz -T0 -9` into `rgds-card-<version>.img.xz` plus `.sha256`.
9. `sources.sh`: write the source set of section 3 (`SOURCES.txt` with sha256 per pin) for the same version. Fail the build if a pin used in steps 3-6 is not listed.
10. `preflight.sh` (see below) runs on the unpacked image before anything touches a device.

### `preflight.sh` (does not exist yet; write it with the build)
Pure host checks on the `.img` (loop device or `mtools`/`debugfs` with offsets, no root):
- GPT: names exactly `esp boot_a boot_b system_a system_b data`, `esp` start LBA >= 32768 and nothing overlaps LBA 64..32767; no partition runs past the image.
- Loader: LBA 64 starts with the idblock magic `0xfcdc8c3b` (`rkimgtest` requirement) and the word at byte 0x268 of that sector is zero; `u-boot.itb` at LBA 16384 starts with the FIT magic `d00dfeed`.
- `esp`: FAT, contains `boot.scr` (`mkimage -l` says script, name `eternalos-boot`) and `eternalos/env.txt` with `boot_slot=a`, `boot_try`, `boot_ok`.
- `boot_a`: FAT, `Image` is an ARM64 image (`file`, magic `ARMd` at offset 0x38), `dtb/rk3568-anbernic-rg-ds.dtb` has `compatible` `anbernic,rg-ds` and a node for both DSI panels (`dtc -I dtb`), `initrd.img` lists `loop squashfs ext4 overlay vfat` or the kernel config has them built in, `extlinux/extlinux.conf` points at files that exist and names `eternalos.slot`.
- Kernel config (embedded `IKCONFIG` or the kept `.config`): `CONFIG_SQUASHFS`, `EXT4_FS`, `OVERLAY_FS`, `VFAT_FS`, `DRM_ROCKCHIP`, `ROCKCHIP_VOP2`, DSI, `TOUCHSCREEN_GOODIX`, `RTW88_8821CS` (or the out-of-tree module present in the devpack), `mali_kbase.ko` whose `vermagic` equals `KVER` (a module for another kernel is the failure mode this catches: `modinfo`).
- `system_a`: squashfs magic `hsqs`, `unsquashfs -ll` finds `/usr/lib/eternalos-gpu/libMaliVulkan.so.1` (in the devpack in `boot_a`, check there), the EULA text, `/etc/eternalos/device` = `rgds`, and **no forbidden file** (reuse the forbidden-files check in `image/build-system.sh`; list: any Nintendo firmware/key/title file name patterns already defined there). `data`: ext4 label `eternalos-data`.
- Licences: `devpack` has `LES-PRE-20769.txt`, the Realtek licence files, and `SOURCES.txt` has an entry for every component (cross-check with step 9).
- Prints one line per check and exits non-zero on the first failure. A failing preflight means no card is made.

### Ready-to-dispatch spec (copy as a new spec file;  high)

```
# eternalos-rgds-card-build: build the standalone RG DS card image (checklist row 1)

Repo eternal-mu/os, base origin/main (or newer, after the eternalos-rgds-card-boot branch lands). Read docs/rgds-card-boot.md
(sections 1, 2 and 4 are your spec) and docs/image.md. Rules as in docs/release-rgds.md: no Nintendo code/assets/file names,
never name a game; Kyle's own system files only from /mnt/build/eternalos/private/ and never in the image. No RG DS device runs: host only.
Push your branch; no landing.

Do (tests first for scripts that decide things: preflight.sh and the pin check):
1. devices/rgds/card/: Dockerfile, pins.txt (every URL + sha256 from the doc), fetch.sh, uboot.sh, kernel.sh, gpu.sh, firmware.sh,
   assemble.sh, sources.sh, preflight.sh, README.md. Run steps through `the build wrapper`. Never download a ROCKNIX release image.
2. Reconcile the kernel pin first (doc section 1): take the version from the ROCKNIX 20261201 image's modules dir, fetch the same
   kernel.org tarball, and check the RK3566 patches apply with --dry-run. If they do not, stop and report which patch fails.
3. Make preflight.sh pass on the produced .img (it is the spec in the doc), and write tests/preflight (a tiny fixture image
   built with sfdisk/mkfs, one passing and one failing case per check: bad GPT names, loader inside esp, missing magic, module vermagic mismatch).
4. Output out/rgds-card/rgds-card-<version>.img.xz, .sha256, SOURCES.txt. Sizes in the report.
5. Update docs/release-rgds.md row 1 Status -> "doing (<branch>)", then "done (<sha>)" only when preflight is green and
   the image exists. Do not touch devices/rgds/ other files (48dc), modes/, melonds/, settings-app/.
time limit 2 h of wall time, then commit, push and report. Report: preflight output, sizes, pins that did not match, what is left.
Clean build outputs when done (find <dir> -mindepth 1 -delete on rust/target, build/, .gradle/, .cxx/, out/ caches).
```

### Corrections found by the first build (2026-12-16, `devices/rgds/card/`)
- **rkbin pin:** `74213af...` (the generic `packages/tools/rkbin`) has no `rk3568_ddr_1560MHz_v1.26.bin`, only v1.23. ROCKNIX's RK3566 project overrides it
  (`projects/ROCKNIX/packages/tools/rkbin`) with **`3e288fe814e059dd06833495f845cab04ac20a5c`**, tarball sha256 `db37f808...397edd8`, which has v1.26. `pins.txt` uses that.
- **Kernel pin:** the tag's RK3566 branch of `projects/ROCKNIX/packages/linux/package.mk` pins **7.3.5** (sha256 `8f293f83...f0990`), not the 7.1.2 of the generic file. All
  50 patches (3 `mainline`, 6 `mainline-rockchip`, 4 `7.3`, 37 device) apply in ROCKNIX's order with `patch --dry-run` first; no failures. `generic-dsi` is not a module: ROCKNIX copies `panel-generic-dsi.c` into the tree and builds it in (`obj-y`). `rtw88` is the in-kernel one (`CONFIG_RTW88_8821CS=m`), no out-of-tree copy. Config deltas on the pinned `.config`: `RD_ZSTD` on (it had only `RD_LZO`), `DRM_LIMA`/`DRM_PANFROST` off.
- **idblock magic:** U-Boot 2026.01's `mkimage -T rksd` writes `RKNS` at LBA 64, not `0xfcdc8c3b`; `devices/rgds.md` records that the ROCKNIX card, which has that same idbloader, is started by its own on-card U-Boot 2026.01. `preflight.sh` accepts `RKNS` (and `0xfcdc8c3b`) and checks the zero word at 0x268.
- **Layout:** a 7th partition `games` (exFAT, label `ETERNALOS`, last, grown on first boot) and a fixed 2 GiB `data`: `docs/image.md`.
- The `rk817_hp.conf` UCM file under `conf.d/simple-card/` is a symlink to the **RG-DS-Plus** directory: not used.

## 5. Open questions (only those that change what gets built)

**Decided by Kyle 2026-12-15:** questions 1 and 2 are yes: the public image ships the Rockchip DDR blob and libmali, each with its licence/notice text. The "fetch at install time" note in `devices/rgds.md` is superseded.

1. **Rockchip DDR blob**: ship it (every RK3568 distro does, no written grant), or first test on the device whether the stock eMMC loader runs from a card, in which case the card needs only a marker idblock? Recommend ship + test; Kyle decides the risk.
2. **libmali**: OK to ship the Arm EULA blob in the public image with notice (recommended, text read)? Reverses the "fetch at install time" note in `devices/rgds.md`.
3. **Kernel pin**: tag `20261202` says 7.1.2, the image says 7.3.5. The builder resolves this from the image; if the RK3566 patches only apply to one, which is acceptable? (Answer by the builder's dry run; only ask if neither applies.)
4. **Data partition growth** to the card size is not in `image/` yet: in the builder's scope (needs an initramfs step), no decision needed unless Kyle wants a fixed-size data partition instead.
