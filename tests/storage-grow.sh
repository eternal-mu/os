#!/bin/bash
# `games` first-boot grow (eternalos-storage.service, /etc/eternalos/storage.sh) in the arm64 VM, on the 7-partition test disk (image/assemble-disk.sh).
#   Case A (empty shipped `games`, disk bigger than the image, like a card larger than the 2 GiB-ish image):
#     boot 1: partition 7 grows to the end of the disk, exFAT label ETERNALOS, mounted at /storage/eternalos with the folder set, mark file written;
#     boot 2: not grown or reformatted again (same partition table, the file written after boot 1 is still there, no "grown" line in the log).
#   Case B (`games` already holds one file): not grown, not reformatted, the file is still there, the mark is written.
#   tests/storage-grow.sh        env: OUT_DIR (default ~/.cache/eternalos-build-vm/out: disk-qemu-arm64.qcow2, disk-qemu-arm64-onefile.qcow2),
#                                      GROW_MIB (256, how much bigger the disk is than the image), BOOT_WAIT (s, default 180)
# The disks are copied to a scratch dir (deleted at exit); the originals are never booted with --persist. No private data is used.
set -u
cd "$(dirname "$0")/.." && HERE=$PWD
O=${OUT_DIR:-$HOME/.cache/eternalos-build-vm/out}; GROW=${GROW_MIB:-256}; BOOT_WAIT=${BOOT_WAIT:-180}
for f in disk-qemu-arm64.qcow2 disk-qemu-arm64-onefile.qcow2; do [ -f "$O/$f" ] || { echo "missing $O/$f (build it: image/assemble-disk.sh, docs/image.md)"; exit 2; }; done
S=$(mktemp -d "${TMPDIR:-/tmp}/storage-grow.XXXXXX"); export R=$S/run; mkdir -p "$R"; FAILED=0
stopvm() { if [ -f "$R/qemu.pid" ]; then p=$(cat "$R/qemu.pid"); kill "$p" 2>/dev/null; for _ in $(seq 20); do kill -0 "$p" 2>/dev/null || break; sleep .5; done; rm -f "$R/qemu.pid"; fi; }
trap 'stopvm; [ -d "${S:-}" ] && find "$S" -mindepth 1 -delete && rmdir "$S"' EXIT
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
gx() { python3 tools/gx.py "$@" | tr -d '\r'; }
# boot DISK (persisting), wait until eternalos-storage.service has finished
boot() {
  stopvm; BOOT_TIMEOUT=5 DISK=$1 tools/run-arm64.sh --headless --keep --persist >/dev/null 2>&1   # no HOME frame is expected here: only the unit matters
  local i; for i in $(seq $((BOOT_WAIT / 3))); do
    [ "$(gx 'systemctl is-active eternalos-storage.service' 2>/dev/null | tail -1)" = active ] && return 0; sleep 3; done
  echo "FAIL  eternalos-storage.service did not become active within ${BOOT_WAIT}s"; FAILED=1; return 1
}
poweroff_vm() { gx -t 20 'sync; systemctl poweroff' >/dev/null 2>&1; for _ in $(seq 40); do kill -0 "$(cat "$R/qemu.pid")" 2>/dev/null || break; sleep .5; done; stopvm; }
# facts about the games partition, one line: "<start> <size> <diskblocks> <fstype> <label> <mountpoint>"
facts() { gx 'g=$(readlink -f /dev/disk/by-partlabel/games); n=${g##*/}; d=$(basename "$(readlink -f /sys/class/block/$n/..)"); echo "$(cat /sys/class/block/$n/start) $(cat /sys/class/block/$n/size) $(cat /sys/class/block/$d/size) $(blkid -o value -s TYPE $g) $(blkid -o value -s LABEL $g) $(findmnt -n -o TARGET $g)"' | tail -1; }
ptable() { gx 'sfdisk -d $(readlink -f /dev/disk/by-partlabel/games | sed "s/p\?[0-9]*$//") | grep -E "^/dev" | sed "s/^[^ ]*//"' ; }

echo "== case A: empty shipped games, disk ${GROW} MiB bigger than the image"
cp "$O/disk-qemu-arm64.qcow2" "$S/a.qcow2" && qemu-img resize -q "$S/a.qcow2" +${GROW}M
boot "$S/a.qcow2" || { poweroff_vm; }
read -r START SIZE DISKSZ FST LABEL MNT <<<"$(facts)"; echo "boot 1: games start=$START size=$SIZE disk=$DISKSZ fs=$FST label=$LABEL mount=$MNT"
check "boot 1: games was grown to the end of the disk (ends within 1 MiB of the backup GPT)" '[ -n "$SIZE" ] && [ $((START + SIZE)) -ge $((DISKSZ - 33 - 2048)) ] && [ "$SIZE" -gt 262144 ]'
check "boot 1: games is exFAT, label ETERNALOS" '[ "$FST" = exfat ] && [ "$LABEL" = ETERNALOS ]'
check "boot 1: mounted at /storage/eternalos" '[ "$MNT" = /storage/eternalos ]'
for _ in 1 2 3 4 5 6 7 8; do   # sysbridge makes the folders a moment after it starts: wait for it, and name what is missing
  FOLDERS=$(gx 'cd /storage/eternalos && n=0; m=; for d in system/3ds system/ds system/dsi games/3ds games/ds games/dsi saves updates screenshots reports art music; do if [ -d "$d" ]; then n=$((n+1)); else m="$m $d"; fi; done; echo folders=$n missing=[$m]' | grep -o 'folders=[0-9]* missing=.*' | tail -1 | tr -d '\r')
  case $FOLDERS in folders=12*) break;; esac; sleep 5
done
echo "boot 1: $FOLDERS"
check "boot 1: the folder set exists (system/{3ds,ds,dsi} games/{3ds,ds,dsi} saves updates screenshots reports art music)" 'case $FOLDERS in folders=12*) true;; *) false;; esac'
check "boot 1: usable size matches the partition (df is within 4 MiB of it)" '[ "$(gx "df -m --output=size /storage/eternalos | tail -1" | tail -1 | tr -d " ")" -ge $(( SIZE / 2048 - 4 )) ]'
check "boot 1: the grow mark is on /data" 'gx "test -e /data/.eternalos-games-grown && echo y" | tail -1 | grep -q y'
check "boot 1: the log says it grew" 'gx "grep -c \"games grown\" /run/eternalos/storage.log" | tail -1 | grep -q "^1$"'
gx 'echo canary > /storage/eternalos/saves/canary.txt && sync' >/dev/null; PT1=$(ptable); SIZE1=$SIZE
poweroff_vm
boot "$S/a.qcow2" || { poweroff_vm; }
read -r START SIZE DISKSZ FST LABEL MNT <<<"$(facts)"; echo "boot 2: games start=$START size=$SIZE fs=$FST label=$LABEL mount=$MNT"
check "boot 2: partition table unchanged (not grown again)" '[ "$(ptable)" = "$PT1" ] && [ "$SIZE" = "$SIZE1" ]'
check "boot 2: the file written after boot 1 is still there (not reformatted)" '[ "$(gx "cat /storage/eternalos/saves/canary.txt" | tail -1)" = canary ]'
check "boot 2: the log has no grow or format line" '! gx "grep -E \"games grown|not growing|grow skipped\" /run/eternalos/storage.log" | grep -q .'
check "boot 2: still mounted at /storage/eternalos" '[ "$MNT" = /storage/eternalos ]'
poweroff_vm

echo "== case B: games already holds one file, disk ${GROW} MiB bigger than the image"
cp "$O/disk-qemu-arm64-onefile.qcow2" "$S/b.qcow2" && qemu-img resize -q "$S/b.qcow2" +${GROW}M
boot "$S/b.qcow2" || { poweroff_vm; }
read -r START SIZE DISKSZ FST LABEL MNT <<<"$(facts)"; echo "boot 1: games start=$START size=$SIZE disk=$DISKSZ fs=$FST label=$LABEL mount=$MNT"
check "one-file games: not grown (still the shipped 128 MiB = 262144 sectors)" '[ "$SIZE" = 262144 ]'
check "one-file games: the file is still there, unchanged" '[ "$(gx "cat /storage/eternalos/one.txt" | tail -1)" = hello ]'
check "one-file games: still exFAT, label ETERNALOS, mounted at /storage/eternalos" '[ "$FST" = exfat ] && [ "$LABEL" = ETERNALOS ] && [ "$MNT" = /storage/eternalos ]'
check "one-file games: the log says it was left alone" 'gx "grep -c \"already holds files\" /run/eternalos/storage.log" | tail -1 | grep -q "^1$"'
poweroff_vm

[ $FAILED = 0 ] && echo "storage-grow: ALL PASS" || echo "storage-grow: FAILED"
exit $FAILED
