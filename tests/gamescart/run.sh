#!/bin/bash
# Tests of the EternalOS Games cart's portable code (no melonDS, no BlocksDS): the list model and screens against a scripted sysbridge, then the same
# screens against a REAL sysbridge over its socket on a card of synthetic games (screenshots: results/private/games-cart, never committed).
#   tests/gamescart/run.sh [shots dir]
set -euo pipefail
H=$(cd "$(dirname "$0")/../.." && pwd); T=$(mktemp -d); S=$H/settings-app; N=$S/nds/source; G=$H/gamescart/source
SHOTS=${1:-$H/results/private/games-cart}
BR=
cleanup() { [ -z "$BR" ] || kill "$BR" 2>/dev/null || true; find "${T:?}" -mindepth 1 -delete; rmdir "${T:?}"; }
trap cleanup EXIT
CF="-std=c99 -Wall -Wextra -Werror -D_POSIX_C_SOURCE=200809L -I$S/shared -I$N -I$G -I$H/tests/gamescart"
SRC="$G/gmodel.c $G/cart.c $N/gfx.c $N/widgets.c $S/shared/sbproto.c"
${CC:-cc} $CF "$H/tests/gamescart/gmodel_test.c" $SRC -Wl,--wrap=gfx_rring,--wrap=gfx_clip -o "$T/model"
"$T/model"
${CC:-cc} $CF "$H/tests/gamescart/host.c" $SRC -o "$T/host"
mkdir -p "$SHOTS"
for mode in ds dsi; do
  for kind in full empty many; do
    d=$T/$mode-$kind; mkdir -p "$d"
    python3 "$H/tests/gamescart/fake_bridge.py" "$d.sock" "$d" "$kind" > "$d.log" 2>&1 &
    BR=$!
    for _ in $(seq 100); do grep -q ready "$d.log" 2>/dev/null && break; sleep 0.1; done
    grep -q ready "$d.log" || { echo "FAIL bridge did not start ($mode $kind)"; cat "$d.log"; exit 1; }
    "$T/host" "$d.sock" "$mode" "$kind" "$SHOTS"
    kill "$BR"; BR=
    if [ "$kind" = full ]; then
      # the launch went through mode.switch with the right mode, a path inside games/ and this cart's origin
      grep -Eq "^$mode games/ds/g[0-9]+\.nds ${mode}cart$" "$d/ran" || { echo "FAIL no mode.switch {game, origin} reached sysbridge ($mode)"; cat "$d/ran" || true; exit 1; }
    fi
  done
done
if command -v magick >/dev/null; then
    for f in "$SHOTS"/*.ppm; do magick "$f" "${f%.ppm}.png" && rm "$f"; done
fi
echo "screenshots: $SHOTS"
