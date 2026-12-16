#!/usr/bin/env bash
# Run-check for one open-source homebrew .nds/.dsi in our melonDS build (headless: Xvfb + Qt xcb + software GL, FreeBIOS, direct boot).
# usage: tests/homebrew/run-nds.sh <path under $HB (default ~/eternalos/work/hb-scratch)> <tag>   (private scratch only; colima mounts only ~/eternalos/work)
# REALBIOS=1 uses the Mac private DS BIOS/firmware (read-only mount, copied inside the container). Shots: <tag>-1 at 8 s, <tag>-2 after Start/A/B/touch input + 8 s, <tag>-3 8 s later, in $HB/shots. Prints nonblack % and whether frames changed.
set -uo pipefail
HB="${HB:-$HOME/eternalos/work/hb-scratch}"; MEL="${MELONDS_OUT:-$HOME/eternalos/work/melonds-out}"; REL="$1"; TAG="$2"
mkdir -p "$HB/shots"
docker run --rm -v "$MEL:/out:ro" -v "$HB:/h" -v "$HOME/eternalos/private-src/ds-dsi:/p:ro" -e REAL="${REALBIOS:-0}" -e REL="$REL" -e TAG="$TAG" -e CT="${CONSOLE:-0}" --entrypoint bash eternalos-nds-run -c '
mkdir -p /tmp/cfg/melonDS /tmp/home
printf "[Emu]\nExternalBIOSEnable = false\nDirectBoot = true\nConsoleType = $CT\n[3D]\nRenderer = 0\n[Screen]\nUseGL = false\nVSync = false\n" > /tmp/cfg/melonDS/melonDS.toml
cp "/h/$REL" /tmp/game.nds
if [ "$REAL" = 1 ]; then cp /p/biosnds7.bin /p/biosnds9.bin /p/dsfirmware.bin /tmp/; printf "[Emu]\nExternalBIOSEnable = true\nDirectBoot = true\nConsoleType = 0\n[DS]\nBIOS9Path = \"/tmp/biosnds9.bin\"\nBIOS7Path = \"/tmp/biosnds7.bin\"\nFirmwarePath = \"/tmp/dsfirmware.bin\"\n[3D]\nRenderer = 0\n[Screen]\nUseGL = false\nVSync = false\n" > /tmp/cfg/melonDS/melonDS.toml; fi
Xvfb :9 -screen 0 640x800x24 >/dev/null 2>&1 & sleep 2
export DISPLAY=:9 XDG_CONFIG_HOME=/tmp/cfg HOME=/tmp/home QT_QPA_PLATFORM=xcb LIBGL_ALWAYS_SOFTWARE=1 LC_ALL=C.UTF-8 LD_LIBRARY_PATH=/out/libs
/out/melonDS /tmp/game.nds >/tmp/log 2>&1 & P=$!
sleep 8; import -window root -crop 256x400+0+0 /h/shots/$TAG-1.png
for k in Return Return x x z; do xdotool key $k; sleep 0.6; done
xdotool mousemove 128 300 mousedown 1; sleep 0.3; xdotool mouseup 1; sleep 0.5
xdotool keydown Right; sleep 1; xdotool keyup Right; xdotool key Return; sleep 8; import -window root -crop 256x400+0+0 /h/shots/$TAG-2.png
sleep 8; import -window root -crop 256x400+0+0 /h/shots/$TAG-3.png
kill -0 $P 2>/dev/null && echo alive=1 || echo alive=0
grep -i -E "fail|error|unsupported|bad" /tmp/log | grep -v -E "ALSA|\.sav|wfcsettings" | head -3 | cut -c1-160'
python3 - "$HB/shots/$TAG" <<'PY' 2>&1 | grep -v -i -E 'deprec|getdata'
import sys
from PIL import Image, ImageChops
p = sys.argv[1]; ims = [Image.open(f"{p}-{i}.png").convert("RGB") for i in (1, 2, 3)]
def nb(im):
    px = list(im.resize((128, 200)).getdata()); return round(100 * sum(1 for x in px if max(x) > 40) / len(px))
ch = lambda a, b: ImageChops.difference(a, b).getbbox() is not None
print(f"nonblack%: {nb(ims[0])} {nb(ims[1])} {nb(ims[2])}; changed 1>2={ch(ims[0], ims[1])} 2>3={ch(ims[1], ims[2])}")
PY
