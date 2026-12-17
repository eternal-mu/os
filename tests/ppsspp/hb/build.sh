#!/bin/bash
# tests/ppsspp/hb/build.sh OUTDIR : builds savehb.c to OUTDIR/EBOOT.PBP with the open pspdev toolchain (docker). Output is test content only, never committed.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); OUT=${1:?outdir}; mkdir -p "$OUT"
cat > "$OUT/Makefile" <<'M'
TARGET = savehb
OBJS = savehb.o
BUILD_PRX = 1
PSP_FW_VERSION = 661
EXTRA_TARGETS = EBOOT.PBP
PSP_EBOOT_TITLE = EternalOS save test
PSPSDK = $(shell psp-config --pspsdk-path)
include $(PSPSDK)/lib/build.mak
M
cp "$HERE/savehb.c" "$OUT/"
docker run --rm -v "$OUT":/w -w /w --user "$(id -u):$(id -g)" ghcr.io/pspdev/pspdev:latest make
ls -la "$OUT/EBOOT.PBP"
