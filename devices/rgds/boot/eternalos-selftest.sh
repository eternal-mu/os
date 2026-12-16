#!/bin/sh
# Runs from eternalos-usbnet.sh when the command line has eternalos.selftest=1 (devices/rgds/preflight.sh, under qemu): proves the state binds and a clean reboot.
U=/home/kiosk/.local/share/azahar-emu
[ -e $U/nand/00000000000000000000000000000000/title/00040030/00008f02/content/0000008a.app ] && echo "ETERNALOS-SELFTEST state-visible" > /dev/kmsg || echo "ETERNALOS-SELFTEST state-MISSING" > /dev/kmsg
{ echo "ETERNALOS-SELFTEST diag: $(findmnt -no SOURCE,OPTIONS $U 2>&1 | head -2 | tr '\n' ' ') owner $(stat -c '%u:%g %a' $U/nand/ 2>&1) $(ls -ld $U/nand 2>&1)"; su -s /bin/sh kiosk -c "touch $U/nand/.w" 2>&1 | head -2; } > /dev/kmsg 2>&1
su -s /bin/sh kiosk -c "touch $U/nand/.w" >/dev/null 2>&1 && echo "ETERNALOS-SELFTEST state-writable" > /dev/kmsg || echo "ETERNALOS-SELFTEST state-NOT-writable" > /dev/kmsg
echo "ETERNALOS-SELFTEST rebooting" > /dev/kmsg
systemctl reboot
