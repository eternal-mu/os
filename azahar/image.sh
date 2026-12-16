#!/bin/bash
# Prints the name of the build image (Azahar's build environment + libqt6svg6-dev, azahar/Dockerfile), building it if it is not there.
# IMGNAME overrides it (and skips the build). Used by azahar/build.sh and firstboot/build.sh.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
if [ -n "${IMGNAME:-}" ]; then echo "$IMGNAME"; exit; fi
docker build -q -t eternalos/azahar-build:1 -f "$HERE/Dockerfile" "$HERE" >/dev/null
echo eternalos/azahar-build:1
