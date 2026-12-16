#!/bin/bash
# Host test of the DS and DSi applets' UI against a real sysbridge (no melonDS, no BlocksDS): round-trips every store key through the UI,
# writes a PNG of each page in both modes and both themes.   tests/settings-app/nds/run.sh [shots dir]   (default: results/private/ds-dsi-applets)
set -euo pipefail
H=$(cd "$(dirname "$0")/../../.." && pwd); T=$(mktemp -d); S=$H/settings-app; N=$S/nds/source
SHOTS=${1:-$H/results/private/ds-dsi-applets}
BR=
cleanup() { [ -z "$BR" ] || kill "$BR" 2>/dev/null || true; find "${T:?}" -mindepth 1 -delete; rmdir "${T:?}"; }
trap cleanup EXIT
python3 "$H/tools/gen-pages.py" --check || { echo "FAIL generated pages are stale: run tools/gen-pages.py"; exit 1; }
${CC:-cc} -std=c99 -Wall -Wextra -Werror -D_POSIX_C_SOURCE=200809L -I"$S/shared" -I"$N" "$H/tests/settings-app/nds/host.c" "$N/ui.c" "$N/gfx.c" "$N/pages_ds_gen.c" "$N/widgets.c" \
    "$S/shared/model.c" "$S/shared/sbproto.c" -o "$T/host"
mkdir -p "$SHOTS"
for mode in ds dsi; do
    mkdir -p "$T/$mode"
    python3 "$H/tests/settings-app/nds/fake_bridge.py" "$T/$mode.sock" "$T/$mode" "$mode" > "$T/$mode.log" 2>&1 &
    BR=$!
    for _ in $(seq 50); do grep -q ready "$T/$mode.log" 2>/dev/null && break; sleep 0.1; done
    "$T/host" "$T/$mode.sock" "$mode" "$SHOTS"
    grep -q "^[a-z0-9]* " "$T/$mode/ran" || { echo "FAIL no mode.switch reached sysbridge ($mode)"; exit 1; }
    grep -q "^hb " "$T/$mode/ran" || { echo "FAIL the switch list has no 3DS apps ($mode)"; exit 1; }
    grep -q "^twilight" "$T/$mode/ran" || { echo "FAIL the TWiLight Menu++ row did not send mode.switch ($mode)"; exit 1; }
    grep -q "^return " "$T/$mode/ran" || { echo "FAIL Close did not send mode.return ($mode)"; exit 1; }
    kill "$BR"; BR=
done
if command -v magick >/dev/null; then
    for f in "$SHOTS"/*.ppm; do magick "$f" "${f%.ppm}.png" && rm "$f"; done
fi
echo "screenshots: $SHOTS"
