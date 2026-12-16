#!/bin/sh
# Builds eternalos-spike.nds with the pinned BlocksDS image. No Nintendo files involved.
set -eu
IMG=skylyrac/blocksds@sha256:4beb24adee65fcf352df5c9740ddab752b675fca36868508f325645e6509adb2
cd "$(dirname "$0")"
docker run --rm -v "$PWD:/work" -w /work "$IMG" make -j4 NDSTOOL_ARGS="-uc 3 -u 00030004 -a 00000138 -p 01"
