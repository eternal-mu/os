#!/bin/bash
# Build the pinned Azahar (azahar/PIN) + our patches in Azahar's own build environment (the one its AppImage is made in, so the
# result runs against the AppImage's bundled libs). Output: $R/azahar-build/bin/Release/azahar (stripped copy: azahar.stripped).
#   azahar/build.sh [JOBS]    run through the build wrapper:  azahar/build.sh 6
set -euo pipefail
R=${R:-/mnt/build/eternalos}; HERE=$(cd "$(dirname "$0")" && pwd); SRC=$R/azahar-src; B=$R/azahar-build; J=${1:-6}
IMGNAME=$($HERE/image.sh)   # Azahar's environment + libqt6svg6-dev (azahar/Dockerfile), built on demand; IMGNAME overrides it
# 1. patches: tools/apply-patches.sh, in order and strict (one that does not apply stops the build). This is a private dev tree (mkpatch.sh reads it), so no
#    reset: a patch that reverses cleanly counts as applied. SKIP_PATCHES=1 builds a tree that already carries the whole series
#    (the one a patch is being developed in). The release builds (host/mac/build.sh) always start from the clean pin.
[ -n "${SKIP_PATCHES:-}" ] || APPLY_PATCHES_RESET=0 $HERE/../tools/apply-patches.sh $SRC $HERE/patches "$(sed -n 's/^commit=//p' $HERE/PIN)"
# 1b. ds-os overlay: our own source files, copied into the tree (the patches only hook them in)
cp -R $HERE/overlay/. $SRC/
# 2. build
mkdir -p $B $R/ccache
docker run --rm --user $(id -u):$(id -g) -e HOME=/tmp -e CCACHE_DIR=/ccache -v $SRC:/src -v $B:/build -v $R/ccache:/ccache \
  -v $HERE/container-build.sh:/container-build.sh:ro -w /build $IMGNAME /container-build.sh $J
ls -la $B/azahar.stripped
