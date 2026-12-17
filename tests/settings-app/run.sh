#!/bin/bash
# Host-built tests for the settings app's portable code: codec, page model (against a fake sysbridge), generated pages up to date, palette contrast, list layout and focus clearance, launcher-label rendering, and a render of every page of the 3DS applet.   tests/settings-app/run.sh [shots dir]
set -euo pipefail
H=$(cd "$(dirname "$0")/../.." && pwd); T=$(mktemp -d); S=$H/settings-app/shared; BR=
trap '[ -z "$BR" ] || kill "$BR" 2>/dev/null || true; find "${T:?}" -mindepth 1 -delete; rmdir "${T:?}"' EXIT
python3 "$H/tools/gen-pages.py" --check || { echo "FAIL pages_gen.c is stale: run tools/gen-pages.py"; exit 1; }
CF="-std=c99 -Wall -Wextra -Werror -I$S"
${CC:-cc} $CF "$H/tests/settings-app/sbproto_test.c" "$S/sbproto.c" -o "$T/a"
"$T/a"
# the model test also drives the Other row, which only a device that lists other-home has (the committed pages_gen.c is the RG DS build: no such row)
python3 "$H/tools/gen-pages.py" --with-gated "$T/pages_other.c"
${CC:-cc} $CF "$H/tests/settings-app/model_test.c" "$S/applet.c" "$S/draw.c" "$S/model.c" "$S/sbproto.c" "$T/pages_other.c" -o "$T/b"
"$T/b"
${CC:-cc} $CF "$H/tests/settings-app/slider_test.c" "$S/applet.c" "$S/model.c" "$S/sbproto.c" -o "$T/c"
"$T/c"
${CC:-cc} $CF "$H/tests/settings-app/noservice_test.c" "$S/applet.c" "$S/draw.c" "$S/model.c" "$S/sbproto.c" "$S/pages_gen.c" -o "$T/d"
"$T/d"
${CC:-cc} $CF "$H/tests/settings-app/palette_test.c" -lm -o "$T/e"
"$T/e"
${CC:-cc} $CF "$H/tests/settings-app/layout_test.c" "$S/applet.c" "$S/draw.c" "$S/model.c" "$S/sbproto.c" "$S/pages_gen.c" -o "$T/f"
"$T/f"
# Render every page, row and choice of the 3DS applet in both themes against a real sysbridge (PNG per state under SHOTS; default results/private/settings-app).
SHOTS=${1:-$H/results/private/settings-app}
mkdir -p "$SHOTS"
python3 "$H/tests/settings-app/shots.py" atlas "$H/settings-app/3ds/assets/atlas.png" "$T/atlas.rgba"
${CC:-cc} -std=c99 -Wall -Wextra -Werror -D_POSIX_C_SOURCE=200809L -I"$S" -I"$H/tests/settings-app" "$H/tests/settings-app/render3ds.c" "$S/applet.c" "$S/draw.c" "$S/model.c" "$S/sbproto.c" "$S/pages_gen.c" -o "$T/r"
mkdir -p "$T/br"
python3 "$H/tests/settings-app/nds/fake_bridge.py" "$T/s.sock" "$T/br" 3ds > "$T/br.log" 2>&1 &
BR=$!
for _ in $(seq 50); do grep -q ready "$T/br.log" 2>/dev/null && break; sleep 0.1; done
for theme in dark light; do "$T/r" "$T/s.sock" "$SHOTS" "$T/atlas.rgba" $theme; done
python3 "$H/tests/settings-app/shots.py" png "$SHOTS"
echo "screenshots: $SHOTS"
