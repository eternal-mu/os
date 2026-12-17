#!/bin/sh
# Image-time replacement for eternalos-state.sh on a dedicated one-shot bench image.
# Require this oneshot before both sysbridge and kiosk. Never run in a live session.
set -eu
test -f /run/eternalos/boot/eternalos/bench-mute
test ! -S /run/sysbridge.sock
test ! -d /run/showcase
src=/run/eternalos/storage/eternalos-showcase
test "$(realpath "$src")" = "$src"
test "$(cat "$src/approved")" = EternalOS
for d in data data/azahar storage home/kiosk var/lib/eternalos; do
    test "$(realpath "$src/$d")" = "$src/$d"
    test -d "$src/$d"
done
# Keep only a read-only handle to the original profile for the OCR check.
mkdir -m 700 /run/showcase-source /run/showcase
touch /run/showcase-source/settings.json
mount --bind /var/lib/eternalos/settings.json /run/showcase-source/settings.json
mount -o remount,bind,ro /run/showcase-source/settings.json
mount --bind "$src" /run/showcase
for d in data storage home/kiosk var/lib/eternalos; do
    mount --bind "/run/showcase/$d" "/$d"
done
mkdir -p /home/kiosk/.local/share/azahar-emu
mount --bind /data/azahar /home/kiosk/.local/share/azahar-emu
