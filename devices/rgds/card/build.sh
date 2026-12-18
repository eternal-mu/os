#!/bin/bash
# Host driver: builds the builder image and runs the steps in it. Needs only Docker (colima on the Mac, docker/podman on Linux).
#   devices/rgds/card/build.sh [--no-nonfree] [steps...]      steps: fetch uboot kernel gpu wsi firmware sources assemble preflight (default: all, in this order)
#   devices/rgds/card/build.sh clean                          remove the build volume and out/rgds-card/{build,cache}
# VERSION=<x> sets the image version (default in lib.sh). Output: out/rgds-card/rgds-card-<version>.img.xz (+ .sha256, SOURCES.txt).
set -euo pipefail
HERE=$(cd "$(dirname "$0")/../../.." && pwd); IMG=eternalos-rgds-card; VOL=eternalos-rgds-card-build
RUNNER=${CONTAINER:-docker}
if [ "${1:-}" = clean ]; then
  $RUNNER volume rm -f $VOL >/dev/null 2>&1 || true
  [ -d "$HERE/out/rgds-card" ] && find "$HERE/out/rgds-card" -mindepth 1 -maxdepth 1 \( -name build -o -name cache -o -name ksrc \) -exec find {} -mindepth 1 -delete \;
  echo cleaned; exit 0
fi
NONFREE=1; if [ "${1:-}" = --no-nonfree ]; then NONFREE=0; shift; fi
STEPS=${*:-fetch uboot kernel gpu wsi firmware sources assemble preflight}
$RUNNER build -q -t $IMG -f "$HERE/devices/rgds/card/Dockerfile" "$HERE/devices/rgds/card" >/dev/null
for s in $STEPS; do
  echo "=== $s"; T0=$(date +%s); ARGS=""; [ "$s" = preflight ] && ARGS="/work/out/rgds-card/rgds-card-${VERSION:-0.1.0-beta1}.img"   # preflight checks the finished .img (it needs the file as an argument)
  nice $RUNNER run --rm -v "$HERE":/work -v $VOL:/build -e NONFREE=$NONFREE -e VERSION="${VERSION:-0.1.0-beta1}" -e RC_BUILD_BASE="${RC_BUILD_BASE:-100}" -e JOBS="${JOBS:-6}" -e WSI_BUILD_TYPE="${WSI_BUILD_TYPE:-Release}" ${XZ_THREADS:+-e XZ_THREADS="$XZ_THREADS"} \
    --cpus="${JOBS:-6}" $IMG bash "/work/devices/rgds/card/$s.sh" $ARGS
  echo "=== $s done in $(( $(date +%s) - T0 )) s"
done
