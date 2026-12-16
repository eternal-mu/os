#!/usr/bin/env bash
# Builds $HB/dl/twl/sd.img: a 512 MB FAT32 image holding the unpacked TWiLightMenu-DSi.7z (in $HB/dl/twl/x) plus optional extra .nds files into roms/nds.
# Usage: make-twilight-sd.sh [game.nds ...]   (private scratch; uses a throwaway debian container for mtools/dosfstools)
set -euo pipefail
HB="${HB:-$HOME/eternalos/work/hb-scratch}"; T="$HB/dl/twl"
[ -d "$T/x" ] || { echo "unpack TWiLightMenu-DSi.7z into $T/x first (7z x)"; exit 1; }
cp "$(dirname "$0")/twilight-settings.ini" "$T/settings.ini"
mkdir -p "$T/extra"; find "$T/extra" -mindepth 1 -delete
for g in "$@"; do cp "$g" "$T/extra/"; done
docker run --rm -v "$T:/w" debian:trixie-slim sh -c '
apt-get update -qq >/dev/null 2>&1 && apt-get install -y -qq dosfstools mtools >/dev/null 2>&1
rm -f /w/sd.img; truncate -s 512M /w/sd.img; mkfs.fat -F 32 -n TWLSD /w/sd.img >/dev/null
mcopy -s -i /w/sd.img /w/x/* ::/
for f in /w/extra/*.nds; do [ -f "$f" ] && mcopy -i /w/sd.img "$f" ::/roms/nds/; done
[ -f /w/settings.ini ] && mcopy -o -i /w/sd.img /w/settings.ini ::/_nds/TWiLightMenu/settings.ini
mdir -i /w/sd.img ::/roms/nds | tail -4'
