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

## ROCKNIX on microSD, bring-up to 3DS HOME (2026-12-15, `eternalos-rgds-bringup`)
Device runs ROCKNIX 20261201 (kernel 7.3.5, mainline-based) from the microSD; Android on eMMC untouched. Access `ssh rgds-rocknix` (USB net gadget). All scripts are in `devices/rgds/` (run on the device unless noted).

| Step | Result |
|---|---|
| GPU, libmali (ROCKNIX default) | works: Vulkan 1.3.303 "Mali-G52" (Arm blob g29p1), see `docs/gpu.md` section 6 |
| GPU, PanVK (Mesa 26.2.4) | **no**: reports Vulkan 1.0.354; Azahar aborts "Vulkan 1.1 is required, but only 1.0 is supported by device!" |
| GPU, Panfrost GL (graphics_api=1) | **no**: Azahar `QEGLPlatformContext: Failed to create context: 3009`, then segfault |
| System files + HOME Menu | works: the primed Azahar state from the VM image (nand with the decrypted firmware titles, sdmc, sysdata, first-run setup already done) copied by `provision.sh`; no network, no wizard |
| HOME on both screens | works: top screen on DSI-2, bottom on DSI-1, 640x480 each, via sway rules in `azahar-home.sh`. Shots (private, off-repo): `/mnt/build/eternalos/shots/rgds-home-*.png` |
| Launch to HOME | 18.3 / 18.6 / 18.9 s (Azahar start to first bottom-screen frame, `measure-home.sh`, warm cache); device reboot to ssh answering about 35 s |
| Buttons reach HOME | works with a virtual pad that carries the InputPlumber DualSense's GUID (`padtap.py`; Azahar profile 1, A = joystick button 1, D-pad = hat): cursor moves, A presses. The physical buttons and InputPlumber were not pressed (nobody at the device) |
| Touch reaches HOME | works with a virtual GT911-named touchscreen (`touchtap.py`): a tap on the wrench icon of the bottom screen selects it. A finger on the real panel was not tested |
| The test game (60 s) | boots from a file path to its first-run screens and intro; presented frames per second (Wayland `commit` count, `WAYLAND_DEBUG`): 59-61 on the dialog screens, **44.8 average, 24 minimum** during the intro cut scene (1x resolution, libmali Vulkan). PanVK and GL: cannot start Azahar, so no numbers |

### Screens and touch (on hardware)
- **Top = DSI-2, bottom = DSI-1** (640x480, `normal` transform on both; ROCKNIX sets none). From the device tree: DRM DSI-1 = `dsi@fe060000` = DT `panel0` (`anbernic,rg-ds-display-bottom`, `backlight0`), DSI-2 = `dsi@fe070000` = `panel1` (`...-top`, `backlight1`). It fits ROCKNIX: EmulationStation draws on DSI-2, windows titled "Secondary" go to DSI-1, DSI-1 is powered off outside dual-screen apps. `devices/rgds.screens.toml` was the other way round and is fixed.
- **Touch:** both GT911s are named `Goodix Capacitive TouchScreen`, ids `1046:911`, one sway identifier. They differ by path: `platform-fe5e0000.i2c` (i2c5, `/dev/input/event3`) is the bottom panel's, `platform-fe5c0000.i2c` (i2c3, `event2`, inverted x/y in the DT, handled by the kernel) is the top's. The old guess `gt9xx-0/-1` does not exist here. ROCKNIX's `touchcontrol` quirk puts each into one half of the layout via `LIBINPUT_CALIBRATION_MATRIX` (i2c3: `0.5 0 0 0 1 0`, i2c5: `0.5 0 0.5 0 1 0`), which is correct only with DSI-2 at x=0 and DSI-1 at x=640 (our layout). A name-based `map_to_output` cannot tell them apart. ROCKNIX's `sway-touch.service` fails on this device (two identifiers in one `swaymsg` call); harmless.
- The assignment is from the DT and ROCKNIX's own rules, not from a person watching the panels or tapping them; the first on-device look should confirm it (a tap on the lower panel must move the HOME cursor).

### Fixes and gotchas (all in `devices/rgds/azahar-home.sh`)
1. Fresh SD has no `/storage/.local/share`; `start_azahar.sh`'s `ln` then fails, Azahar makes a private empty user dir and finds no nand. `mkdir -p` first (and delete that stray dir if it exists: nand directory is `/storage/.local/share/azahar`, a link to `/storage/.config/azahar`).
2. EmulationStation (`essway`) is a second fullscreen window on the top output and reads every pad: it popped over Azahar when pad events arrived. The script stops `essway` for the run and starts it again.
3. Placement: sway `for_window` rules (top window `Azahar <ver> [| game]` to workspace 1 = DSI-2; `Azahar` / `... | Secondary Window` to workspace 2 = DSI-1; fullscreen), plus `output DSI-1 power on`.
4. libmali's Wayland WSI hands Azahar an empty surface-format list at about 1 launch in 4 (`vk::SurfaceFormatKHR` vector assert, abort within 2 s of start); a relaunch works, the script retries up to 4 times. Polling `grim` in a tight loop during startup made it more likely.
5. Two Azahars at once (3.0 GB RAM, about 0.9 GB each) trigger the OOM killer; kill by PID before relaunching.
6. Switching GPU userspace: `gpudriver panfrost|libmali` then reboot (it swaps kernel modules and masks the other Vulkan ICD). Left on `libmali`, the ROCKNIX default. PanVK needs `PAN_I_WANT_A_BROKEN_VULKAN_DRIVER=1`.
7. Audio: master volume set to 0 at the start (`amixer sset Master 0`); the screens were blanked at the end.

## microSD boot piece next to ROCKNIX (built 2026-12-16, `eternalos-shared-image`; NOT flashed, nothing here ran on the device)
`devices/rgds/boot/build.sh` (run through `tools/build-vm.sh image arm64`, `DEVICES=rgds STEPS=boot`) takes ROCKNIX 20261201's RK3566 **Specific**
image (the one listing "Anbernic Rg Ds") and produces `boot-rgds.img`, `esp-rgds.img` and `uboot-rgds.bin` (16.7 MB, SD LBA 64..32767: Rockchip
idbloader at LBA 64, U-Boot proper `u-boot.itb` at LBA 16384). Why ROCKNIX's kernel and not Debian's 7.3.4 (which does have the DTB): libmali
is the only working Vulkan here (`docs/gpu.md`) and needs ROCKNIX's out-of-tree `mali_kbase.ko` (`usr/lib/kernel-overlays/base/lib/modules/7.3.5/mali-bifrost`),
built for ROCKNIX's 7.3.5. The devpack carries that module, `arm/mali/*` firmware and `libmali.so.1` + `libMaliVulkan.so.1` (g29p1) with an ICD file and
`LD_LIBRARY_PATH` drop-in for the kiosk session. **Licences:** kernel GPL-2.0, U-Boot GPL-2.0+, ROCKNIX distribution GPL-2.0 (its README adds NonCommercial/ShareAlike
wording: check before redistributing), idbloader contains Rockchip's rkbin DDR blob, libmali is Arm proprietary (EULA `LES-PRE-20769`): never put it in a
public download; fetch it from ROCKNIX at install time on the user's machine.

Putting it on a card next to ROCKNIX (the stock U-Boot in eMMC boots the SD when LBA 64 holds the idblock magic, Q3 above; Android stays on eMMC):
1. Two options: (a) own card: GPT per `docs/image.md` (`esp` 64 MiB at 16 MiB or later because the loader occupies LBA 64..32767, `boot_a`, `boot_b`, `system_a`, `system_b`, `data`),
   `dd if=uboot-rgds.bin of=/dev/sdX bs=512 seek=64 conv=notrunc`, then the images into the partitions with `dd`; (b) the same card as ROCKNIX: ROCKNIX already has the
   loader at LBA 64 and partitions 1 (`ROCKNIX`, 2 GiB, LBA 32768) and 2 (`STORAGE`); shrink/skip `STORAGE`, add our 5 partitions after it. ROCKNIX's `extlinux/extlinux.conf`
   would then boot first, so ours must be selected by editing which one U-Boot finds first (its `boot_targets` order and `-bootable` partition flags) **(not tested)**.
2. Install our `boot.scr` where U-Boot's `distro_bootcmd` looks first (partition 1 of our card, `bootable` flag), which then chooses `boot_a`/`boot_b` by `eternalos/env.txt`.
3. Unverified until a card boots: `env import`/`fatwrite`/`sysboot` in ROCKNIX's U-Boot; `${boot_slot}` expansion in extlinux `APPEND`; whether ROCKNIX's kernel builds
   squashfs/overlay/vfat/ext4 in (the initramfs found no module to load: `initrd 888K: 0 modules`); the screens map match by I2C path (`eternalos-inputs` still matches by name).

## Own image next to ROCKNIX (`eternalos-rgds-own-image`, 2026-12-15): boot path, one-shot, what ran
**Boot path (read from the device, read-only).** ROCKNIX is started by a **mainline U-Boot 2026.01 that lives on the SD** (`/proc/device-tree/chosen/u-boot,version`; idbloader at SD LBA 64, `u-boot.itb` at LBA 16384; the eMMC Android loader is not in the path). Standard boot: `bootcmd=bootflow scan -lb`, boot_targets `mmc1 mmc0 ...`, bootmeths extlinux then script, 2 s `bootdelay`, **no saved environment**, `fatwrite` present, no `wdt` command, watchdog `fe600000` (DW) **not** armed (CR=0x8). ROCKNIX's FAT partition (`/flash`, label ROCKNIX, mounted ro) has `KERNEL`, `SYSTEM`, `device_trees/`, `extlinux/extlinux.conf` (one entry, `FDT /device_trees/rk3568-anbernic-rg-ds.dtb`, `boot=LABEL=ROCKNIX disk=LABEL=STORAGE`). `/storage` is ext4 (label STORAGE); `/storage/roms` is ROCKNIX's bind of `/storage/games-internal/roms`.

**One-shot without an environment (files only).** extlinux wins while `extlinux/extlinux.conf` exists. `eternalos/tryboot.sh real|badkernel|hang` (run on the device) copies `/flash/eternalos/boot.scr` to `/flash/boot.scr`, keeps the **byte-identical backup** `extlinux.conf.rocknix-orig` and **renames** `extlinux.conf` away: that rename is the flag. U-Boot then falls through to `boot.scr` (`devices/rgds/boot/boot-rocknix.cmd`), which (1) **consumes the flag first** by `fatwrite`-ing the backup back as `extlinux.conf`, so any later reset, hang or power cycle boots ROCKNIX; (2) arms the RK3568 watchdog by hand (`mw.l 0xfe600004 0xf; 0xfe600000 0x1d; 0xfe60000c 0x76`, 2^31 cycles = about 90 s); (3) loads `eternalos/Image` (= ROCKNIX's own `KERNEL`, byte-identical), `initrd.img`, the rg-ds dtb and boots with `rdinit=/init eternalos.file=eternalos/system-arm64.img eternalos.wdt=1 console=tty0`. Files added: `/flash/boot.scr`, `/flash/eternalos/*`, `/storage/eternalos/system-arm64.img` (+ `data/`, `boot_ok`); the only ROCKNIX file touched is the **name** of `extlinux.conf`.

**Fallback proof (2026-12-15, device clock EST):** test A `booti` of a dtb as kernel: `reset`, ROCKNIX up **~20 s** after the trigger. Test B (watchdog armed, then a hang): ROCKNIX up **~110 s** after the trigger. Mind that the kernel feeds a watchdog that was running at boot for ever (`WATCHDOG_HANDLE_BOOT_ENABLED`) once Linux is up, so the loader's arming only covers the time until the kernel; our initramfs opens it (`eternalos.wdt=1`, busybox `watchdog`) and systemd takes over (`RuntimeWatchdogSec=30`).

**Why the first tries ended in a bare `#` (found 2026-12-15):** ROCKNIX's kernel has `RD_LZO` only (no ZSTD/GZIP/XZ). Our zstd initrd was **silently ignored** and ROCKNIX's built-in `/init` ran and dropped to a shell. The RG DS initrd is now an uncompressed cpio (`INITRD_COMP=none`). Everything else the initramfs needs (loop, squashfs, overlay, ext4, vfat, mmc, dw_wdt) is built into that kernel, so it loads no modules.

**Result of the first real one-shot (same day):** kernel start about 26 s after the trigger, `boot_ok` at 8-13 s kernel uptime (`/storage/eternalos/boot_ok`), ssh over the USB gadget (same NCM 1d6b:0104, `169.254.170.2` / `fe80::2`, host key regenerated, root with the key from `/storage/.ssh/authorized_keys`), sway with DSI-2 (640x480 at 0,0) and DSI-1 (at 640,0) and Azahar running. Not yet: **HOME**. Found on the way: (1) the primed 3DS state is behind absolute `/storage/...` symlinks, and `/storage/roms` is a bind: `eternalos-state.sh` mounts `/storage`, binds games-internal/roms and chowns only the Azahar state tree to the kiosk user (ROCKNIX's kernel has **no USER_NS**: idmapped binds fail; they passed under qemu's Debian kernel, which is why a kernel-config check exists); (2) libmali's `.so.1` sonames were missing and `panfrost` loaded next to `mali_kbase`: fixed in the devpack; (3) `eternalos-splash` was never in the shared image (only `host/mac/build.sh` built it): masked for the RG DS, the shared image still needs it; (4) a **clean reboot out of our image did not return within 3 min** (cause unknown; qemu reboots cleanly in 4 s; `RebootWatchdogSec=2min` should have reset it).

**Preflight (`devices/rgds/preflight.sh`, run before every copy to the device).** Static (builder): kernel config from the Image's IKCONFIG vs initrd format (this fails a zstd initrd and a missing `/init`), `/init` mode and interpreter, every command `/init` calls exists, modules, squashfs compression, boot.scr has `rdinit=/init`, `console=tty0`, restores before arming before `booti`, every `ExecStart` of an enabled unit exists, libmali NEEDED resolve, panfrost blacklisted, no uid-mapped mounts without USER_NS. Dynamic (qemu `-M virt`, HVF, builder's Debian kernel + the real initrd with a second cpio of modules appended, disks labelled ROCKNIX/STORAGE): A boot to `boot_ok` + state visible/writable + clean `systemctl reboot`; B missing system image: `FATAL`, `last-boot.log` on the FAT, reboot in 3 s; C the real ROCKNIX Image on virt runs **our** init (no virtio there: ends in die() and a reboot). It prints the sha256 of what it checked; copy exactly those files.

**Device-step rules (Kyle, 2026-12-15).** After any reboot, poll ssh for 3 min with a **fresh** `remote ssh` lease per attempt (the old forward dies when the USB gadget re-enumerates; this, not a hang, caused my first false NEED RESET) and compare the device's uptime/boot id. If nothing: report "NOT BACK, maintainer check needed" (maintainer cycles the USB port and checks ssh), not NEED RESET. Our `eternalos-usbnet.sh` leaves port 22 to main's `eternalos-ssh.service` when that unit exists.
