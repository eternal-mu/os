# U-Boot script (mkimage -T script), partition 1 of the SD: slot logic of docs/ota.md "UBootEnv" (boot_slot a|b, boot_try tries left,
# boot_ok), kept in /eternalos/env.txt on this partition. UNVERIFIED on the device: `env import -t`, `fatwrite` and `sysboot` in ROCKNIX's U-Boot.
setenv boot_slot a; setenv boot_try 3; setenv boot_ok 1
if load mmc ${devnum}:1 ${scriptaddr} eternalos/env.txt; then env import -t ${scriptaddr} ${filesize}; fi
if test "${boot_ok}" != 1; then
  if test "${boot_try}" = 0; then
    if test "${boot_slot}" = a; then setenv boot_slot b; else setenv boot_slot a; fi
    setenv boot_ok 1; setenv boot_try 3
  else
    setexpr boot_try ${boot_try} - 1
  fi
fi
env export -t -s 0x100 ${scriptaddr} boot_slot boot_try boot_ok
fatwrite mmc ${devnum}:1 ${scriptaddr} eternalos/env.txt ${filesize}
# partitions: 1 esp, 2 boot_a, 3 boot_b (docs/image.md)
if test "${boot_slot}" = a; then setenv bp 2; else setenv bp 3; fi
echo eternalos: slot ${boot_slot} try ${boot_try} ok ${boot_ok}
sysboot mmc ${devnum}:${bp} fat ${scriptaddr} /extlinux/extlinux.conf
