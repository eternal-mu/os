#!/bin/sh
# Builds eternalos-settings-ds.nds and eternalos-settings-dsi.nds (+ -selftest variants for the VM test) with the pinned BlocksDS image.
#   settings-app/nds/build.sh [out dir]      default: settings-app/nds/out. Needs docker. No Nintendo files involved.
# The shared page engine (settings-app/shared: model.c, sbproto.c ...) is staged unchanged next to the DS sources, along with the
# generated pages and the guest half of the melonDS mailbox; the 3DS-only parts (applet.c, draw.c) are not used.
set -eu
IMG=skylyrac/blocksds@sha256:4beb24adee65fcf352df5c9740ddab752b675fca36868508f325645e6509adb2
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../.." && pwd); OUT=${1:-$HERE/out}
python3 "$REPO/tools/gen-pages.py" --check || python3 "$REPO/tools/gen-pages.py"
W=$(mktemp -d "$HERE/.stage.XXXXXX")   # under the repo: the container only sees paths docker shares
trap 'find "${W:?}" -mindepth 1 -delete; rmdir "${W:?}"' EXIT
mkdir -p "$W/source" "$OUT"
cp "$HERE"/source/*.c "$HERE"/source/*.h "$W/source/"
for f in model.c model.h pagemodel.h sbproto.c sbproto.h sbtransport.h palette.h; do cp "$REPO/settings-app/shared/$f" "$W/source/"; done
cp "$REPO/melonds/eternalos/mailbox_guest.h" "$W/source/"
cp "$HERE/icon.gif" "$HERE/Makefile" "$W/"
for v in ds dsi; do
  for st in 0 1; do
    docker run --rm --user "$(id -u):$(id -g)" -v "$W:/work" -w /work "$IMG" sh -c "make clean >/dev/null 2>&1; make -j4 VARIANT=$v SELFTEST=$st >/work/make-$v-$st.log 2>&1 || { tail -30 /work/make-$v-$st.log; exit 1; }"
    [ "$st" = 1 ] && n=eternalos-settings-$v-selftest || n=eternalos-settings-$v
    cp "$W/$n.nds" "$OUT/"
  done
done
ls -la "$OUT"/*.nds
