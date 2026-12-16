#!/usr/bin/env bash
# Run-check for one open-source homebrew .3dsx in our Azahar build (headless: Xvfb + Qt xcb + llvmpipe, scratch user dir, no 3DS system files).
# usage: tests/homebrew/run-3dsx.sh <path under $HB (default ~/eternalos/work/hb-scratch)> <tag> [secs-before-first-shot=40]
# Shots <tag>-1 (after wait), <tag>-2 (after A/Start/touch input + 15 s), <tag>-3 (15 s later) in $HB/shots; prints nonblack % and changed flags.
set -uo pipefail
HB="${HB:-$HOME/eternalos/work/hb-scratch}"; AZ="${AZAHAR_OUT:-$HOME/eternalos/work/azahar-out}"; REL="$1"; TAG="$2"; WAIT="${3:-40}"
mkdir -p "$HB/shots"
docker run --rm -v "$AZ:/a:ro" -v "$HB:/h" -e REL="$REL" -e TAG="$TAG" -e WAIT="$WAIT" --entrypoint bash eternalos-azahar-run -c '
mkdir -p /tmp/cfg /tmp/home /tmp/data; cp "/h/$REL" /tmp/game.3dsx
Xvfb :9 -screen 0 800x900x24 >/dev/null 2>&1 & sleep 2
export DISPLAY=:9 XDG_CONFIG_HOME=/tmp/cfg XDG_DATA_HOME=/tmp/data HOME=/tmp/home QT_QPA_PLATFORM=xcb LIBGL_ALWAYS_SOFTWARE=1 LC_ALL=C.UTF-8 MESA_GL_VERSION_OVERRIDE=4.6 MESA_GLSL_VERSION_OVERRIDE=460
/a/azahar /tmp/game.3dsx >/tmp/log 2>&1 & P=$!
sleep $WAIT; import -window root /h/shots/$TAG-1.png
for k in Return Return z x; do xdotool key $k; sleep 0.8; done
xdotool mousemove 400 700 mousedown 1; sleep 0.3; xdotool mouseup 1; sleep 15; import -window root /h/shots/$TAG-2.png
sleep 15; import -window root /h/shots/$TAG-3.png
kill -0 $P 2>/dev/null && echo alive=1 || echo alive=0
grep -i -E "critical|error|fail|exception" /tmp/log | head -4 | cut -c1-200'
python3 - "$HB/shots/$TAG" <<'PY' 2>&1 | grep -v -i -E 'deprec|getdata'
import sys
from PIL import Image, ImageChops
p = sys.argv[1]; ims = [Image.open(f"{p}-{i}.png").convert("RGB") for i in (1, 2, 3)]
def nb(im):
    px = list(im.resize((200, 225)).getdata()); return round(100 * sum(1 for x in px if max(x) > 40) / len(px))
ch = lambda a, b: ImageChops.difference(a, b).getbbox() is not None
print(f"nonblack%: {nb(ims[0])} {nb(ims[1])} {nb(ims[2])}; changed 1>2={ch(ims[0], ims[1])} 2>3={ch(ims[1], ims[2])}")
PY
