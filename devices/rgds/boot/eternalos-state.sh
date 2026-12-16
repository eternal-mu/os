#!/bin/sh
# RG DS, file mode: Kyle's 3DS state stays where ROCKNIX keeps it (/storage/.config/azahar and the targets of its absolute symlinks); nothing is copied.
# Each directory is bind-mounted uid-mapped (root on disk shows as the kiosk user, kiosk writes land as root), so Azahar can write and ROCKNIX sees its own files.
M="X-mount.idmap=u:0:1000:1 g:0:1000:1"
[ -d /storage/.config/azahar ] || { echo "eternalos-state: no /storage/.config/azahar"; exit 0; }
for d in /storage/roms/3ds/azahar /storage/roms/savestates/3ds; do [ -d "$d" ] && mount --bind -o "$M" "$d" "$d"; done
U=/home/kiosk/.local/share/azahar-emu; mkdir -p $U
mount --bind -o "$M" /storage/.config/azahar $U
