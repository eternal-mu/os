#!/bin/bash
# Build eternalos-splash and render the splash assets for one device. Runs in a container that has gcc, libdrm-dev, librsvg2-bin and
# python3-pil (host/mac/Dockerfile.tools; Linux: any such Debian).   build.sh <favicon.svg> <devices/X.screens.toml> <out root> <repo>
set -euo pipefail
svg=$1; toml=$2; out=$3; repo=$4
mkdir -p "$out/usr/local/bin"
gcc -O2 -Wall -o "$out/usr/local/bin/eternalos-splash" "$repo/stage/splash/eternalos-splash.c" $(pkg-config --cflags --libs libdrm)
python3 "$repo/tools/splash_render.py" "$svg" "$toml" "$out"
