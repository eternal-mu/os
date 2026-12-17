#!/usr/bin/env bash
# tests/other/guest/build.sh [OUT_DIR]: build the test title saveprobe.rpx and saveprobe.wuhb with devkitPPC and wut (docker image devkitpro/devkitppc).
# Output goes to OUT_DIR (default /tmp/saveprobe-out), never into the repo: a built title is not committed.
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
out=${1:-/tmp/saveprobe-out}
mkdir -p "$out"
docker run --rm --user "$(id -u):$(id -g)" -v "$here":/src:ro -v "$out":/out devkitpro/devkitppc bash -c '
  set -e
  export PATH=$PATH:/opt/devkitpro/devkitPPC/bin:/opt/devkitpro/tools/bin
  powerpc-eabi-gcc -O2 -Wall -mcpu=750 -meabi -mhard-float -D__OTHER__ -D__WUT__ -I/opt/devkitpro/wut/include /src/saveprobe.c \
    -specs=/opt/devkitpro/wut/share/wut.specs -L/opt/devkitpro/wut/lib -lwut -o /out/saveprobe.elf
  elf2rpl /out/saveprobe.elf /out/saveprobe.rpx
  wuhbtool /out/saveprobe.rpx /out/saveprobe.wuhb --name="Save Probe" --short-name="Save Probe" --author="EternalOS"
'
ls -l "$out"/saveprobe.rpx "$out"/saveprobe.wuhb
