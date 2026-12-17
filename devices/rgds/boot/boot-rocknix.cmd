# U-Boot script for the RG DS card that already runs ROCKNIX (mainline U-Boot 2026.01 on the SD, standard boot: extlinux first, then boot.scr).
# Installed as /boot.scr on the ROCKNIX FAT partition. It runs ONLY when ROCKNIX's extlinux/extlinux.conf is absent (the one-shot flag is
# "ROCKNIX renamed it to extlinux.conf.rocknix-orig", eternalos/tryboot on the device); with the file present ROCKNIX boots first and this never runs.
# Order matters for the fallback:
#   1. consume the flag: write the backup back as extlinux/extlinux.conf (fatwrite), so ANY later reset, hang or power cycle boots ROCKNIX;
#   2. arm the RK3568 DW watchdog (fe600000) by hand: this U-Boot has no `wdt` command and does not autostart it. TORR 0xf = 2^31 cycles;
#      watchdog.handle_boot_enabled=0 on the command line: the kernel must NOT feed a watchdog it did not open (default WATCHDOG_HANDLE_BOOT_ENABLED=y feeds it for ever once dw_wdt
#      probes, so a kernel that is alive but stuck before the initramfs opens it never reset: rc3 12-17, no ROCKNIX for hours). Only the initramfs daemon, then systemd, feed it now.
#   3. boot ours (mode=real; mode=wdt = the same without the kiosk/GPU stack, for the in-guest watchdog hang test) or one of the two fallback tests (mode=badkernel: booti fails then `reset`; mode=hang: watchdog alone must reset).
# Variables from bootmeth_script: devtype, devnum, distro_bootpart (defaults below if a build leaves them out).
if test -z "${devtype}"; then setenv devtype mmc; fi
if test -z "${devnum}"; then setenv devnum 1; fi
if test -z "${distro_bootpart}"; then setenv distro_bootpart 1; fi
setenv d ${devtype} ${devnum}:${distro_bootpart}
setenv mode real
if load ${d} ${pxefile_addr_r} eternalos/mode; then env import -t ${pxefile_addr_r} ${filesize}; fi
echo eternalos: one-shot try, mode ${mode}
if load ${d} ${pxefile_addr_r} extlinux/extlinux.conf.rocknix-orig; then
  fatwrite ${devtype} ${devnum}:${distro_bootpart} ${pxefile_addr_r} extlinux/extlinux.conf ${filesize}
fi
if test -e ${d} extlinux/extlinux.conf; then echo eternalos: ROCKNIX extlinux.conf restored; else echo eternalos: RESTORE FAILED, not booting ours; sleep 3; reset; fi
mw.l 0xfe600004 0xf
mw.l 0xfe600000 0x1d
mw.l 0xfe60000c 0x76
echo eternalos: watchdog armed
if test "${mode}" = hang; then echo eternalos: test mode hang, waiting for the watchdog; while true; do sleep 1; done; fi
if test "${mode}" = badkernel; then load ${d} ${kernel_addr_r} eternalos/dtb/rk3568-anbernic-rg-ds.dtb; booti ${kernel_addr_r} - ${fdt_addr_r}; echo eternalos: booti failed as intended; sleep 2; reset; fi
if load ${d} ${kernel_addr_r} eternalos/Image && load ${d} ${ramdisk_addr_r} eternalos/initrd.img; then
  setenv rdsize ${filesize}
  if load ${d} ${fdt_addr_r} eternalos/dtb/rk3568-anbernic-rg-ds.dtb; then
    fdt addr ${fdt_addr_r}; fdt resize 4096; fdt mknode / reserved-memory; fdt set /reserved-memory '#address-cells' <2>; fdt set /reserved-memory '#size-cells' <2>; fdt set /reserved-memory ranges; fdt mknode /reserved-memory ramoops@7ff00000; fdt set /reserved-memory/ramoops@7ff00000 compatible ramoops; fdt set /reserved-memory/ramoops@7ff00000 reg <0x0 0x7ff00000 0x0 0x100000>; fdt set /reserved-memory/ramoops@7ff00000 no-map; fdt set /reserved-memory/ramoops@7ff00000 record-size <0x20000>; fdt set /reserved-memory/ramoops@7ff00000 console-size <0x80000>; fdt set /reserved-memory/ramoops@7ff00000 pmsg-size <0x0>; fdt set /reserved-memory/ramoops@7ff00000 ftrace-size <0x0>
    setenv bootargs rdinit=/init eternalos.file=eternalos/system-arm64.img eternalos.dir=eternalos eternalos.slot=a eternalos.wdt=1 watchdog.handle_boot_enabled=0 console=ttyS2,1500000 console=tty0 vt.global_cursor_default=0 loglevel=4 quiet panic=5 fsck.mode=skip
    if test "${mode}" = wdt; then setenv bootargs ${bootargs} systemd.mask=kiosk.service; fi
    booti ${kernel_addr_r} ${ramdisk_addr_r}:${rdsize} ${fdt_addr_r}
  fi
fi
echo eternalos: boot failed, resetting; sleep 2; reset
