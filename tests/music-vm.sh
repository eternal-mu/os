#!/bin/bash
# VM check for music (docs/music.md): put a generated AAC tone (ffmpeg on the HOST, never real music) through the real FileService + hook in the guest and check it
# lands in Azahar's sdmc Music/EternalOS and in the DSi SD folder, and that a delete removes both.
#   ETERNALOS_WORK=<dir under the colima mounts> DISK=<disk-qemu-arm64.qcow2> tests/music-vm.sh
# NOT RUN yet (written on a Mac without a built arm64 image); the host-side equivalent is tests/unit/test_music.py::ConnectEndToEnd.
cd "$(dirname "$0")/.." && HERE=$PWD; source host/mac/env.sh
: "${DISK:?DISK=disk-qemu-arm64.qcow2}"
export R=$ETERNALOS_WORK/music-vm; mkdir -p "$R"; FAILED=0
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
gx() { python3 $HERE/tools/gx.py "$@"; }
AZ=/home/kiosk/.local/share/azahar-emu; LIB=/storage/eternalos/music; DSI=/storage/eternalos/dsi-sd
ffmpeg -v error -y -f lavfi -i sine=frequency=440:duration=0.1 -c:a aac "$R/tone.m4a" || exit 2
export DISK; tools/run-arm64.sh --headless --keep --two-screens | tail -1
trap 'p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null' EXIT
B64=$(base64 < "$R/tone.m4a" | tr -d '\n')
PUT='import sys,base64,time; sys.path.insert(0,"/opt/eternalos"); from usbbridge.usbd import make_bridge, load_json
b = make_bridge(load_json("/etc/eternalos/device.json")); f = b.files; d = base64.b64decode("'$B64'")
from usbbridge.wire import crc32
h, _ = f.put_begin("music", "Tones/tone.m4a", len(d), crc32(d)); f.put_chunk(h, 0, d); f.put_end(h)
time.sleep(3); print("put done")'
gx -t 120 "python3 -c '$PUT'" | tail -1
check "copy in Azahar sdmc" '[ "$(gx "test -f $AZ/sdmc/Music/EternalOS/Tones/tone.m4a && echo present" | tail -1 | tr -d "\r ")" = present ]'
check "copy in the DSi SD folder" '[ "$(gx "test -f $DSI/Music/EternalOS/Tones/tone.m4a && echo present" | tail -1 | tr -d "\r ")" = present ]'
check "music.status counts it" 'gx "cd /opt/eternalos && python3 -m music status" | tail -1 | grep -q "\"tracks\": 1"'
gx "rm $LIB/Tones/tone.m4a && cd /opt/eternalos && python3 -m music sync" >/dev/null
check "delete removes both copies" '[ "$(gx "ls $AZ/sdmc/Music/EternalOS/Tones/tone.m4a $DSI/Music/EternalOS/Tones/tone.m4a 2>/dev/null | wc -l" | tail -1 | tr -d "\r ")" = 0 ] && [ "$(gx "test -f $LIB/Tones/tone.m4a && echo present" | tail -1 | tr -d "\r ")" != present ]'
[ $FAILED = 0 ] && echo "music-vm: ALL PASS" || { echo "music-vm: FAILURES"; exit 1; }
