#!/bin/sh
# Runs ON the RG DS under ROCKNIX (as root). One-shot try of our image:  tryboot.sh real|wdt|badkernel|hang [failsafe-seconds, default 120]   then reboot yourself.
# Everything here only touches /flash/eternalos, /flash/boot.scr and the NAME of /flash/extlinux/extlinux.conf (never its content).
#   tryboot.sh status | tryboot.sh undo (puts extlinux.conf back without booting ours)
set -eu
F=/flash; C=$F/extlinux/extlinux.conf; O=$C.rocknix-orig
rw() { mount -o remount,rw $F; }; ro() { sync; mount -o remount,ro $F; }
case ${1:-status} in
  status) ls -l $C $O $F/boot.scr $F/eternalos/mode 2>&1; cat $F/eternalos/mode 2>/dev/null; exit 0;;
  undo) rw; [ -f $C ] || cp -p $O $C; ro; echo restored; exit 0;;
  real|wdt|badkernel|hang) mode=$1; SEC=${2:-${FAILSAFE_SEC:-120}};;
  *) echo "usage: $0 real|wdt|badkernel|hang|status|undo" >&2; exit 2;;
esac
[ -f $F/eternalos/Image ] && [ -f $F/eternalos/boot.scr ] || { echo "no $F/eternalos/Image or $F/eternalos/boot.scr"; exit 1; }
rw
[ -f $O ] || cp -p $C $O                # the backup, once, byte for byte
cmp $C $O 2>/dev/null || [ ! -f $C ] || { ro; echo "extlinux.conf differs from its backup, not touching it"; exit 1; }
printf 'mode=%s\n' $mode > $F/eternalos/mode
: > $F/eternalos/bench-mute               # bench tries are silent: eternalos-bench-mute.service mutes every playback control while this file exists (rm it to hear ours)
case $SEC in ''|*[!0-9]*) SEC=120;; esac; echo $SEC > $F/eternalos/bench-failsafe   # bench failsafe: this boot reboots itself to ROCKNIX after $SEC seconds unless /run/eternalos/failsafe-disarm exists (tryboot.sh <mode> <seconds>, or FAILSAFE_SEC; rm the file for none)
[ -f $F/boot.scr ] && ! grep -q eternalos-rocknix $F/boot.scr && { echo "a different /boot.scr exists, not overwriting"; ro; exit 1; }
cp $F/eternalos/boot.scr $F/boot.scr
rm -f $C                                 # the flag: with no extlinux.conf, U-Boot falls through to boot.scr
sync; ro
echo "armed ($mode): reboot now. U-Boot restores extlinux.conf itself before booting ours."
