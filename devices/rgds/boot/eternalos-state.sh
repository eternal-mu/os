#!/bin/sh
# RG DS, file mode: give the kiosk user a private, writable copy of ROCKNIX's Azahar state (nand + sdmc) and leave ROCKNIX's own tree untouched.
# ROCKNIX's kernel has no USER_NS (no uid-mapped binds) and its files are root-owned, so we never chown them: the state is copied once, on the device,
# into our own data dir (/data/azahar = /storage/eternalos/data/azahar, chown'ed 1000:1000 there) and that copy is bound over the kiosk user's Azahar dir.
# Nothing here goes into the image, the repo or a log. Re-run safe: an existing copy is kept (our own saves live in it).
# `state.sh own` (kiosk ExecStartPre, root): /storage is ext4 here, so the directories first boot made as root (saves, games/<system>, art, ...) would refuse the kiosk user's mkdir
# (eternalos-mode: PermissionError on saves/dsi). Hand the directories down to depth 2 to the kiosk user. Never data/ (private) or system/ (firmware), never a file, never recursive.
if [ "${1:-}" = own ]; then
  R=${ETERNALOS_OWN_ROOT:-/storage/eternalos}; O=${ETERNALOS_OWN_UID:-1000}
  [ -d "$R" ] || exit 0
  find "$R" -mindepth 1 -maxdepth 2 -type d ! -user "$O" ! -path "$R/data" ! -path "$R/data/*" ! -path "$R/system" ! -path "$R/system/*" 2>/dev/null | while IFS= read -r d; do chown "$O:$O" "$d"; done
  exit 0
fi
U=/home/kiosk/.local/share/azahar-emu
D=/data/azahar
SRC=/storage/.config/azahar
mkdir -p "$U"
if [ ! -d "$D/nand" ] && [ -d "$SRC" ]; then
  # ROCKNIX mounts /storage/roms from games-internal; its absolute symlinks use that view
  [ -d /storage/games-internal/roms ] && [ -d /storage/roms ] && mount --bind /storage/games-internal/roms /storage/roms
  find "$D.part" -mindepth 1 -delete 2>/dev/null
  mkdir -p "$D.part"
  for s in nand sdmc; do [ -e "$SRC/$s" ] && cp -aL "$SRC/$s" "$D.part/$s"; done
  # the card is built on a Mac: AppleDouble ._* files and .DS_Store came along into ROCKNIX's tree; our copy never carries them (ROCKNIX's own tree stays as it is)
  find "${D:?}.part" -type f \( -name '._*' -o -name '.DS_Store' \) -delete
  chown -R 1000:1000 "$D.part" && mv "$D.part" "$D" || echo "eternalos-state: copy failed"
  umount /storage/roms 2>/dev/null
fi
[ -d "$D" ] || mkdir -p "$D"
chown 1000:1000 "$D"
mount --bind "$D" "$U"
mkdir -p "$U/states" && chown 1000:1000 "$U/states"   # the Connect `states` root (profile usb_bridge.roots.states) must exist
echo "eternalos-state: $U <- $D ($(ls "$D" | tr '\n' ' '))"
# a stale "shader cache load crashed" marker (left by a crash of a previous boot) would open Azahar's "Shader Cache Crash" dialog: clear it (our copy only; the script refuses anything else)
[ -x /etc/eternalos/clear-shader-flag.sh ] && /etc/eternalos/clear-shader-flag.sh "$U"
