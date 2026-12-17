#!/bin/bash
# Build the pinned melonDS (+ patches) for the host's own arch in docker, on a Linux machine (dev and tests: the shipped build is build.sh on the Mac).
#   melonds/build-linux.sh [--jobs N]     output: $ETERNALOS_LINUX_WORK/out/melonDS (default work dir ~/.cache/eternalos/melonds-linux)
# ETERNALOS_MELONDS_LINUX_BUILD: the build tree, a docker volume name (default eternalos-melonds-linux-build) or an absolute path (a bind mount, e.g. on /mnt/build when / is short of space)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); . "$HERE/PIN"
W=${ETERNALOS_LINUX_WORK:-$HOME/.cache/eternalos/melonds-linux}; JOBS=$(nproc)
while [ $# -gt 0 ]; do case $1 in --jobs) JOBS=$2; shift;; esac; shift; done
S=$W/ctx; mkdir -p "$W/out" "$S"; find "${S:?}" -mindepth 1 -delete
cp -R "$HERE/patches" $S/patches; mkdir -p $S/eternalos/core; cp "$HERE"/eternalos/* $S/eternalos/
cp -R "$HERE/../azahar/overlay/src/core/eternalos" $S/eternalos/core/eternalos; cp "$HERE/../azahar/overlay/src/citra_qt/eternalos_overlay_icons.h" $S/eternalos/
"$HERE/fetch-rcheevos.sh" $S/eternalos/rcheevos; cp "$HERE/container-build.sh" "$HERE/../tools/apply-patches.sh" $S/
docker build -q -t eternalos-melonds-builder-linux -f "$HERE/Dockerfile" "$HERE" >/dev/null
if [ ! -d $W/src/.git ]; then git init -q $W/src; git -C $W/src remote add origin "$repo"; fi
git -C $W/src cat-file -e "$commit" 2>/dev/null || git -C $W/src fetch -q --depth 1 origin "$commit"
# the container runs as root and leaves root-owned files in the tree: reset it there, then check out as ourselves
docker run --rm -v $W/src:/src eternalos-melonds-builder-linux sh -c 'git config --global --add safe.directory /src; git -C /src reset -q --hard; git -C /src clean -fdxq'
git -C $W/src checkout -q -f "$commit"
BV=${ETERNALOS_MELONDS_LINUX_BUILD:-eternalos-melonds-linux-build}
case $BV in /*) mkdir -p "$BV";; *) docker volume create "$BV" >/dev/null;; esac
docker run --rm -e MELONDS_PIN_COMMIT=$commit -v $W/src:/src -v "$BV":/build -v $W/out:/out -v $S:/ctx:ro -w /build eternalos-melonds-builder-linux /ctx/container-build.sh "$JOBS"
