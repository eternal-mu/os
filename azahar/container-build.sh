#!/bin/bash
# runs inside azahar-build-environment: /src = azahar source, /build = build dir
set -euo pipefail
cd /build
[ -f build.ninja ] || cmake /src -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ \
    -DCMAKE_C_COMPILER_LAUNCHER=ccache -DCMAKE_CXX_COMPILER_LAUNCHER=ccache -DENABLE_TESTS=OFF -DENABLE_ROOM_STANDALONE=OFF \
    -DUSE_DISCORD_PRESENCE=OFF -DENABLE_QT_UPDATE_CHECKER=OFF
# the AppImage's libs sit next to the binary: same runpath as the shipped azahar
cmake . -DCMAKE_EXE_LINKER_FLAGS= -DCMAKE_BUILD_RPATH='$ORIGIN/../lib' >/dev/null
ninja -j"${1:-6}" azahar
strip -s -o azahar.stripped bin/Release/azahar
