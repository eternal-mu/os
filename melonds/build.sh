#!/bin/bash
# Build the pinned melonDS (+ melonds/patches/*.patch) for arm64 in a colima container, like host/mac/build.sh does for Azahar.
#   melonds/build.sh [--jobs N]     output: $ETERNALOS_WORK/melonds-out/{melonDS,runtime-packages.txt,libs/}
# Source, ccache and the build tree stay under $ETERNALOS_WORK / docker volumes (outside the repo); `docker volume rm eternalos-melonds-build` frees the build tree.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); source "$HERE/../host/mac/env.sh"; W=$ETERNALOS_WORK
JOBS=$(sysctl -n hw.performancecpu 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || nproc)
while [ $# -gt 0 ]; do case $1 in --jobs) JOBS=$2; shift;; esac; shift; done
. "$HERE/PIN"
mkdir -p $W/melonds-out; S=$W/melonds-ctx; mkdir -p $S; find "${S:?}" -mindepth 1 -delete; cp -R "$HERE/patches" $S/patches
# ds-os sources the patches build on: ours, plus Azahar's portable overlay headers (shared, not edited) and the generated icon table
mkdir -p $S/eternalos/core; cp "$HERE"/eternalos/* $S/eternalos/; cp -R "$HERE/../azahar/overlay/src/core/eternalos" $S/eternalos/core/eternalos
cp "$HERE/../azahar/overlay/src/citra_qt/eternalos_overlay_icons.h" $S/eternalos/
"$HERE/fetch-rcheevos.sh" $S/eternalos/rcheevos # RetroAchievements client library (pinned in PIN, sha256-checked)
cp "$HERE/container-build.sh" "$HERE/../tools/apply-patches.sh" $S/
if command -v colima >/dev/null; then   # no colima (an arm64 Linux CI runner, docs/ci.md): docker is already the native engine
  colima status >/dev/null 2>&1 || colima start --vm-type vz --arch aarch64 --cpu "${COLIMA_CPU:-8}" --memory "${COLIMA_MEM:-12}" --disk "${COLIMA_DISK:-60}" --mount "$W:w"
  docker context use colima >/dev/null
fi
docker build -q -t eternalos-melonds-builder -f "$HERE/Dockerfile" "$HERE" >/dev/null
if [ ! -d $W/melonds-src/.git ]; then git init -q $W/melonds-src; git -C $W/melonds-src remote add origin "$repo"; fi
git -C $W/melonds-src cat-file -e "$commit" 2>/dev/null || git -C $W/melonds-src fetch -q --depth 1 origin "$commit"
git -C $W/melonds-src checkout -q -f "$commit"
MDVOL=${ETERNALOS_MELONDS_VOLUME:-eternalos-melonds-build}; docker volume create $MDVOL >/dev/null; docker volume create eternalos-ccache >/dev/null
docker run --rm -e CCACHE_DIR=/ccache -e MELONDS_PIN_COMMIT=$commit -v $W/melonds-src:/src -v $MDVOL:/build -v eternalos-ccache:/ccache -v $W/melonds-out:/out \
  -v $S:/ctx:ro -w /build eternalos-melonds-builder /ctx/container-build.sh $JOBS
