#!/bin/bash
# runs INSIDE the melonds builder container: /src (bind), /build (volume), /out (bind), /ctx/patches.
set -euo pipefail
J=${1:-8}
# ds-os new files first (the patches only reference them)
mkdir -p /src/src/frontend/qt_sdl/eternalos && cp -R /ctx/eternalos/. /src/src/frontend/qt_sdl/eternalos/
for p in /ctx/patches/*.patch; do [ -f "$p" ] || continue
  if git -C /src apply --reverse --check "$p" 2>/dev/null; then echo "patch already applied: $(basename $p)"
  else git -C /src apply "$p" && echo "applied: $(basename $p)"; fi
done
cd /build
[ -f build.ninja ] || cmake /src -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ \
    -DCMAKE_C_COMPILER_LAUNCHER=ccache -DCMAKE_CXX_COMPILER_LAUNCHER=ccache -DCMAKE_LINKER_TYPE=LLD \
    -DUSE_QT6=ON -DENABLE_LTO_RELEASE=OFF -DENABLE_LTO=OFF
ninja -j"$J"
mkdir -p /out; strip -s -o /out/melonDS $(find . -name melonDS -type f -perm -u+x | head -1)
ldd /out/melonDS | awk '/=>/ {print $3}' | grep -v '^$' | xargs -r -n1 realpath | xargs -r dpkg -S 2>/dev/null | cut -d: -f1 | sort -u > /out/runtime-packages.txt
ls -la /out/melonDS; wc -l /out/runtime-packages.txt
