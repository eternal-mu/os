#!/bin/sh
# Runs from eternalos-usbnet.sh when the command line has eternalos.selftest=1 (devices/rgds/preflight.sh, under qemu): proves the state binds and a clean reboot.
U=/home/kiosk/.local/share/azahar-emu
[ -e $U/nand/00000000000000000000000000000000/title/00040030/00008f02/content/0000008a.app ] && echo "ETERNALOS-SELFTEST state-visible" > /dev/kmsg || echo "ETERNALOS-SELFTEST state-MISSING" > /dev/kmsg
{ echo "ETERNALOS-SELFTEST diag: $(findmnt -no SOURCE,OPTIONS $U 2>&1 | head -2 | tr '\n' ' ') owner $(stat -c '%u:%g %a' $U/nand/ 2>&1) $(ls -ld $U/nand 2>&1)"; su -s /bin/sh kiosk -c "touch $U/nand/.w" 2>&1 | head -2; } > /dev/kmsg 2>&1
su -s /bin/sh kiosk -c "touch $U/nand/.w" >/dev/null 2>&1 && echo "ETERNALOS-SELFTEST state-writable" > /dev/kmsg || echo "ETERNALOS-SELFTEST state-NOT-writable" > /dev/kmsg
O=/storage/games-internal/roms/3ds/azahar/nand/00000000000000000000000000000000
[ "$(stat -c %u $O $O/title 2>/dev/null | sort -u)" = 0 ] && echo "ETERNALOS-SELFTEST rocknix-owner-untouched" > /dev/kmsg || echo "ETERNALOS-SELFTEST rocknix-owner-CHANGED" > /dev/kmsg
# runtime dir for the fade script (kiosk user must be able to create files in it), stale shader marker cleared by eternalos-state.sh, core hook writes maps + core for azahar
[ -d /run/eternalos ] && su -s /bin/sh kiosk -c 'touch /run/eternalos/.w && rm -f /run/eternalos/.w' >/dev/null 2>&1 && echo "ETERNALOS-SELFTEST runtime-dir" > /dev/kmsg || echo "ETERNALOS-SELFTEST runtime-dir-MISSING" > /dev/kmsg
ls $U/shaders/vulkan/pipeline/ 2>/dev/null | grep -q -- '-loading.flag' && echo "ETERNALOS-SELFTEST stale-marker-STILL-THERE" > /dev/kmsg || echo "ETERNALOS-SELFTEST stale-marker-cleared" > /dev/kmsg
[ -f $U/shaders/vulkan/pipeline/0004003000008f02-ABCD.bin ] && echo "ETERNALOS-SELFTEST cache-kept" > /dev/kmsg || echo "ETERNALOS-SELFTEST cache-absent" > /dev/kmsg
cp /bin/sleep /tmp/azahar && su -s /bin/sh kiosk -c 'ulimit -c unlimited; /tmp/azahar 60 & p=$!; sleep 1; kill -SEGV $p; wait $p' >/dev/null 2>&1; sleep 3
ls /data/crash/*-azahar-*.maps >/dev/null 2>&1 && ls /data/crash/*-azahar-*.core.gz >/dev/null 2>&1 && echo "ETERNALOS-SELFTEST corehook-saved" > /dev/kmsg || echo "ETERNALOS-SELFTEST corehook-MISSING ($(cat /proc/sys/kernel/core_pattern) $(ls /data/crash 2>&1 | tr '\n' ' '))" > /dev/kmsg
# the kiosk drop-in took effect (start limit off; ExecStopPost = our root pkill only)
echo "ETERNALOS-SELFTEST kiosk-startlimit=$(systemctl show -p StartLimitIntervalUSec --value kiosk.service 2>&1)" > /dev/kmsg
echo "ETERNALOS-SELFTEST kiosk-stoppost=$(systemctl show -p ExecStopPost --value kiosk.service 2>&1 | tr '\n' ' ' | cut -c1-300)" > /dev/kmsg
echo "ETERNALOS-SELFTEST rebooting" > /dev/kmsg
systemctl reboot
