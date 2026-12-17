#!/bin/sh
# Runs ON the RG DS under ROCKNIX (as root). One-shot try of our image:  tryboot.sh real|wdt|badkernel|hang [failsafe-seconds, default 600]   then reboot yourself.
# Everything here only touches /flash/eternalos, /flash/boot.scr and the NAME of /flash/extlinux/extlinux.conf (never its content).
#   tryboot.sh status | tryboot.sh undo (puts extlinux.conf back without booting ours)
set -eu
F=${TRYBOOT_FLASH:-/flash}; C=$F/extlinux/extlinux.conf; O=$C.rocknix-orig   # TRYBOOT_FLASH, TRYBOOT_NO_REMOUNT: tests only
rw() { [ -n "${TRYBOOT_NO_REMOUNT:-}" ] || mount -o remount,rw $F; }; ro() { sync; [ -n "${TRYBOOT_NO_REMOUNT:-}" ] || mount -o remount,ro $F; }
# The devpack must carry the bench failsafe unit AND its enable link (2026-12-17: a CI build's devpack had none, so nothing could bring the RG DS back).
# Stage with devices/rgds/boot/morning-stage.sh, which merges the bench layer in. unsquashfs where there is one (Linux), else mount it (ROCKNIX has no unsquashfs).
UNIT=etc/systemd/system/eternalos-bench-failsafe.service; WANT=etc/systemd/system/multi-user.target.wants/eternalos-bench-failsafe.service
has_failsafe() {
  [ -f "$1" ] || return 1
  if command -v unsquashfs >/dev/null 2>&1; then
    l=$(unsquashfs -ll "$1" 2>/dev/null) || return 1
    printf '%s\n' "$l" | grep -q " squashfs-root/$UNIT\$" && printf '%s\n' "$l" | grep -q " squashfs-root/$WANT ->"
  else
    m=$(mktemp -d) || return 1; mount -t squashfs -o ro,loop "$1" "$m" 2>/dev/null || { rmdir "$m"; return 1; }
    [ -f "$m/$UNIT" ] && [ -L "$m/$WANT" ]; rc=$?; umount "$m"; rmdir "$m"; return $rc
  fi
}
case ${1:-status} in
  status) ls -l $C $O $F/boot.scr $F/eternalos/mode 2>&1; cat $F/eternalos/mode 2>/dev/null; exit 0;;
  undo) rw; [ -f $C ] || cp -p $O $C; ro; echo restored; exit 0;;
  real|wdt|badkernel|hang) mode=$1; SEC=${2:-${FAILSAFE_SEC:-600}};;
  *) echo "usage: $0 real|wdt|badkernel|hang|status|undo" >&2; exit 2;;
esac
[ -f $F/eternalos/Image ] && [ -f $F/eternalos/boot.scr ] || { echo "no $F/eternalos/Image or $F/eternalos/boot.scr"; exit 1; }
case $SEC in ''|0|*[!0-9]*) echo "failsafe seconds must be a positive number, got '$SEC': not armed" >&2; exit 1;; esac
has_failsafe $F/eternalos/devpack.sqfs || { echo "$F/eternalos/devpack.sqfs has no bench failsafe (eternalos-bench-failsafe.service, enabled): not armed. Stage with morning-stage.sh, which merges the bench layer in" >&2; exit 1; }
rw
[ -f $O ] || cp -p $C $O                # the backup, once, byte for byte
cmp $C $O 2>/dev/null || [ ! -f $C ] || { ro; echo "extlinux.conf differs from its backup, not touching it"; exit 1; }
printf 'mode=%s\n' $mode > $F/eternalos/mode
: > $F/eternalos/bench-mute               # bench tries are silent: eternalos-bench-mute.service mutes every playback control while this file exists (rm it to hear ours)
echo $SEC > $F/eternalos/bench-failsafe   # bench failsafe: this boot reboots itself to ROCKNIX after $SEC seconds unless /run/eternalos/failsafe-disarm exists (tryboot.sh <mode> <seconds>, or FAILSAFE_SEC; rm the file for none)
[ -f $F/boot.scr ] && ! grep -q eternalos-rocknix $F/boot.scr && { echo "a different /boot.scr exists, not overwriting"; ro; exit 1; }
cp $F/eternalos/boot.scr $F/boot.scr
rm -f $C                                 # the flag: with no extlinux.conf, U-Boot falls through to boot.scr
sync; ro
echo "armed ($mode): reboot now. U-Boot restores extlinux.conf itself before booting ours."
