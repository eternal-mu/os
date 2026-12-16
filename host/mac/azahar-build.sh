#!/bin/bash
# runs INSIDE the Dockerfile.azahar container. /src = azahar source (bind), /build = build dir (docker volume), /out = output dir (bind),
# /patches = azahar/patches (ro), /overlay = azahar/overlay (ro). Applies our patches idempotently, builds, strips, and lists the runtime apt packages the binary needs.
set -euo pipefail
J=${1:-8}
for p in /patches/*.patch; do [ -f "$p" ] || continue
  if git -C /src apply --reverse --check "$p" 2>/dev/null; then echo "patch already applied: $(basename $p)"
  else git -C /src apply "$p" && echo "applied: $(basename $p)"; fi
done
# ds-os overlay: our own source files (azahar/overlay/**) are copied into the tree; the patches only hook them in
[ -d /overlay ] && cp -R /overlay/. /src/
cd /build
[ -f build.ninja ] || cmake /src -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ \
    -DCMAKE_C_COMPILER_LAUNCHER=ccache -DCMAKE_CXX_COMPILER_LAUNCHER=ccache -DCMAKE_LINKER_TYPE=LLD \
    -DENABLE_TESTS=OFF -DENABLE_ROOM_STANDALONE=OFF -DENABLE_ROOM=OFF -DUSE_DISCORD_PRESENCE=OFF -DENABLE_DISCORD_RPC=OFF \
    -DENABLE_QT_UPDATE_CHECKER=OFF -DENABLE_QT_TRANSLATION=OFF -DENABLE_WEB_SERVICE=OFF \
    -DCITRA_USE_PRECOMPILED_HEADERS=OFF -DCITRA_WARNINGS_AS_ERRORS=OFF -DENABLE_LTO=OFF
ninja -j"$J" azahar
mkdir -p /out
strip -s -o /out/azahar bin/Release/azahar
# runtime deps: every shared lib the binary links, mapped to its Debian package (installed into the guest rootfs)
ldd /out/azahar | awk '/=>/ {print $3}' | grep -v '^$' | xargs -r -n1 realpath | xargs -r dpkg -S 2>/dev/null | cut -d: -f1 | sort -u > /out/runtime-packages.txt
ls -la /out/azahar; wc -l /out/runtime-packages.txt
