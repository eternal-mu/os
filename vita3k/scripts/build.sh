#!/bin/bash
# Incremental build inside the container. Output: $V3K_HOME/bld.log (last line: done=<exit>)
. "$(dirname "$0")/common.sh"
podman run --rm --userns=keep-id -v "$V3K_HOME":/w:Z -w /w/src/v3k-src -e HOME=/tmp localhost/v3k-build bash -c '
[ -d build/linux-ninja-clang ] || cmake --preset linux-ninja-clang -DCMAKE_BUILD_TYPE=Release -DUSE_DISCORD_RICH_PRESENCE=OFF -DVITA3K_USE_SYSTEM_SDL=ON > /w/cfg.log 2>&1
cmake --build build/linux-ninja-clang --config Release -j8 > /w/bld.log 2>&1; echo done=$? >> /w/bld.log'
tail -1 "$V3K_HOME/bld.log"
