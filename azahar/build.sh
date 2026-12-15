#!/bin/bash
# Build Azahar 2127.1.1 + our patches in Azahar's own build environment (the one its AppImage is made in, so the
# result runs against the AppImage's bundled libs). Output: $R/azahar-build/bin/Release/azahar (stripped copy: azahar.stripped).
#   azahar/build.sh [JOBS]    run through the build wrapper:  azahar/build.sh 6
set -euo pipefail
R=${R:-/mnt/build/eternalos}; HERE=$(cd "$(dirname "$0")" && pwd); SRC=$R/azahar-src; B=$R/azahar-build; J=${1:-6}
IMGNAME=opensauce04/azahar-build-environment:latest
# 1. patches (idempotent; applied in order)
for p in $HERE/patches/*.patch; do [ -f "$p" ] || continue
  if git -C $SRC apply --reverse --check "$p" 2>/dev/null; then echo "patch already applied: $(basename $p)"
  else git -C $SRC apply --index "$p" && echo "applied: $(basename $p)"; fi
done
# 2. build
mkdir -p $B $R/ccache
docker run --rm --user $(id -u):$(id -g) -e HOME=/tmp -e CCACHE_DIR=/ccache -v $SRC:/src -v $B:/build -v $R/ccache:/ccache -w /build $IMGNAME bash -ec "
  [ -f build.ninja ] || cmake /src -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ \
      -DCMAKE_C_COMPILER_LAUNCHER=ccache -DCMAKE_CXX_COMPILER_LAUNCHER=ccache -DENABLE_TESTS=OFF -DENABLE_ROOM_STANDALONE=OFF \
      -DUSE_DISCORD_PRESENCE=OFF -DENABLE_QT_UPDATE_CHECKER=OFF
  ninja -j$J azahar
  strip -s -o azahar.stripped bin/Release/azahar"
ls -la $B/azahar.stripped
