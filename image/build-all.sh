#!/bin/bash
# Everything for one arch, on the builder (tools/build-vm.sh image arm64 runs this): data (test), system, boot pieces, test disk.
#   ARCH=arm64 [STEPS="data system boot disk"] [AZAHAR_DIR=/work/azahar-$ARCH] [PRIVATE=/work/private]
set -euo pipefail; export PATH=$PATH:/usr/sbin:/sbin
export HERE=$(cd "$(dirname "$0")/.." && pwd) ARCH=${ARCH:-arm64} OUT=${OUT:-/work/out} T=${T:-/work/tmp} TMPDIR=${T:-/work/tmp}
export AZAHAR_DIR=${AZAHAR_DIR:-/work/azahar-$ARCH} PRIVATE=${PRIVATE:-/work/private}
STEPS=${STEPS:-"data system boot disk"}; mkdir -p "$OUT" "$T"
for s in $STEPS; do t0=$(date +%s); echo "== $s"
  case $s in
    data) [ -d "$PRIVATE" ] && "$HERE/image/build-data.sh" || echo "no $PRIVATE: no test data partition";;
    system) "$HERE/image/build-system.sh";;
    boot) for d in ${DEVICES:-qemu-arm64 rgds}; do [ -x "$HERE/devices/$d/boot/build.sh" ] && "$HERE/devices/$d/boot/build.sh"; done;;
    disk) "$HERE/image/assemble-disk.sh";;
  esac
  echo "== $s done in $(( $(date +%s) - t0 )) s"
done
