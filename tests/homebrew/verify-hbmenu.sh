#!/bin/bash
# Release check for the Homebrew Launcher: is upstream's release <version> safe to put in the OTA manifest?
# Downloads the release, boots its boot.3dsx unmodified in our patched Azahar (headless: Xvfb + llvmpipe, scratch user dir),
# and checks: the launcher draws, lists a test .3dsx, launches it through hb:ldr, and is back in the launcher when it exits.
# Prints PASS, the sha256 and the manifest line (components.hbmenu); exits 1 with FAIL <why> otherwise.
#   tests/homebrew/verify-hbmenu.sh v2.4.4 [OUT_DIR]       OUT_DIR keeps screenshots + log (default: a temp dir, deleted)
# Needs: our patched Azahar (AZAHAR_BIN, default /mnt/build/eternalos/azahar-build/azahar.stripped, built by azahar/build.sh) and the
# Qt libs of Azahar's AppImage (AZAHAR_LIBS: dir holding usr/lib and usr/plugins), Xvfb, xdotool, imagemagick, docker (hbtest build).
set -uo pipefail
V=${1:?usage: verify-hbmenu.sh <version e.g. v2.4.4> [OUT_DIR]}
case $V in v[0-9]*.[0-9]*.[0-9]*) ;; *) echo "FAIL bad version '$V'"; exit 1;; esac
HERE=$(cd "$(dirname "$0")" && pwd)
AZ=${AZAHAR_BIN:-/mnt/build/eternalos/azahar-build/azahar.stripped}
LIBS=${AZAHAR_LIBS:-/mnt/build/eternalos/appimage/squashfs-root}
URL=https://github.com/devkitPro/3ds-hbmenu/releases/download/$V/3ds-hbmenu-$V.zip
T=$(mktemp -d); OUT=${2:-$T/out}; mkdir -p "$OUT"; OUT=$(readlink -f "$OUT")
XP=; AP=
cleanup() { [ -n "$AP" ] && kill "$AP" 2>/dev/null; [ -n "$XP" ] && kill "$XP" 2>/dev/null; wait 2>/dev/null
  find "${T:?}" -mindepth 1 -delete 2>/dev/null; rmdir "$T" 2>/dev/null; true; }
trap cleanup EXIT
fail() { echo "FAIL $*"; keeplog; exit 1; }
keeplog() { [ -n "$AP" ] && { kill $AP 2>/dev/null; sleep 2; AP=; }; cat "$T/az.log" "$XDG_DATA_HOME"/azahar-emu/log/azahar_log.txt >"$OUT/azahar.log" 2>/dev/null; }
for x in "$AZ" "$LIBS/usr/lib" Xvfb xdotool import docker curl unzip; do
  { [ -e "$x" ] || command -v "$x" >/dev/null; } || fail "missing $x"; done

# 1. download into its own dir (untrusted), take only boot.3dsx
mkdir -p "$T/dl" "$T/run"
curl -sfL --max-time 120 -o "$T/dl/hb.zip" "$URL" || fail "download $URL"
python3 -I - "$T/dl/hb.zip" "$T/run/boot.3dsx" <<'PY' || fail "zip has no usable boot.3dsx"
import sys, zipfile
z = zipfile.ZipFile(sys.argv[1]); d = z.read("boot.3dsx")
assert d[:4] == b"3DSX" and 64 * 1024 <= len(d) <= 8 * 1024 * 1024
open(sys.argv[2], "wb").write(d)
PY
SHA=$(sha256sum "$T/run/boot.3dsx" | cut -d' ' -f1); SIZE=$(stat -c %s "$T/run/boot.3dsx")

# 2. test app + scratch user dir (never anyone's real card)
"$HERE/hbtest/build.sh" "$T/hbtest.3dsx" >/dev/null 2>&1 || fail "building hbtest"
export HOME=$T/home XDG_CONFIG_HOME=$T/cfg XDG_DATA_HOME=$T/data; mkdir -p "$HOME" "$XDG_CONFIG_HOME"
SD=$XDG_DATA_HOME/azahar-emu/sdmc; mkdir -p "$SD/3ds/hbtest"; cp "$T/hbtest.3dsx" "$SD/3ds/hbtest/hbtest.3dsx"

# 3. boot headless
D=$((90 + $$ % 500)); Xvfb :$D -screen 0 800x900x24 >/dev/null 2>&1 & XP=$!; sleep 2
export DISPLAY=:$D QT_QPA_PLATFORM=xcb LIBGL_ALWAYS_SOFTWARE=1 LC_ALL=C.UTF-8 MESA_GL_VERSION_OVERRIDE=4.6 MESA_GLSL_VERSION_OVERRIDE=460
export LD_LIBRARY_PATH=$LIBS/usr/lib QT_PLUGIN_PATH=$LIBS/usr/plugins
"$AZ" "$T/run/boot.3dsx" >"$T/az.log" 2>&1 & AP=$!
shot() { import -window root "$OUT/$1.png" 2>/dev/null; }
# distinct non-black pixel share of the screenshot, and share of magenta (hbtest fills the top screen with it)
stat() { python3 -I - "$OUT/$1.png" <<'PY'
import sys
from PIL import Image
im = Image.open(sys.argv[1]).convert("RGB").resize((200, 225)); px = list(im.getdata())
nb = sum(1 for p in px if max(p) > 40); mg = sum(1 for p in px if p[0] > 200 and p[2] > 200 and p[1] < 60)
print(round(100 * nb / len(px)), round(100 * mg / len(px)))
PY
}
sleep "${BOOT_WAIT:-45}"; kill -0 $AP 2>/dev/null || fail "azahar exited while booting the launcher"
shot launcher; read NB MG < <(stat launcher)
[ "$NB" -ge 10 ] || fail "launcher did not draw (non-black $NB%)"
NB1=$NB
# 4. launcher lists hbtest (the only app, selected): tap it (bottom screen, first row; coordinates are for the fixed 800x900 Xvfb, TAP_X/TAP_Y
# override) and A as a fallback. The launcher asks hb:ldr, exits, and the patched Azahar starts the test app: magenta top screen for ~8 s.
# Azahar flushes its log file only when it stops, so the states are read from screenshots here and the log is checked at the end.
WIN=$(xdotool search --onlyvisible --class azahar 2>/dev/null | head -1); [ -n "$WIN" ] && xdotool windowfocus "$WIN" 2>/dev/null
waitshot() { local want=$1 n=$2 f=$3   # want: magenta | launcher ; polls a screenshot every 2 s
  while [ "$n" -gt 0 ]; do shot "$f"; read NB MG < <(stat "$f")
    case $want in magenta) [ "$MG" -ge 5 ] && return 0;; launcher) [ "$MG" -lt 5 ] && [ "$NB" -ge 10 ] && return 0;; esac
    kill -0 $AP 2>/dev/null || return 2; sleep 2; n=$((n-1)); done; return 1; }
xdotool mousemove "${TAP_X:-394}" "${TAP_Y:-495}" mousedown 1; sleep 0.4; xdotool mouseup 1
waitshot magenta 10 app || { xdotool key a; waitshot magenta 10 app; } ; rc=$?
[ $rc = 2 ] && fail "azahar exited when the test app was launched (the loader did not chain: hb:ldr missing from this Azahar?)"
[ $rc = 0 ] || fail "test app never appeared (not listed, or the tap did nothing; magenta $MG%, non-black $NB%)"
MG2=$MG
# 5. the app exits after ~8 s: back to the launcher
waitshot launcher 30 back; rc=$?
[ $rc = 2 ] && fail "azahar exited when the test app exited (no return to the launcher)"
[ $rc = 0 ] || fail "launcher not drawn after the app exited (non-black $NB%, magenta $MG%)"
NB3=$NB
kill -0 $AP 2>/dev/null || fail "azahar died after returning to the launcher"
# 6. stop Azahar (flushes the log) and read what hb:ldr did
kill $AP 2>/dev/null; for i in 1 2 3 4 5 6 7 8 9 10; do kill -0 $AP 2>/dev/null || break; sleep 1; done; AP=
LOG=$XDG_DATA_HOME/azahar-emu/log/azahar_log.txt
grep -q "hb:ldr SetTarget '/3ds/hbtest/hbtest.3dsx' -> /" "$LOG" 2>/dev/null || fail "log: no hb:ldr SetTarget for the test app"
grep -q "hb:ldr starting " "$LOG" || fail "log: hb:ldr did not start the chained app"
grep -q "hb:ldr back to the launcher" "$LOG" || fail "log: no return to the launcher"


[ -n "${2:-}" ] && { keeplog; cp "$T/run/boot.3dsx" "$OUT/boot.3dsx"; }
echo "PASS hbmenu $V sha256=$SHA size=$SIZE (launcher $NB1%, app magenta $MG2%, back $NB3%)"
# the device downloads the raw boot.3dsx, not upstream's zip: publish it next to the manifest (relative url) or on an allowed host
echo "manifest: {\"hbmenu\": {\"version\": \"$V\", \"url\": \"hbmenu-$V.3dsx\", \"size\": $SIZE, \"sha256\": \"$SHA\"}}"
echo "upload:   boot.3dsx from $URL (sha256 above) as hbmenu-$V.3dsx"
