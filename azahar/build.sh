#!/bin/bash
# Build the pinned Azahar (azahar/PIN) + our patches in Azahar's own build environment (the one its AppImage is made in, so the
# result runs against the AppImage's bundled libs). Output: $R/azahar-build/bin/Release/azahar (stripped copy: azahar.stripped).
#   azahar/build.sh [JOBS]    run through the build wrapper:  azahar/build.sh 6
set -euo pipefail
R=${R:-/mnt/build/eternalos}; HERE=$(cd "$(dirname "$0")" && pwd); SRC=$R/azahar-src; B=$R/azahar-build; J=${1:-6}
IMGNAME=$($HERE/image.sh)   # Azahar's environment + libqt6svg6-dev (azahar/Dockerfile), built on demand; IMGNAME overrides it
# 1. patches (applied in order; a patch counts as applied when it reverses cleanly, which only holds for the newest of overlapping ones:
#    SKIP_PATCHES=1 builds a tree that already carries the whole series, e.g. a private copy a patch is being developed in)
for p in $HERE/patches/*.patch; do [ -f "$p" ] && [ -z "${SKIP_PATCHES:-}" ] || continue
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
