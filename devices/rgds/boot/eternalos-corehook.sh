#!/bin/sh
# core_pattern pipe handler (root, run by the kernel when a process dumps core):  |/etc/eternalos/corehook.sh %p %e %s %t
# The device has no gdb/coredumpctl, so keep what a Mac can analyse later: the crashed task's memory map and status (which library holds the faulting pc),
# and the core itself, gzipped and cut at 400 MB, for azahar and sway only. Kept in /data/crash (/storage/eternalos/data/crash on the device: private, never copied to the repo).
D=${ETERNALOS_CRASH_DIR:-/data/crash}; P=$1; C=$2; S=$3; T=$4
case $C in azahar|sway|azahar-*) ;; *) cat >/dev/null; exit 0;; esac
mkdir -p "$D" || { cat >/dev/null; exit 0; }
B=$D/$T-$C-$P-sig$S
cp /proc/"$P"/maps "$B.maps" 2>/dev/null; cp /proc/"$P"/status "$B.status" 2>/dev/null
gzip -1 | head -c 419430400 > "$B.core.gz"
# keep the newest 4 crashes
ls -1t "$D"/*.maps 2>/dev/null | tail -n +5 | while read -r m; do b=${m%.maps}; [ -n "$b" ] && rm -f -- "$b.maps" "$b.status" "$b.core.gz"; done
exit 0
