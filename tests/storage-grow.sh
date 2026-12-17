#!/bin/bash
# `games` first-boot grow (eternalos-storage.service, /etc/eternalos/storage.sh) in the arm64 VM, on the 7-partition test disk (image/assemble-disk.sh).
#   Case A (empty shipped `games`, disk bigger than the image, like a card larger than the 2 GiB-ish image):
#     boot 1: partition 7 grows to the end of the disk, exFAT label ETERNALOS, mounted at /storage/eternalos with the folder set, mark file written;
#     boot 2: not grown or reformatted again (same partition table, the file written after boot 1 is still there, no "grown" line in the log).
#   Case B (the user's files were copied to ETERNALOS before the first start: ~450 MiB, firmware + keys + games, nested folders, an empty file and folder):
#     boot 1: partition 7 grows to the end of the disk, exFAT ETERNALOS, EVERY file is back with the same sha256, the stash on /data is gone, the mark is written;
#     boot 2: nothing is done again.
#   Case C (the same card, power cut = qemu killed -9 while the files are being put back): the next boot finishes; every file intact (sha256), stash gone.
#   tests/storage-grow.sh        env: OUT_DIR (default ~/.cache/eternalos-build-vm/out: disk-qemu-arm64.qcow2, disk-qemu-arm64-files.qcow2 + .sha256 (image/assemble-disk.sh with GAMES_DIR)),
#                                      CASES (ABC: which cases to run), GROW_MIB (256, how much bigger the disk is than the image), BOOT_WAIT (s, default 900: a grow with 450 MiB of files stashes, formats and restores)
# The disks are copied to a scratch dir (deleted at exit); the originals are never booted with --persist. No private data is used.
set -u
cd "$(dirname "$0")/.." && HERE=$PWD
O=${OUT_DIR:-$HOME/.cache/eternalos-build-vm/out}; GROW=${GROW_MIB:-256}; BOOT_WAIT=${BOOT_WAIT:-900}
for f in disk-qemu-arm64.qcow2 disk-qemu-arm64-files.qcow2 disk-qemu-arm64-files.sha256; do [ -f "$O/$f" ] || { echo "missing $O/$f (build it: image/assemble-disk.sh, docs/image.md)"; exit 2; }; done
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

if [[ ${CASES:-ABC} == *A* ]]; then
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

fi
M64=$(base64 < "$O/disk-qemu-arm64-files.sha256" | tr -d '\n')   # the file list with sha256, written to the guest and checked there
# after a grown boot of the files card: grown to the end, every file identical, stash gone, mark written, one grow in the log
files_checks() { # $1 = label
  read -r START SIZE DISKSZ FST LABEL MNT <<<"$(facts)"; echo "$1: games start=$START size=$SIZE disk=$DISKSZ fs=$FST label=$LABEL mount=$MNT"
  check "$1: games was grown to the end of the disk, beyond the shipped 1 GiB" '[ -n "$SIZE" ] && [ $((START + SIZE)) -ge $((DISKSZ - 33 - 2048)) ] && [ "$SIZE" -gt 2097152 ]'
  check "$1: exFAT, label ETERNALOS, mounted at /storage/eternalos" '[ "$FST" = exfat ] && [ "$LABEL" = ETERNALOS ] && [ "$MNT" = /storage/eternalos ]'
  gx "echo $M64 | base64 -d > /tmp/m.sha" >/dev/null
  RES=$(gx -t 400 'cd /storage/eternalos && sha256sum -c --quiet /tmp/m.sha >/tmp/m.out 2>&1; echo sums_rc=$? files=$(wc -l < /tmp/m.sha) empty=$([ -d empty-dir ] && echo y)' | grep -o 'sums_rc=.*' | tail -1)
  echo "$1: $RES"
  check "$1: every file is back with the same sha256, the empty file and the empty folder too" 'case $RES in "sums_rc=0 files=8 empty=y") true;; *) false;; esac'
  check "$1: the stash on /data is deleted and the grow mark is written" 'gx "test ! -e /data/.eternalos-grow-stash && test -e /data/.eternalos-games-grown && echo y" | tail -1 | grep -q y'
  check "$1: the log says the grow finished" 'gx "grep -c \"grow finished\" /run/eternalos/storage.log" | tail -1 | grep -q "^1$"'
  echo "$1: /data $(gx 'df -Pk /data | tail -1' | tail -1)   boot-time storage log: $(gx 'grep eternalos-storage /run/eternalos/storage.log | cut -c1-110 | tr "\n" "|"' | tail -1)"
}

if [[ ${CASES:-ABC} == *B* ]]; then
echo "== case B: games holds ~450 MiB of the user's files (copied before the first start), disk ${GROW} MiB bigger than the image"
cp "$O/disk-qemu-arm64-files.qcow2" "$S/b.qcow2" && qemu-img resize -q "$S/b.qcow2" +${GROW}M
T0=$SECONDS; boot "$S/b.qcow2" || { poweroff_vm; }; echo "boot 1 took $((SECONDS - T0)) s to a finished storage unit"
files_checks "boot 1"
poweroff_vm
boot "$S/b.qcow2" || { poweroff_vm; }
check "boot 2: nothing is done again (no grow line in this boot's log)" '! gx "grep -E \"grow|stash\" /run/eternalos/storage.log" | grep -q .'
gx "echo $M64 | base64 -d > /tmp/m.sha" >/dev/null
check "boot 2: the files are still all there (sha256)" '[ "$(gx -t 400 "cd /storage/eternalos && sha256sum -c --quiet /tmp/m.sha >/dev/null 2>&1; echo rc=\$?" | tail -1)" = rc=0 ]'
poweroff_vm

fi
if [[ ${CASES:-ABC} == *C* ]]; then
echo "== case C: the same card, power cut while the files are put back, then the next boot"
cp "$O/disk-qemu-arm64-files.qcow2" "$S/c.qcow2" && qemu-img resize -q "$S/c.qcow2" +${GROW}M
stopvm; BOOT_TIMEOUT=5 DISK="$S/c.qcow2" tools/run-arm64.sh --headless --keep --persist >/dev/null 2>&1
# the serial login only comes up after the storage unit, so the cut is timed from the console: storage.sh prints "grow step: <state>" there
SEEN=$(python3 - "$R/ser.sock" "$BOOT_WAIT" "$(cat "$R/qemu.pid")" <<'PY'
import os, re, socket, sys, time
s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.settimeout(2); end = time.time() + float(sys.argv[2]); buf = b""
while time.time() < end:
    try: d = s.recv(4096)
    except socket.timeout: continue
    if not d: break
    buf += d; m = re.search(rb"grow step: restoring", buf)
    if m: time.sleep(float(os.environ.get("CUT_DELAY", "0.2"))); os.kill(int(sys.argv[3]), 9); print("restoring"); sys.exit(0)   # the whole grow takes ~3 s on a Mac (hvf), the copy back well under a second: power cut right in it
print("none")
PY
)
echo "state seen before the cut: ${SEEN:-none}"
check "case C: the storage unit was in the middle of putting the files back" '[ "$SEEN" = restoring ]'
sleep 1; rm -f "$R/qemu.pid"; echo "power cut (qemu killed -9 just after the copy back began)"
boot "$S/c.qcow2" || { poweroff_vm; }
CONT=$(gx 'grep -o "grow in progress (state .[a-z]*.)" /run/eternalos/storage.log' | tail -1); echo "next boot: ${CONT:-nothing to continue}"
check "case C: the next boot found the grow in progress and continued it (CUT_DELAY=0 or 0.1 if the cut came too late)" '[ -n "$CONT" ]'
files_checks "after the cut"
poweroff_vm

fi
[ $FAILED = 0 ] && echo "storage-grow: ALL PASS" || echo "storage-grow: FAILED"
exit $FAILED
