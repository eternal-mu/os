#!/bin/sh
# Bench only. The RG DS kernel has CONFIG_STATIC_USERMODEHELPER_PATH=/sbin/usermode-helper: the core_pattern pipe (and every other usermode helper) is exec'd as
# `/sbin/usermode-helper <program> <args>`. The read-only system image has no such file, so the kernel logged "coredump: N(azahar): |/etc/eternalos/corehook.sh pipe
# failed" and no crash was ever recorded. This puts a read-only overlay (the devpack's /etc/eternalos/usbin, holding the helper) over /usr/sbin. Never fails the boot.
# Test hooks: USERMODE_HELPER_SRC / _DST / _MOUNT.
SRC=${USERMODE_HELPER_SRC:-/etc/eternalos/usbin}; DST=${USERMODE_HELPER_DST:-/usr/sbin}; MNT=${USERMODE_HELPER_MOUNT:-mount}
[ -e "$DST/usermode-helper" ] && exit 0
"$MNT" -t overlay overlay -o "lowerdir=$SRC:$DST" "$DST" && echo "usermode-helper: overlay on $DST" || echo "usermode-helper: overlay failed; cores stay unrecorded"
exit 0
