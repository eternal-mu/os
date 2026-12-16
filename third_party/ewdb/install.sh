#!/bin/bash
# Install a built ewdbd into a rootfs:   third_party/ewdb/install.sh ROOT ewdbd-<arch>
# ewdbd plus the ewdb-<tool> links the multi-call binary dispatches on.
set -euo pipefail
ROOT=${1:?root}; BIN=${2:?binary}
install -D -m755 "$BIN" "$ROOT/usr/local/bin/ewdbd"
for t in getprop logcat input screencap bugreportz; do ln -sf ewdbd "$ROOT/usr/local/bin/ewdb-$t"; done
