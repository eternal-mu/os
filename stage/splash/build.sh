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
# The mode-switch overlay: the same motion.h in a wlr-layer-shell client (docs/ds-dsi-integration.md, 5).
read -ra wl_flags <<< "$(pkg-config --cflags --libs wayland-client)"
gen=$(mktemp -d); proto=$repo/stage/splash/wlr-layer-shell-unstable-v1.xml; xdg=$(pkg-config --variable=pkgdatadir wayland-protocols)/stable/xdg-shell/xdg-shell.xml
wayland-scanner client-header "$proto" "$gen/wlr-layer-shell-unstable-v1-client-protocol.h"
wayland-scanner private-code "$proto" "$gen/layer.c"; wayland-scanner private-code "$xdg" "$gen/xdg.c"
gcc -O2 -Wall -I"$gen" -I"$repo/stage/splash" -o "$out/usr/local/bin/eternalos-transition" "$repo/stage/splash/transition.c" "$gen/layer.c" "$gen/xdg.c" "${wl_flags[@]}"
find "${gen:?}" -mindepth 1 -delete; rmdir "$gen"
python3 "$repo/tools/screens_conf.py" "$toml" "$out"
python3 "$repo/tools/splash_render.py" "$toml" "$out"
