# RG DS (Anbernic, RK3568) probe notes, 2026-12-15

Serial `DEVICE-SERIAL`, lock `/tmp/device.lock`. Android 14, kernel 6.1.141 (Rockchip BSP), U-Boot 2017.09 (Rockchip, fw 12/08/2025), 2956 MB RAM, eMMC `mmcblk2` 31.27 GB (RX1BMB), no SD inserted.
Nothing was ever written to storage. Partition images read with `adb exec-out dd` into `/tmp/eternalos-probe/rgds/parts/` (not committed).

## STATUS: device is wedged in U-Boot fastboot (needs a power-button hold)
Cause is in "Q1" below. After the wedge: `fastboot getvar`/`reboot`, a host USB re-enumerate (`authorized` 0/1) and raw bulk-OUT writes (`tools/probe/unwedge.py`) all time out; the gadget is dead, not just mid-download. Nothing else was tried (no writes, no recovery attempts). Open risk: `adb reboot bootloader` writes a BCB `bootonce-bootloader` into `misc`; U-Boot should clear it when it enters fastboot, but I never read `misc` back after the wedge. If the device boots into fastboot again after a power cycle, `fastboot reboot` (works on a fresh session) fixes it.

## Q1 RAM boot (fastboot boot): mechanism works, payload size is the limit
- `adb reboot bootloader` -> U-Boot fastboot in **11.5 s**; USB `18d1:4d00` "USB download gadget" (Android `2207:0006`). `fastboot getvar all` works (`unlocked:no`, `secure:yes`, `max-download-size:0x04000000`, product `evb_rk3568`).
- U-Boot's fastboot command table (from the dump, `blob0` at 0xdacb0): reboot, getvar:, download:, upload, **boot**, continue, set_active, flashing, flash, erase, oem. So `fastboot boot` exists.
- Download buffer: **0x00c00800, 64 MiB** (disasm at 0x15190: `mov x1,#0xc00800; mov x2,#0x4000000`; `download:` handler at 0xa3a40 rejects >0x4000000).
- Measured: `fastboot stage` 64 KB and 4 MB OK (fresh session). The stock-style boot.img (64 MB trimmed to 40.4 MB; kernel Image alone is 37 MB, 15.4 MB gzip, 10.9 MB xz) stalled at "Sending", and 16 MB stalled too; after the first stall everything (even 4 MB, getvar) hangs.
- Hypothesis for the stall (from code, not tested on the device): the download RX handler (0xa3b18) prints a `.` to the console every 128 KiB (`written>>17` changes) and a newline every 74 dots (= **9,699,328 bytes**). `stdout=serial,vidconsole` (devices/rgds-uboot-env.txt), so the dots go to the panel framebuffer console; the first newline/scroll on the vidconsole is the likely hang. This predicts anything under ~9.2 MB downloads fine and anything over hangs the device. 4 MB is the only proven size. Safest next test, only when told: first transfer after a fresh `reboot bootloader`, `fastboot stage` of 8 MB random bytes (64 dots, no newline); never go above 9 MB.
- Consequence: the stock boot.img (40 MB) can never be the "round-trip" test image. A round-trip needs a purpose-built small image: Image.gz + DTB + tiny initramfs, **<= 8 MB total, ideally <= 4 MB**. A mainline tinyconfig-based arm64 kernel with DWC3 gadget (ACM/ECM), serial, eMMC read, built in, is ~3 MB gzipped. Android boot header v2 with `kernel` gzip works with this U-Boot (`kernel_addr_c` is set), Rockchip ignores the header load addresses on arm64.
- Rockchip reboot-mode map (DTB `reboot-mode`): bootloader=loader=0x5242c301, fastboot=0x5242c309, recovery=0x5242c303, normal=0x5242c300; **no maskrom mode**.

## Q2 our kernel from RAM: not reached
- Mainline has it: `arch/arm64/boot/dts/rockchip/rk3568-anbernic-rg-ds.dts` (compatible `anbernic,rg-ds`, in torvalds master 2026-12-15; patches by Chris Morgan, Jan 2026, panel driver jadard jd9365da-h3). Both DSI panels (`anbernic,rg-ds-display-bottom` on dsi0/vp0, `...-top` on dsi1/vp1), two GT911 touchscreens (i2c3 `touch1`, 640x480, inverted x/y; i2c5 `touch0`, 640x480), `&gpu` enabled (Panfrost), `&usb_host0_xhci` peripheral/high-speed (the gadget port), `&sdmmc0` = mmc1, `&sdhci` = mmc0 (eMMC). Use mainline, not the BSP.
- BSP fallback: stock kernel 6.1.141 has USB configfs ACM/NCM/RNDIS/FFS, DWC3, ROCKCHIP_VOP2, MALI_BIFROST built in (`/proc/config.gz`, also IKCFG in the boot.img kernel; `tools/probe/fdtdump.py` for the DTB inside `second` RSCE resource).
- A reboot from our kernel must reach Android: untested; plain `reboot` (PSCI) cold-resets to normal Android as long as `misc` holds no BCB.

## Q3 microSD boot (from the uboot dump: FIT with U-Boot proper `blob0`, `tools/probe/aarch64_xref.py`)
- `bootcmd=boot_android ${devtype} ${devnum};boot_fit;bootrkp;run distro_bootcmd`; `boot_targets=mmc1 mmc0 mtd2 mtd1 mtd0 usb0 pxe dhcp` (mmc1 = SD = `dwmmc@fe2b0000`/`&sdmmc0`, DTB `sd-uhs-sdr104`, `no-mmc`).
- `rkimg_bootdev`: `if mmc dev 1 && rkimgtest mmc 1; then devtype=mmc devnum=1 ("Boot from SDcard"); elif mmc dev 0 ...eMMC`. **`rkimgtest` (0x16390) reads LBA 64 of the SD and requires the Rockchip idblock magic word 0xfcdc8c3b** (what `mkimage -n rk3568 -T rksd` writes), plus a zero word at byte 0x268. No such SD -> eMMC Android as today. With one: `boot_android mmc 1` (needs Android-style `boot`/`misc` partitions in a GPT on the SD) and, when that fails, `boot_fit`, `bootrkp`, then `distro_bootcmd` -> `mmc1` -> `extlinux/extlinux.conf` or `boot.scr` on a bootable partition (`boot_prefixes=/ /boot/`). So a stock Debian-style extlinux SD works once it also has the idblock at LBA 64. The BootROM still takes the eMMC idblock first; the SD is only looked at by U-Boot.
- Skip-the-card-once: our Linux, running from the SD, overwrites the idblock magic at SD LBA 64 (SD write, not eMMC) and reboots; U-Boot then falls to eMMC Android. Android (root) restores it with `dd` to `/dev/block/mmcblk1`. No eMMC write on the Linux side.
- Untested on a real card (none available).

## Rockusb / loader mode
- `adb reboot loader` writes 0x5242c301 (same as bootloader); U-Boot (`boot mode: loader`) runs `rockusb 0 mmc 0` (or "Enter rockusb failed, fallback to bootrom"). Rockusb in U-Boot gives LBA read/write/erase, not RAM-load; `rkdeveloptool` is not installed on this host. `rkdeveloptool db <loader.bin>` (RAM load of DDR init + usbplug) is a **maskrom** command; no adb path reaches maskrom here (no `mode-maskrom`), and `getvar secure:yes` may mean the BootROM needs a signed loader. Treat as not a RAM-boot path.

## Q4 both screens
- Downstream: DRM `DSI-1` and `DSI-2` both connected, 640x480 each (plus a Writeback). Two GT911 touch devices (`gt9xx-0`, `gt9xx-1`, both 640x480); `gt9xx-1` has `ext_lcd_tp` and `flip_report_tp` set, i.e. the second panel. Which touch is on which panel needs a runtime tap test; the mainline DT names `touch0` (i2c5) and `touch1` (i2c3, inverted).
- Compositor: `cage` is single-output. sway or labwc (wlroots) support per-output placement; Azahar's separate-windows layout plus a rule pinning each window to an output, and `touchscreen` input mapped to its output (`map_to_output` in sway, `<touch mapToOutput>` in labwc). Not tested (no kernel booted).

## Q5 GPU (Mali-G52 2EE, Bifrost v7)
- Mesa Panfrost: GLES 3.1 (conformant on G52), GL 3.1, PanVK Vulkan listed 1.3 for v7 but experimental (needs `PAN_I_WANT_A_BROKEN_VULKAN_DRIVER=1`; conformance only on G610).
- Azahar (master): Qt GL context asks **GLES 3.2** (`format.setVersion(3,2)`) or **GL 4.3** (`GLAD_GL_VERSION_4_3` check, bootmanager.cpp), Vulkan renderer `TargetVulkanApiVersion = VK_API_VERSION_1_1` (vk_platform.h). On Linux aarch64 OpenGL is off by default (`ENABLE_OPENGL` OFF), Vulkan on.
- So: Panfrost GL/GLES (3.1) does **not** meet Azahar's GLES 3.2 / GL 4.3; only PanVK (experimental on G52) can, or Rockchip libmali (BSP kernel, `MALI_BIFROST` driver present; the Android build runs Azahar with its GLES 3.2/Vulkan 1.1). Needs a real run (`vulkaninfo`) to confirm.

## Q6 speed
- No public Azahar numbers found for RK3568/A55 (searches 2026-12-15). Reviews report DraStic (NDS) at full speed on the RG DS and weak results past N64/Dreamcast. 4x A55 @ ~1.8 GHz is well below what Azahar needs for most 3DS titles: guess no for full speed in general, maybe light titles; HOME menu fine. Azahar dropped official Anbernic support on 2026-10-26 (marketing dispute), irrelevant for our own Linux.

## Tools (this branch)
`tools/probe/fdtdump.py` (DTB to text, no dtc needed), `tools/probe/aarch64_xref.py` (string xrefs in `llvm-objdump -d` of the U-Boot blob), `tools/probe/unwedge.py` (feeds zeros to a stuck fastboot gadget; did not help here). U-Boot env/relevant lines: `devices/rgds-uboot-env.txt`.
