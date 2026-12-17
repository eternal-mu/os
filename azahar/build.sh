#!/bin/bash
# Build the pinned Azahar (azahar/PIN) + our patches in Azahar's own build environment (the one its AppImage is made in, so the
# result runs against the AppImage's bundled libs). Output: $R/azahar-build/bin/Release/azahar (stripped copy: azahar.stripped).
#   azahar/build.sh [JOBS]    run through the build wrapper:  azahar/build.sh 6
set -euo pipefail
R=${R:-/mnt/build/eternalos}; HERE=$(cd "$(dirname "$0")" && pwd); SRC=$R/azahar-src; B=$R/azahar-build; J=${1:-6}
IMGNAME=$($HERE/image.sh)   # Azahar's environment + libqt6svg6-dev (azahar/Dockerfile), built on demand; IMGNAME overrides it
# 0. one build per tree: the reset, patch, overlay and build below all use $SRC, so a second build must wait (the lock is held until this script exits)
mkdir -p $R; exec 9>$R/azahar-src.lock; flock 9
# 1. patches: tools/apply-patches.sh, in order and strict (one that does not apply stops the build). Every run starts from the clean pinned
#    tree (git reset --hard to azahar/PIN + git clean), so a stale or half-patched tree is never compiled (a build once went out with only
#    patch 0001 applied). SKIP_PATCHES=1 builds a private tree that already carries the series and is being edited (mkpatch.sh reads it): no reset.
[ -n "${SKIP_PATCHES:-}" ] || $HERE/../tools/apply-patches.sh $SRC $HERE/patches "$(sed -n 's/^commit=//p' $HERE/PIN)"
# 1b. ds-os overlay: our own source files, copied into the tree (the patches only hook them in)
cp -R $HERE/overlay/. $SRC/
# 2. build
mkdir -p $B $R/ccache
docker run --rm --user $(id -u):$(id -g) -e HOME=/tmp -e CCACHE_DIR=/ccache -v $SRC:/src -v $B:/build -v $R/ccache:/ccache \
  -v $HERE/container-build.sh:/container-build.sh:ro -w /build $IMGNAME /container-build.sh $J
ls -la $B/azahar.stripped
