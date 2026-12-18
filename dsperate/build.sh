#!/bin/bash
# Build the pinned DSperate (dsperate/PIN) for aarch64 in a container (cross-compiled on the x86 builder, native on an arm64 one: the toolchain file is the same).
#   dsperate/build.sh [--jobs N]     output: $DSP_WORK/out/{dsperate,runtime-packages.txt}   (DSP_WORK default: <repo>/build/dsperate; DSP_SRC: an existing checkout at the pinned commit to use instead of cloning)
# Device-gated: only an image for a device whose device.json `capabilities` lists `dsperate-dsi` installs this output (tools/home_gate.py, image/build-system.sh);
# the RG DS lists it, every other device has no DSperate. Not shipped for beta.1. GPL-3.0-or-later: licences/components.toml, licences/source-pins.toml.
# No patches: the binary is upstream's own at the pin; our supervisor shim (modes/common/dsperateshim.py) speaks its OSPERATE contract from the outside.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); . "$HERE/PIN"
W=${DSP_WORK:-$HERE/../build/dsperate}; JOBS=$(nproc)
while [ $# -gt 0 ]; do case $1 in --jobs) JOBS=$2; shift;; esac; shift; done
CT=${CONTAINER:-$(command -v docker || command -v podman)}
mkdir -p "$W/out" "$W/build"; W=$(cd "$W" && pwd)
exec 9>"$W/build.lock"; flock 9
SRC=${DSP_SRC:-$W/src}
if [ ! -d "$SRC/.git" ]; then git clone -q "$repo" "$SRC" && git -C "$SRC" checkout -q "$commit"; fi
[ "$(git -C "$SRC" rev-parse HEAD)" = "$commit" ] || { echo "dsperate: $SRC is not at the pinned commit $commit" >&2; exit 1; }
UNS=(); case "$CT" in */podman) UNS=(--userns=keep-id);; esac
img=$("$CT" build -q -f "$HERE/Dockerfile" "$HERE")
"$CT" run --rm "${UNS[@]}" --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$SRC":/src:ro -v "$W/build":/build -v "$W/out":/out \
  -v "$HERE/container-build.sh":/container-build.sh:ro -w /build "$img" /container-build.sh "$JOBS"
