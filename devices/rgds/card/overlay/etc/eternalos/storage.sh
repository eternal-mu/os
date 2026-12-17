#!/bin/sh
# Mounts the user-visible exFAT partition `games` (label ETERNALOS) at /storage/eternalos and makes the folder contract exist.
# Runs once per boot from eternalos-storage.service. First boot only: grows partition 7 (`games`, always last) to fill the card.
# Folder names are the contract with the Connect site and first-boot setup: system/{3ds,ds,dsi} games/{3ds,ds,dsi} saves updates screenshots reports.
set -u
LOG=/run/eternalos/storage.log; mkdir -p /run/eternalos; exec >>"$LOG" 2>&1
DEV=${GAMES_DEV:-/dev/disk/by-partlabel/games}; MNT=${GAMES_MNT:-/storage/eternalos}; MARK=${GROW_MARK:-/data/.eternalos-games-grown}
say() { echo "eternalos-storage: $*"; }
[ -b "$DEV" ] || { say "no partition named games ($DEV): nothing to mount"; exit 0; }
# /storage is an empty directory on the read-only system: put a tiny tmpfs on it so the mount point can exist
if ! mountpoint -q /storage 2>/dev/null; then mount -t tmpfs -o size=1m,mode=0755 tmpfs /storage || say "tmpfs on /storage failed"; fi
mkdir -p "$MNT"
grow() {
  [ -e "$MARK" ] && return 0
  for t in sfdisk partx mkfs.exfat exfatlabel; do command -v $t >/dev/null 2>&1 || { say "grow skipped: $t missing (system image needs the fdisk and exfatprogs packages); games stays at its shipped size"; return 0; }; done
  real=$(readlink -f "$DEV"); name=${real##*/}; sysd=/sys/class/block/$name
  num=$(cat "$sysd/partition") || return 0; disk=/dev/$(basename "$(readlink -f "$sysd/..")")
  [ "$num" = 7 ] || { say "games is partition $num, not 7: not growing"; return 0; }
  # only a factory-fresh volume (no files at all) is recreated at the new size; anything else is left alone
  mkdir -p /run/eternalos/g && mount -t exfat -o ro "$DEV" /run/eternalos/g 2>/dev/null || { say "cannot mount games read-only: not growing"; return 0; }
  if ! contents=$(find /run/eternalos/g -mindepth 1 -maxdepth 1 -printf x -quit); then
    umount /run/eternalos/g
    say "cannot check whether games is empty: not growing"
    return 0
  fi
  umount /run/eternalos/g || { say "cannot unmount games after checking: not growing"; return 0; }
  [ -z "$contents" ] || { say "games already holds files: not growing"; touch "$MARK" 2>/dev/null; return 0; }
  sfdisk --relocate gpt-bak-std "$disk" || say "could not move the backup GPT header (continuing)"
  echo ", +" | sfdisk -q --no-reread -N 7 "$disk" || { say "sfdisk failed: games not grown"; return 0; }
  partx -u "$disk" 2>/dev/null || blockdev --rereadpt "$disk" 2>/dev/null || true
  # udev drops and re-creates the by-partlabel link while the kernel re-reads the table: wait for it (found in the VM: mkfs ran in the gap and failed)
  udevadm settle --timeout=10 2>/dev/null; for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do [ -b "$DEV" ] && break; sleep 0.5; done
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
