#!/bin/bash
# runs INSIDE the ppsspp builder container: /src (bind, already patched), /build (bind), /out (bind). The SDL frontend (PPSSPPSDL, the one the home runs) and
# PPSSPPHeadless (our firmware-install test hook), stripped, plus the assets folder PPSSPP reads next to its binary.
set -euo pipefail
J=${1:-8}
git config --global --add safe.directory /src   # a bind mount owned by another uid (Docker on macOS): without it git-version.cmake fails and the build stops at STRIP
cd /build
[ -f build.ninja ] || cmake /src -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER_LAUNCHER=ccache -DCMAKE_CXX_COMPILER_LAUNCHER=ccache \
    -DUSING_QT_UI=OFF -DUSE_WAYLAND_WSI=ON -DUNITTEST=OFF -DHEADLESS=ON -DUSE_DISCORD=OFF -DUSE_MINIUPNPC=OFF
ninja -j"$J" PPSSPPSDL PPSSPPHeadless
mkdir -p /out/assets
for b in PPSSPPSDL PPSSPPHeadless; do strip -s -o /out/$b "$(find . -maxdepth 1 -name $b -type f | head -1)"; done
cp -R /build/assets/. /out/assets/
ldd /out/PPSSPPSDL | awk '/=>/ {print $3}' | grep -v '^$' | xargs -r -n1 realpath | xargs -r dpkg -S 2>/dev/null | cut -d: -f1 | sort -u > /out/runtime-packages.txt
ls -la /out/PPSSPPSDL /out/PPSSPPHeadless; wc -l /out/runtime-packages.txt
