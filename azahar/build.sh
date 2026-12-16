#!/bin/bash
# Build Azahar 2127.1.1 + our patches in Azahar's own build environment (the one its AppImage is made in, so the
# result runs against the AppImage's bundled libs). Output: $R/azahar-build/bin/Release/azahar (stripped copy: azahar.stripped).
#   azahar/build.sh [JOBS]    run through the build wrapper:  azahar/build.sh 6
set -euo pipefail
R=${R:-/mnt/build/eternalos}; HERE=$(cd "$(dirname "$0")" && pwd); SRC=$R/azahar-src; B=$R/azahar-build; J=${1:-6}
# the build image: Azahar's environment + libqt6svg6-dev (azahar/Dockerfile), built on demand; IMGNAME overrides it
IMGNAME=${IMGNAME:-}
if [ -z "$IMGNAME" ]; then IMGNAME=eternalos/azahar-build:1; docker build -q -t $IMGNAME -f $HERE/Dockerfile $HERE >/dev/null; fi
# 1. patches (idempotent; applied in order)
for p in $HERE/patches/*.patch; do [ -f "$p" ] || continue
  if git -C $SRC apply --reverse --check "$p" 2>/dev/null; then echo "patch already applied: $(basename $p)"
  else git -C $SRC apply --index "$p" && echo "applied: $(basename $p)"; fi
done
# 1b. ds-os overlay: our own source files, copied into the tree (the patches only hook them in)
cp -R $HERE/overlay/. $SRC/
# 2. build
mkdir -p $B $R/ccache
docker run --rm --user $(id -u):$(id -g) -e HOME=/tmp -e CCACHE_DIR=/ccache -v $SRC:/src -v $B:/build -v $R/ccache:/ccache \
  -v $HERE/container-build.sh:/container-build.sh:ro -w /build $IMGNAME /container-build.sh $J
ls -la $B/azahar.stripped
