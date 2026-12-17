# RG Vita Pro (Anbernic, RK3576) probe notes, 2026-12-15

Serial `<serial: see ~/.config//devices.json>`, lock `/tmp/device.lock`. **Not probed on the device in this run**: after the RG DS wedged in fastboot the maintainer said to keep fastboot off both devices and not touch either. Purpose per Kyle 12-15: boot-path and performance tests only; the product targets dual-screen devices (RG DS first).

## From the spec and public sources
- Android 14, Rockchip kernel 6.1.141, bootloader unlocked, `adb shell` root, same partition set (uboot trust misc dtbo vbmeta boot recovery backup security baseparameter cache metadata frp super userdata), eMMC `mmcblk2`, no microSD in it.
- Mainline DT exists: `arch/arm64/boot/dts/rockchip/rk3576-anbernic-rg-vita-pro.dts` in torvalds master 2026-12-15 (compatible `anbernic,rg-vita-pro`, one `&dsi` panel, `&sdmmc` = mmc1, `dr_mode = "otg"`, `&gpu`).
- Same Rockchip U-Boot family (the RG DS U-Boot even carries `rockchip,rk3576-dwc3`), so expect the same fastboot size trap and the same `rkimg_bootdev` SD logic; RG DS findings are in `rgds.md`. Unverified on this device.

## To do when released
Read-only first: `dd` the same partitions, run the `rgds.md` U-Boot analysis (`rkimgtest`, `boot_targets`, fastboot buffer address/size and dot printing). Only then fastboot, with payload <= 4 MB.

## GPU/speed
Mali-G52 on RK3576 per the spec (check: RK3576 normally has Mali-G52 MC3). Same Panfrost/PanVK conclusions as the RG DS. 4x A72 + 4x A53 is 2-3x the per-core CPU of the RG DS (A55): full-speed 3DS is plausible for many titles under Android; no public Azahar numbers found.
