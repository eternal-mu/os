#!/bin/bash
# Debian trixie build host, same architecture and wlroots ABI as the image.
set -euo pipefail
toml=$1; out=$2; repo=$(cd "$(dirname "$0")/../.." && pwd)
mkdir -p "$out/usr/local/bin" "$out/usr/local/lib"
read -ra drm_flags <<< "$(pkg-config --cflags --libs libdrm)"
read -ra scene_flags <<< "$(pkg-config --cflags --libs libdrm wlroots-0.18 wayland-server)"
gcc -O2 -Wall -o "$out/usr/local/bin/eternalos-splash" "$repo/stage/splash/eternalos-splash.c" "${drm_flags[@]}"
gcc -O2 -Wall -shared -fPIC -o "$out/usr/local/lib/eternalos-splash.so" "$repo/stage/splash/overlay.c" \
    "${scene_flags[@]}"
python3 "$repo/tools/screens_conf.py" "$toml" "$out"
python3 "$repo/tools/splash_render.py" "$toml" "$out"
