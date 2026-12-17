#!/bin/sh
# Builds eternalos-games-ds.nds and eternalos-games-dsi.nds with the pinned BlocksDS image (the same one settings-app/nds/build.sh uses).
#   gamescart/build.sh [out dir]      default: gamescart/out. Needs docker. No Nintendo files involved.
# Shares the settings applet's drawing code unchanged (settings-app/nds/source: gfx.c, assets_gen.h, theme.h, widgets.c, the melonDS transport), the
# shared codec (settings-app/shared/sbproto.*) and the guest half of the melonDS mailbox; it stages them next to its own sources.
set -eu
IMG=skylyrac/blocksds@sha256:4beb24adee65fcf352df5c9740ddab752b675fca36868508f325645e6509adb2
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/.." && pwd); OUT=${1:-$HERE/out}
S=$REPO/settings-app
W=$(mktemp -d "$HERE/.stage.XXXXXX")   # under the repo: the container only sees paths docker shares
trap 'find "${W:?}" -mindepth 1 -delete; rmdir "${W:?}"' EXIT
mkdir -p "$W/source" "$OUT"
cp "$HERE"/source/*.c "$HERE"/source/*.h "$W/source/"
for f in gfx.c gfx.h assets_gen.h theme.h widgets.c widgets.h transport_melonds.c transport_melonds.h; do cp "$S/nds/source/$f" "$W/source/"; done
for f in sbproto.c sbproto.h sbtransport.h palette.h; do cp "$S/shared/$f" "$W/source/"; done
cp "$REPO/melonds/eternalos/mailbox_guest.h" "$W/source/"
cp "$S/nds/icon.gif" "$HERE/Makefile" "$W/"
for v in ds dsi; do
  docker run --rm --user "$(id -u):$(id -g)" -v "$W:/work" -w /work "$IMG" sh -c "make clean >/dev/null 2>&1; make -j4 VARIANT=$v >/work/make-$v.log 2>&1 || { tail -30 /work/make-$v.log; exit 1; }"
  cp "$W/eternalos-games-$v.nds" "$OUT/"
done
ls -la "$OUT"/*.nds
