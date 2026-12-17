#!/bin/sh
# Mounts the user-visible exFAT partition `games` (label ETERNALOS) at /storage/eternalos and makes the folder contract exist.
# Runs once per boot from eternalos-storage.service. First boot only: grows partition 7 (`games`, always last) to fill the card.
# The card ships `games` at 1 GiB so a PC can copy the user's system files onto it BEFORE the first start. exFAT cannot be resized in place, so a volume
# that holds files is grown by: stash the files on /data, extend the partition, make a new exFAT, put the files back, verify, delete the stash
# (the steps and how a power cut resumes are written above resume_or_start). An empty volume is just extended and reformatted.
# Folder names are the contract with the Connect site and first-boot setup: system/{3ds,ds,dsi} games/{3ds,ds,dsi} saves updates screenshots reports.
# The env overrides below exist for tests/unit/test_storage_grow.py (fake tools, temp dirs); on the device none is set.
set -u
RUN=${ETERNALOS_RUN:-/run/eternalos}; LOG=$RUN/storage.log; mkdir -p "$RUN"; exec >>"$LOG" 2>&1
DEV=${GAMES_DEV:-/dev/disk/by-partlabel/games}; MNT=${GAMES_MNT:-/storage/eternalos}; MARK=${GROW_MARK:-/data/.eternalos-games-grown}
STORAGE=${STORAGE_ROOT:-/storage}; SYSFS=${GAMES_SYSFS:-/sys/class/block}; DATA=${GROW_DATA:-/data}; STASH=${GROW_STASH:-$DATA/.eternalos-grow-stash}
SHIPPED=${GAMES_SHIPPED_SECTORS:-"262144 2097152"}   # 128 MiB (older images) and 1 GiB, in 512-byte sectors: the sizes `games` ships at
ROOM_MB=${GROW_ROOM_MB:-64}                          # free space wanted on /data beyond the files themselves
TMPM=$RUN/g; STATE=$STASH/state; MANIFEST=$STASH/manifest; FILES=$STASH/files
# every line goes to the log; on the device it also goes to the console (UART), so a long first-boot grow can be followed from outside (tests/storage-grow.sh does)
say() { echo "eternalos-storage: $*"; [ -n "${GAMES_DEV_IS_FILE:-}" ] || { echo "eternalos-storage: $*" >/dev/console; } 2>/dev/null; return 0; }
isdev() { [ -b "$1" ] || { [ -n "${GAMES_DEV_IS_FILE:-}" ] && [ -e "$1" ]; }; }
isdev "$DEV" || { say "no partition named games ($DEV): nothing to mount"; exit 0; }
# /storage is an empty directory on the read-only system: put a tiny tmpfs on it so the mount point can exist
if ! mountpoint -q "$STORAGE" 2>/dev/null; then mount -t tmpfs -o size=1m,mode=0755 tmpfs "$STORAGE" || say "tmpfs on $STORAGE failed"; fi
mkdir -p "$MNT"
wipe() { [ -n "${1:-}" ] && { [ ! -d "$1" ] || { find "$1" -mindepth 1 -delete && rmdir "$1"; }; }; }   # delete a directory tree (never an empty path)
sha256() { if command -v sha256sum >/dev/null 2>&1; then sha256sum | cut -d' ' -f1; else shasum -a 256 | cut -d' ' -f1; fi; }
# one line per folder and file under $1, sorted: "d - - path" or "f size sha256 path" (exFAT names hold no tab or newline)
manifest() {
  ( cd "$1" && find . -mindepth 1 \( -type d -o -type f \) | LC_ALL=C sort | while IFS= read -r p; do
      if [ -d "$p" ]; then printf 'd\t-\t-\t%s\n' "$p"; else printf 'f\t%s\t%s\t%s\n' "$(wc -c <"$p" | tr -d ' ')" "$(sha256 <"$p")" "$p"; fi
    done )
}
# the state file: written whole to a temp name, flushed, renamed, flushed again (sync is the whole-system flush: slower but certain)
setstate() { printf '%s\n' "$1" >"$STATE.tmp" && sync && mv -f "$STATE.tmp" "$STATE" && sync; }
mount_ro() { mkdir -p "$TMPM" && mount -t exfat -o ro "$DEV" "$TMPM"; }
umount_tmp() { umount "$TMPM"; }
wait_for_dev() {
  # udev drops and re-creates the by-partlabel link while the kernel re-reads the table: wait for it (found in the VM: mkfs ran in the gap and failed)
  udevadm settle --timeout=10 2>/dev/null; for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do isdev "$DEV" && break; sleep 0.5; done
}
locate() { # which disk and partition number the games partition is (sets DISK, num, size)
  real=$(readlink -f "$DEV"); name=${real##*/}; sysd=$SYSFS/$name
  num=$(cat "$sysd/partition") || return 1; DISK=/dev/$(basename "$(readlink -f "$sysd/..")")
  size=$(cat "$sysd/size" 2>/dev/null)
  [ "$num" = 7 ] || { say "games is partition $num, not 7: not growing"; return 1; }
}
extend_partition() {
  locate || return 1
  sfdisk --relocate gpt-bak-std "$DISK" || say "could not move the backup GPT header (continuing)"
  echo ", +" | sfdisk -q --no-reread -N 7 "$DISK" || return 1
  partx -u "$DISK" 2>/dev/null || blockdev --rereadpt "$DISK" 2>/dev/null || true
  wait_for_dev
}
# is the stash a complete, byte-identical copy of what the manifest recorded? (names, sizes and sha256 of every file)
stash_ok() { [ -s "$MANIFEST" ] && [ -d "$FILES" ] && [ "$(manifest "$FILES")" = "$(cat "$MANIFEST")" ]; }
finish() { # the restore is verified: only now delete the stash (files first, the state file last), then mark
  wipe "$FILES" && rm -f "$MANIFEST" "$MANIFEST.new" "$STATE.tmp" && rm -f "$STATE" && rmdir "$STASH" || { say "could not delete the stash $STASH: leaving it (state restored)"; return 0; }
  sync; say "grow finished: every file is back and verified, stash deleted"; touch "$MARK" 2>/dev/null
}
# The stash/restore walk. The state is in $STATE; each step ends by writing the next state, so a power cut at any point resumes from the file:
#   stashing     copying the volume (mounted read-only) to $FILES. The partition is untouched: a cut here redoes the copy from scratch.
#   stashed      $FILES verified against $MANIFEST (names, sizes, sha256 of every file). Nothing has been changed yet.
#   partitioned  partition 7 extended to the end of the card. mkfs runs only from here, and only after the stash verified again.
#   formatted    new exFAT (label ETERNALOS) made. The stash is now the only copy of the files.
#   restoring    copying the stash back (mounted read-write); repeated whole after a cut (cp overwrites).
#   restored     the volume's manifest equals the stash manifest. Then: delete the stash, set the mark.
# An unknown or unreadable state: touch nothing, log, leave the stash. Never delete the stash before the restore is verified.
resume_or_start() { # $1 = the state to continue from. Returns 0 when finished, 1 when stopped (stash and volume left as they are)
  st=$1
  while :; do
    say "grow step: $st"
    case $st in
      stashing)
        wipe "$FILES"; rm -f "$MANIFEST" "$MANIFEST.new"; mkdir -p "$FILES" || return 1
        mount_ro || { say "cannot mount games read-only to stash it: not growing"; return 1; }
        manifest "$TMPM" >"$MANIFEST.new"
        if [ ! -s "$MANIFEST.new" ]; then umount_tmp; rm -f "$MANIFEST.new"; say "games has nothing readable to stash: not growing"; return 1; fi
        if ! cp -R "$TMPM/." "$FILES/"; then umount_tmp; say "copying games to the stash failed: not growing, files untouched"; return 1; fi
        umount_tmp || { say "cannot unmount games after stashing: not growing"; return 1; }
        mv -f "$MANIFEST.new" "$MANIFEST" && sync
        stash_ok || { say "the stash does not match games (sizes or checksums): not growing, files untouched"; return 1; }
        setstate stashed || return 1; st=stashed;;
      stashed)
        stash_ok || { say "the stash does not verify against its list: touching nothing, stash left in $STASH"; return 1; }
        extend_partition || { say "sfdisk failed: games not grown (stash kept, retried next boot)"; return 1; }
        setstate partitioned || return 1; st=partitioned;;
      partitioned)
        stash_ok || { say "the stash does not verify against its list: no mkfs, stash left in $STASH"; return 1; }
        isdev "$DEV" || wait_for_dev
        mkfs.exfat -L ETERNALOS "$DEV" >/dev/null || { say "mkfs failed (stash kept, retried next boot)"; return 1; }
        setstate formatted || return 1; st=formatted;;
      formatted)
        setstate restoring || return 1; st=restoring;;
      restoring)
        mkdir -p "$TMPM" && mount -t exfat -o uid=1000,gid=1000,fmask=0133,dmask=0022,iocharset=utf8,noatime "$DEV" "$TMPM" || { say "cannot mount the new games volume to restore: stash kept in $STASH"; return 1; }
        cp -R "$FILES/." "$TMPM/"; rc=$?
        sync; got=$(manifest "$TMPM"); umount_tmp
        [ "$rc" = 0 ] && [ "$got" = "$(cat "$MANIFEST")" ] || { say "the restore does not match the stash yet: stash kept in $STASH, retried next boot"; return 1; }
        setstate restored || return 1; st=restored;;
      restored)
        mount_ro || { say "cannot mount games to verify the restore: stash kept"; return 1; }
        got=$(manifest "$TMPM"); umount_tmp
        [ "$got" = "$(cat "$MANIFEST")" ] || { say "the volume does not match the stash: stash kept, restoring again"; setstate restoring || return 1; st=restoring; continue; }
        finish; return 0;;
      *) say "unknown grow state '$st': touching nothing, stash left in $STASH"; return 1;;
    esac
  done
}
# Entry for a volume (mounted read-only at $TMPM) that holds files at the shipped size. Any doubt = leave the files, no mkfs, no mark.
grow_with_files() {
  [ -n "${GROW_DATA:-}" ] || mountpoint -q /data 2>/dev/null || { say "/data is not mounted: not growing (no place for the stash)"; return 1; }
  used_kb=$(du -sk "$TMPM/" 2>/dev/null | cut -f1); avail_kb=$(df -Pk "$DATA" 2>/dev/null | awk 'NR==2 {print $4}')
  case $used_kb$avail_kb in ''|*[!0-9]*) say "cannot measure the files or the free space on $DATA: not growing"; return 1;; esac
  # no room: leave everything, set no mark. Every later boot measures again, so freeing space on /data lets the grow happen then.
  if [ "$avail_kb" -lt $((used_kb + ROOM_MB * 1024)) ]; then
    say "not enough room on $DATA to stash the files (need $((used_kb / 1024 + ROOM_MB)) MiB free, have $((avail_kb / 1024)) MiB): not growing now, files left as they are, no mark, tried again next boot"; return 1
  fi
  umount_tmp || { say "cannot unmount games after checking: not growing"; return 1; }
  mkdir -p "$STASH" && setstate stashing || { say "cannot create the stash in $STASH: not growing"; return 1; }
  say "games holds $((used_kb / 1024)) MiB of files: stashing them on $DATA, growing, restoring"
  resume_or_start stashing
}
grow() {
  # 1. a stash from an earlier boot comes first, whatever the mark says: its state file says where to continue
  if [ -e "$STASH" ] || [ -L "$STASH" ]; then
    if [ -f "$STATE" ]; then
      state=$(cat "$STATE" 2>/dev/null) || { say "cannot read $STATE: touching nothing, stash left in $STASH"; return 0; }
      say "found a grow in progress (state '$state'): continuing"
      resume_or_start "$state"; return 0
    elif [ -e "$STATE" ]; then say "$STATE is not a file: touching nothing, stash left in $STASH"; return 0
    elif rmdir "$STASH" 2>/dev/null; then say "removed an empty stash directory (a cut before its first state)"
    else say "$STASH exists without a state file: touching nothing"; return 0; fi
  fi
  [ -e "$MARK" ] && return 0
  for t in sfdisk partx mkfs.exfat exfatlabel; do command -v $t >/dev/null 2>&1 || { say "grow skipped: $t missing (system image needs the fdisk and exfatprogs packages); games stays at its shipped size"; return 0; }; done
  locate || return 0
  mount_ro || { say "cannot mount games read-only: not growing"; return 0; }
  if ! contents=$(ls -A "$TMPM/" 2>/dev/null); then
    umount_tmp
    say "cannot check whether games is empty: not growing"
    return 0
  fi
  if [ -n "$contents" ]; then
    # the user's files are on it (written before the first start). Grow only a volume still at its shipped size; a bigger one was grown already.
    case " $SHIPPED " in *" $size "*) ;; *) umount_tmp; say "games already holds files and is not at its shipped size ($size sectors): left alone"; touch "$MARK" 2>/dev/null; return 0;; esac
    grow_with_files || umount_tmp 2>/dev/null
    return 0
  fi
  umount_tmp || { say "cannot unmount games after checking: not growing"; return 0; }
  # a factory-fresh volume (no files at all) is simply recreated at the new size
  extend_partition || { say "sfdisk failed: games not grown"; return 0; }
  mkfs.exfat -L ETERNALOS "$DEV" >/dev/null && say "games grown to the end of the card and reformatted (it was empty)" && touch "$MARK" 2>/dev/null
}
grow
mount -t exfat -o uid=1000,gid=1000,fmask=0133,dmask=0022,iocharset=utf8,noatime "$DEV" "$MNT" || { say "mount of games failed"; exit 0; }
for d in system/3ds system/ds system/dsi games/3ds games/ds games/dsi saves updates screenshots reports art music; do mkdir -p "$MNT/$d"; done
# Copy (and refresh) the third-party licence texts, keeping any other file the user put there, so a PC user can read them from the card.
LIC=${LICENCES_SRC:-/usr/share/eternalos/licences}
if [ -d "$LIC" ]; then
  cp -RT "$LIC" "$MNT/licences" && say "licences copied to $MNT/licences" || say "licences copy failed"
fi
say "games mounted at $MNT"
