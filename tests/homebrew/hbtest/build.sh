#!/bin/bash
# Build hbtest.3dsx from main.c in the 3DS SDK image (devkitARM + libctru, built from settings-app/3ds/Dockerfile; image eternalos-3ds-sdk).
#   tests/homebrew/hbtest/build.sh OUT.3dsx [SRC_DIR]     SRC_DIR holds the main.c to build (default: this one; tests/homebrew/lptest is the local-play proof's)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); OUT=$(readlink -f "$1"); SRC=$(readlink -f "${2:-$HERE}"); T=$(mktemp -d); trap 'find "${T:?}" -mindepth 1 -delete; rmdir "$T"' EXIT
cp "$SRC/main.c" "$T/main.c"
docker run --rm --user "$(id -u):$(id -g)" -v "$T:/w" -w /w "${SDK_IMAGE:-eternalos-3ds-sdk:latest}" bash -c '
  export DEVKITPRO=/opt/devkitpro DEVKITARM=/opt/devkitpro/devkitARM
  $DEVKITARM/bin/arm-none-eabi-gcc -O2 -march=armv6k -mtune=mpcore -mfloat-abi=hard -mtp=soft -I$DEVKITPRO/libctru/include \
     -specs=3dsx.specs main.c -L$DEVKITPRO/libctru/lib -lctru -lm -o hbtest.elf && $DEVKITPRO/tools/bin/3dsxtool hbtest.elf hbtest.3dsx'
cp "$T/hbtest.3dsx" "$OUT"
