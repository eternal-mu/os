#!/bin/bash
# Build the pinned PPSSPP (ppsspp/PIN) + our hooks for the host's own arch (arm64 on the arm64 builder, amd64 on x86).
#   ppsspp/build.sh [--jobs N]     output: $PSP_WORK/out/{PPSSPPSDL,PPSSPPHeadless,assets/,runtime-packages.txt}   (PSP_WORK default: <repo>/build/ppsspp; PSP_CCACHE: ccache dir, default $PSP_WORK/ccache)
# Device-gated: only an image for a device that lists `psp-home` installs this output (docs/spikes/psp-home.md, tools/home_gate.py); a device file that lists `psp-home` (the RG DS and the Deck) gets it.
# Our own files (ppsspp/eternalos/) are copied into UI/eternalos/ and ppsspp/patches/*.patch hook them in, strict and in order (tools/apply-patches.sh, from the clean pinned tree).
# No Sony file is fetched or shipped: the firmware is the user's own updater (modes/common/psphome.py).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); . "$HERE/PIN"
W=${PSP_WORK:-$HERE/../build/ppsspp}; JOBS=$(nproc)
while [ $# -gt 0 ]; do case $1 in --jobs) JOBS=$2; shift;; esac; shift; done
CT=${CONTAINER:-$(command -v docker || command -v podman)}
CC=${PSP_CCACHE:-$W/ccache}   # CI points this at the directory actions/cache saves (ci/github/parts.yml)
mkdir -p "$W/out" "$W/build" "$CC"; W=$(cd "$W" && pwd); CC=$(cd "$CC" && pwd)
exec 9>"$W/build.lock"; flock 9
if [ ! -d "$W/src/.git" ]; then
  git clone -q --depth 1 --branch "$tag" --recurse-submodules --shallow-submodules -j"$JOBS" "$repo" "$W/src"
fi
[ "$(git -C "$W/src" rev-parse HEAD)" = "$commit" ] || { echo "ppsspp: $W/src is not at the pinned commit $commit" >&2; exit 1; }
APPLY_PATCHES_BEFORE='mkdir -p UI/eternalos && cp -R '"$HERE"'/eternalos/. UI/eternalos/' "$HERE/../tools/apply-patches.sh" "$W/src" "$HERE/patches" "$commit"
UNS=(); case "$CT" in */podman) UNS=(--userns=keep-id);; esac   # rootless podman: keep our uid inside, so the bind mounts stay ours
img=$("$CT" build -q -f "$HERE/Dockerfile" "$HERE")
"$CT" run --rm ${UNS[@]+"${UNS[@]}"} --user "$(id -u):$(id -g)" -e HOME=/tmp -e CCACHE_DIR=/ccache -v "$W/src":/src -v "$W/build":/build -v "$W/out":/out -v "$CC":/ccache \
  -v "$HERE/container-build.sh":/container-build.sh:ro -w /build "$img" /container-build.sh "$JOBS"
