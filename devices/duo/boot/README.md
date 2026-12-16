# Retroid Pocket Duo boot piece: recipe only (2026-12-16). EVERYTHING HERE IS UNVERIFIED: no Duo exists in this repo's lab yet.
Sources are from `docs/os-base.md` (web reading 12-15); nothing was downloaded, built or booted.

## Goal
A `boot_a`/`boot_b` FAT image (contract: `docs/image.md`) carrying a Duo kernel, its device tree, firmware, `devpack.sqfs` and
an initrd (`image/mkinitramfs.sh`), plus a BLS entry for OpenABL. The shared `system-arm64.img` is used unchanged.

## Pieces to fetch (all unverified)
| Piece | Source | Licence | Check |
|---|---|---|---|
| Kernel | Retroid's published Linux tree for the Duo (`os-base.md`: "Linux 7.3 tree", Armada 20261109 runs it) | GPL-2.0 | which repo/branch Armada pins; config with `CONFIG_DRM_MSM`, both DSI panels, touch, `EFI_STUB` |
| Patches | Armada's kernel patch set for the Duo (dual panels, gamepad, audio, Wi-Fi) | GPL-2.0-or-later (Armada's own code) | whether they apply to the tree above or are already in it |
| Device tree | built from that tree (`sm8750`/Duo `.dts`; exact name unverified, `os-base.md` says SoC is Snapdragon 8 Elite class) | GPL-2.0 | OpenABL selects the DT by its "Device model" setting (OpenABL README) |
| Boot loader | OpenABL, installed once through Retroid's fastboot (needs bootloader unlock: `docs/installer.md`) | GPL-3.0 | OpenABL menu appears on Vol-; splash needs `splash_region` in the DT |
| Firmware | linux-firmware for Adreno (a7xx `gen70500_*.fw`-class names, unverified), Wi-Fi/BT, audio DSP, touch | linux-firmware licences differ per file; some Qualcomm blobs are **not redistributable**: they are extracted from the user's own Android partitions at install time | list per file before shipping anything |
| GPU userspace | Mesa freedreno/Turnip in the system image (Adreno 722/735-class; Vulkan for Azahar) | MIT | Azahar speed under Linux is unmeasured (`os-base.md` change-the-answer #2) |

## Boot entry (OpenABL, BLS style, unverified syntax)
`/loader/entries/eternalos-duo.conf` on the ESP-like partition OpenABL reads: `linux /Image`, `initrd /initrd.img`,
`devicetree /dtb/<duo>.dtb`, `options eternalos.slot=a console=tty0 quiet`. OpenABL has no GRUB-style env, so the slot flag is
the Android-style GPT slot attribute (`docs/ota.md` "AndroidAB", `abctl`) and the entry for slot b points at `boot_b`;
whether OpenABL can pick a partition by slot is the first thing to check. UKI alternative: one `\EFI\BOOT\BOOTAA64.EFI`
built from kernel + initrd + cmdline; then `boot_a/b` hold UKIs and the slot logic is the UEFI boot order.

## Recipe (to write once the sources above are pinned)
`devices/duo/boot/build.sh` = `devices/rgds/boot/build.sh` with: kernel from the Retroid tree built with the Armada patches
(cross `aarch64-linux-gnu-`), `make dtbs modules_install`, firmware list file, `screens.toml` for the Duo's two panels
(DSI connector names unknown until a boot), `/etc/tmpfiles.d` console link (`ttyMSM0`, unverified), a BLS entry instead
of extlinux. Open: suspend, battery, 3DS camera, GPU speed (`os-base.md`).
