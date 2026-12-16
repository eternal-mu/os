#!/bin/sh
# RG DS, file mode: Kyle's Azahar state stays where ROCKNIX keeps it; nothing is copied. ROCKNIX's kernel has no USER_NS, so no uid-mapped binds: the Azahar state tree
# (/storage/.config/azahar and the nand/sdmc dirs its absolute symlinks point to) is chown'ed to the kiosk user once (ROCKNIX runs as root and does not care). Game files are not touched.
U=/home/kiosk/.local/share/azahar-emu
[ -d /storage/.config/azahar ] || { echo "eternalos-state: no /storage/.config/azahar"; exit 0; }
# ROCKNIX mounts /storage/roms from games-internal; its symlinks use that view
[ -d /storage/games-internal/roms ] && [ -d /storage/roms ] && mount --bind /storage/games-internal/roms /storage/roms
for d in /storage/.config/azahar /storage/roms/3ds/azahar; do [ -d "$d" ] && [ "$(stat -c %u "$d/nand" 2>/dev/null || stat -c %u "$d")" != 1000 ] && chown -R -h 1000:1000 "$d"; done
mkdir -p $U; mount --bind /storage/.config/azahar $U
