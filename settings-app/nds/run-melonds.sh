#!/bin/bash
# Runs an applet .nds in the patched melonDS (headless: Xvfb, software renderer, built-in FreeBIOS and firmware: no Nintendo files) against a real
# sysbridge (tests/settings-app/nds/fake_bridge.py) in a container, takes a screenshot, prints the store afterwards.
#   settings-app/nds/run-melonds.sh <ds|dsi> <file.nds> <out dir> [seconds=40] [--files DIR]
# FAKE_BRIDGE=<script under the repo> BRIDGE_ARG=<its third argument> pick another fake sysbridge (default: the settings applet's, with the mode);
# the Games cart: FAKE_BRIDGE=tests/gamescart/fake_bridge.py BRIDGE_ARG=full settings-app/nds/run-melonds.sh ds gamescart/out/eternalos-games-ds.nds <out dir>
# --files DIR  (the user's own biosnds9/7, dsfirmware, biosdsi9/7, dsifirmware, dsinand in DIR): one-off checks of DSi mode, never committed.
# Needs: docker, the image `eternalos-nds-run` (docker build -t eternalos-nds-run -f settings-app/nds/spike/Dockerfile.run settings-app/nds/spike) and the
# patched melonDS under $ETERNALOS_WORK/melonds-out (melonds/build.sh). The output dir must be under $HOME (docker only shares that).
set -euo pipefail
H=$(cd "$(dirname "$0")/../.." && pwd); . "$H/host/mac/env.sh"
FAKE_BRIDGE=${FAKE_BRIDGE:-tests/settings-app/nds/fake_bridge.py}; MODE=$1; NDS=$2; OUT=$3; SECS=${4:-40}; FILES=
[ "${5:-}" = --files ] && FILES=$6
mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
cp "$NDS" "$OUT/applet.nds"
[ -z "$FILES" ] || { mkdir -p "$OUT/files"; cp "$FILES"/* "$OUT/files/"; }
docker run --rm -e FAKE_BRIDGE="$FAKE_BRIDGE" -e BRIDGE_ARG="${BRIDGE_ARG:-$MODE}" -e MODE="$MODE" -e SECS="$SECS" -e HASFILES="${FILES:+1}" -v "$ETERNALOS_WORK/melonds-out:/out:ro" -v "$H:/repo:ro" -v "$OUT:/w" eternalos-nds-run bash -c '
set -u
export LD_LIBRARY_PATH=/out/libs DISPLAY=:9 HOME=/w/home XDG_CONFIG_HOME=/w/cfg QT_QPA_PLATFORM=xcb LIBGL_ALWAYS_SOFTWARE=1 ETERNALOS_SYSBRIDGE=/tmp/sb.sock
mkdir -p /w/cfg/melonDS /w/home /w/bridge /w/shots
if [ "$MODE" = dsi ]; then CT=1; else CT=0; fi
EXT=false; [ -n "$HASFILES" ] && EXT=true
cat > /w/cfg/melonDS/melonDS.toml <<EOF
[Emu]
ConsoleType = $CT
DirectBoot = true
ExternalBIOSEnable = $EXT
[DS]
BIOS9Path = "/w/files/biosnds9.bin"
BIOS7Path = "/w/files/biosnds7.bin"
FirmwarePath = "/w/files/dsfirmware.bin"
[DSi]
ExternalBIOSEnable = $EXT
BIOS9Path = "/w/files/biosdsi9.bin"
BIOS7Path = "/w/files/biosdsi7.bin"
FirmwarePath = "/w/files/dsifirmware.bin"
NANDPath = "/w/files/dsinand.bin"
[DLDI]
Enable = false
[3D]
Renderer = 0
[Screen]
UseGL = false
EOF
Xvfb :9 -screen 0 700x900x24 >/dev/null 2>&1 & XV=$!
python3 "/repo/$FAKE_BRIDGE" /tmp/sb.sock /w/bridge "$BRIDGE_ARG" > /w/bridge.log 2>&1 & BR=$!
for _ in $(seq 50); do grep -q ready /w/bridge.log && break; sleep 0.1; done
cat /w/bridge/store.json > /w/store-before.json 2>/dev/null || echo "{}" > /w/store-before.json
/out/melonDS /w/applet.nds > /w/melon.log 2>&1 & ME=$!
sleep "$SECS"
import -window root /w/shots/screen.png 2>/dev/null
cp /w/bridge/store.json /w/store-after.json 2>/dev/null || true
cp /w/bridge/ran /w/ran.txt 2>/dev/null || true
kill $ME $BR $XV 2>/dev/null; true'
echo "== store changes"; python3 - "$OUT" <<'P'
import json, sys
load = lambda f: json.load(open(sys.argv[1] + f)).get("values", {})
b, a = load("/store-before.json"), load("/store-after.json")
for k in sorted(set(a) | set(b)):
    if a.get(k) != b.get(k): print("  %s: %s -> %s" % (k, b.get(k), a.get(k)))
P
grep -iE 'EternalOS|mailbox' "$OUT/melon.log" | head -5 || true
