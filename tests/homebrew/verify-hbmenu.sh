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
fail() { echo "FAIL $*"; [ -f "$T/az.log" ] && cp "$T/az.log" "$OUT/azahar.log"; exit 1; }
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
waitlog() { local pat=$1 n=$2; while [ "$n" -gt 0 ]; do grep -q -- "$pat" "$T/az.log" "$XDG_DATA_HOME"/azahar-emu/log/*.txt 2>/dev/null && return 0
  kill -0 $AP 2>/dev/null || return 1; sleep 1; n=$((n-1)); done; return 1; }
sleep "${BOOT_WAIT:-45}"; kill -0 $AP 2>/dev/null || fail "azahar exited while booting the launcher"
shot launcher; read NB MG < <(stat launcher)
[ "$NB" -ge 10 ] || fail "launcher did not draw (non-black $NB%)"
# 4. launcher lists hbtest (the only app, selected): A launches it through hb:ldr
for i in 1 2 3; do xdotool key a; sleep 3; waitlog "hb:ldr SetTarget" 5 && break; done
LOGS="$T/az.log $XDG_DATA_HOME/azahar-emu/log/azahar_log.txt"
cat $LOGS 2>/dev/null | grep -q "hb:ldr SetTarget '/3ds/hbtest/hbtest.3dsx' ->" || fail "launcher did not ask hb:ldr for the test app (it is not listed, or A did nothing)"
cat $LOGS | grep -q "SetTarget '/3ds/hbtest/hbtest.3dsx' -> refused" && fail "hb:ldr refused the test app"
waitlog "hb:ldr starting" 20 || fail "hb:ldr did not start the chained app"
sleep 4; shot app; read NB2 MG2 < <(stat app)
[ "$MG2" -ge 5 ] || fail "test app not on screen (magenta $MG2%)"
# 5. the app exits after 8 s: back to the launcher
waitlog "hb:ldr back to the launcher" 40 || fail "no return to the launcher after the app exited"
sleep 10; shot back; read NB3 MG3 < <(stat back)
[ "$MG3" -lt 5 ] && [ "$NB3" -ge 10 ] || fail "launcher not drawn after the app exited (non-black $NB3%, magenta $MG3%)"
kill -0 $AP 2>/dev/null || fail "azahar died after returning to the launcher"

[ -n "${2:-}" ] && { cp "$T/az.log" "$OUT/azahar.log"; cp "$T/run/boot.3dsx" "$OUT/boot.3dsx"; }
echo "PASS hbmenu $V sha256=$SHA size=$SIZE (launcher $NB%, app magenta $MG2%, back $NB3%)"
# the device downloads the raw boot.3dsx, not upstream's zip: publish it next to the manifest (relative url) or on an allowed host
echo "manifest: {\"hbmenu\": {\"version\": \"$V\", \"url\": \"hbmenu-$V.3dsx\", \"size\": $SIZE, \"sha256\": \"$SHA\"}}"
echo "upload:   boot.3dsx from $URL (sha256 above) as hbmenu-$V.3dsx"
