#!/bin/bash
# Install the Connect manage app (the page the device serves at http://eternalos.local:8731/, docs/connect-wifi.md) into an image root:
#   image/install-connect.sh <bundle dir> <image root>   ->   <image root>/usr/share/eternalos/connect/
# The bundle is built from the eternal.mu Connect sources (site repo web sources, `node scripts/build-device-app.mjs --out <repo>/connect`).
# usbbridge/wifi.py serves that directory read-only: plain files only (it refuses symlinks), `index.html` at `/`.
set -euo pipefail
SRC=${1:?usage: install-connect.sh <bundle dir> <image root>}
ROOT=${2:?usage: install-connect.sh <bundle dir> <image root>}
DEST="$ROOT/usr/share/eternalos/connect"
[ -f "$SRC/index.html" ] || { echo "install-connect: $SRC has no index.html" >&2; exit 1; }
if find "$SRC" -type l | grep -q .; then echo "install-connect: $SRC holds a symlink; the device server refuses those" >&2; exit 1; fi
mkdir -p "$DEST"
find "${DEST:?}" -mindepth 1 -delete   # a smaller bundle must not leave the old files behind
(cd "$SRC" && find . -type d -exec install -d -m 755 "$DEST/{}" \;)
(cd "$SRC" && find . -type f -exec install -m 644 {} "$DEST/{}" \;)
echo "install-connect: $(find "$DEST" -type f | wc -l) files in /usr/share/eternalos/connect"
