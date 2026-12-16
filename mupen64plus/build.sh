#!/bin/bash
# Build the N64 emulator (mupen64plus core + plugins + console frontend) for aarch64 in the retroarch builder container, cross-compiled on x86_64.
#   mupen64plus/build.sh [--jobs N]     output: $M64_WORK/out/{mupen64plus,lib/,plugins/,data/,runtime-packages.txt}   (default /mnt/build/eternalos-mupen64plus, else ~/.cache/eternalos/mupen64plus)
# Pins: mupen64plus/*.pin (core.pin comes from our lock, tools/sync-core-pins.py). Uses the image `retroarch/build.sh` builds (same Debian trixie arm64 libraries).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=${M64_WORK:-}; [ -n "$W" ] || { [ -w /mnt/build ] && W=/mnt/build/eternalos-mupen64plus || W=$HOME/.cache/eternalos/mupen64plus; }
JOBS=$(nproc)
while [ $# -gt 0 ]; do case $1 in --jobs) JOBS=$2; shift;; esac; shift; done
IMG=eternalos-retroarch-builder
mkdir -p "$W/src" "$W/out" "$W/ctx"
for p in "$HERE"/*.pin; do
  n=$(basename "$p" .pin); d="$W/src/$n"
  ( . "$p"
    [ -d "$d/.git" ] || { mkdir -p "$d"; git init -q "$d"; git -C "$d" remote add origin "$repo"; }
    git -C "$d" cat-file -e "$commit^{commit}" 2>/dev/null || git -C "$d" fetch -q --depth 1 origin "$commit"
    git -C "$d" checkout -q -f "$commit" )
done
cp "$HERE/container-build.sh" "$W/ctx/"
docker image inspect $IMG >/dev/null 2>&1 || docker build -q -t $IMG -f "$HERE/../retroarch/Dockerfile" "$HERE/../retroarch" >/dev/null
docker volume create eternalos-retroarch-ccache >/dev/null
docker run --rm -e CCACHE_DIR=/ccache -v "$W/src:/src" -v "$W/out:/out" -v eternalos-retroarch-ccache:/ccache -v "$W/ctx:/ctx:ro" -w /src $IMG /ctx/container-build.sh "$JOBS"
