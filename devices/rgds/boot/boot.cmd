# U-Boot script (mkimage -T script), partition 1 (esp) of the RG DS card: the A/B slot logic of docs/ota.md "U-Boot".
# State is one text file on the esp, eternalos/env.txt (boot_slot a|b, boot_try tries left, boot_ok 1 = confirmed, per slot ok_a ok_b bad_a bad_b).
# The system writes it through ota/bootctl.py UBootEnv (set_active / mark_successful); this script counts the tries down and falls back.
# Tested for real by tests/unit/test_rgds_boot_script.py (host interpreter tests/unit/ubootsim.py). UNVERIFIED on the device: `env import -t`,
# `env export -t`, `fatwrite` and `booti` in the card's U-Boot (the first three are used by boot-rocknix.cmd on the device; env export is not).
# Variables from bootmeth_script: devtype, devnum (defaults below); partitions: 1 esp, 2 boot_a, 3 boot_b (docs/image.md).
if test -z "${devtype}"; then setenv devtype mmc; fi
if test -z "${devnum}"; then setenv devnum 1; fi
# Require all three fields; a missing, torn or corrupt env.txt boots slot a.
setenv boot_slot; setenv boot_try; setenv boot_ok
if load ${devtype} ${devnum}:1 ${pxefile_addr_r} eternalos/env.txt; then env import -t ${pxefile_addr_r} ${filesize}; fi
setenv boot_state_dirty 0
setenv v 0
if test "${boot_slot}" = a; then setenv v 1; fi
if test "${boot_slot}" = b; then setenv v 1; fi
if test "${boot_try}" = 0; then setenv v ${v}1; fi
if test "${boot_try}" = 1; then setenv v ${v}1; fi
if test "${boot_try}" = 2; then setenv v ${v}1; fi
if test "${boot_try}" = 3; then setenv v ${v}1; fi
if test "${boot_ok}" = 0; then setenv v ${v}1; fi
if test "${boot_ok}" = 1; then setenv v ${v}1; fi
if test "${v}" != 111; then echo eternalos: env.txt unusable, slot a; setenv boot_slot a; setenv boot_try 3; setenv boot_ok 1; setenv boot_state_dirty 1; fi
# an unconfirmed slot costs a try per boot; at 0 it is bad and the other slot, if not bad too, takes over (confirmed: nothing to count)
if test "${boot_ok}" != 1; then
  setenv boot_state_dirty 1
  if test "${boot_try}" = 0; then
    if test "${boot_slot}" = a; then
      setenv bad_a 1; setenv ok_a 0
      if test "${bad_b}" != 1; then setenv boot_slot b; fi
    else
      setenv bad_b 1; setenv ok_b 0
      if test "${bad_a}" != 1; then setenv boot_slot a; fi
    fi
    setenv boot_ok 1; setenv boot_try 3
  else
    setexpr boot_try ${boot_try} - 1
  fi
fi
# save the state BEFORE booting: a kernel that hangs must still have cost its try
setenv eternalos_save 'env export -t -s 0x100 ${pxefile_addr_r} boot_slot boot_try boot_ok ok_a ok_b bad_a bad_b; fatwrite ${devtype} ${devnum}:1 ${pxefile_addr_r} eternalos/env.txt ${filesize}'
# boot straight from boot_<slot> (not sysboot: ${boot_slot} in extlinux APPEND is unproven). Falls out if a file is missing.
# The kernel arguments are those of extlinux.conf (a test keeps the two equal) with eternalos.slot set here.
setenv eternalos_boot 'setenv bp 2; if test "${boot_slot}" = b; then setenv bp 3; fi; echo eternalos: slot ${boot_slot} try ${boot_try} ok ${boot_ok}; if load ${devtype} ${devnum}:${bp} ${kernel_addr_r} Image; then if load ${devtype} ${devnum}:${bp} ${ramdisk_addr_r} initrd.img; then setenv rdsize ${filesize}; if load ${devtype} ${devnum}:${bp} ${fdt_addr_r} dtb/rk3568-anbernic-rg-ds.dtb; then setenv bootargs eternalos.slot=${boot_slot} eternalos.wdt=1 watchdog.handle_boot_enabled=0 console=ttyS2,1500000 console=tty0 vt.global_cursor_default=0 loglevel=3 quiet panic=5 fsck.mode=skip; booti ${kernel_addr_r} ${ramdisk_addr_r}:${rdsize} ${fdt_addr_r}; fi; fi; fi'
if test "${boot_state_dirty}" = 1; then run eternalos_save; fi
run eternalos_boot
# this slot could not be loaded (empty or half written): mark it bad and try the other one, once
echo eternalos: slot ${boot_slot} has no complete boot piece
if test "${boot_slot}" = a; then
  setenv bad_a 1; setenv ok_a 0
  if test "${bad_b}" != 1; then setenv boot_slot b; fi
else
  setenv bad_b 1; setenv ok_b 0
  if test "${bad_a}" != 1; then setenv boot_slot a; fi
fi
setenv boot_ok 1; setenv boot_try 3
run eternalos_save
run eternalos_boot
echo eternalos: no bootable slot, leaving it to U-Boot
