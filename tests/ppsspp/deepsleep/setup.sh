#!/bin/bash
# Inside the container (run.sh): headless sway, firmware install, the test title as a Games tile, the stand-in sysbridge. Idempotent for a re-run on the same /d.
set -euo pipefail
export XDG_RUNTIME_DIR=/tmp/xdg; mkdir -p $XDG_RUNTIME_DIR; chmod 700 $XDG_RUNTIME_DIR
if ! pgrep -x sway >/dev/null; then
  WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman sway -c /dev/null >/d/sway.log 2>&1 &
  for _ in $(seq 50); do [ -S $XDG_RUNTIME_DIR/wayland-1 ] && break; sleep 0.2; done
fi
D=/d/data; NAND=$D/nand
if [ ! -f $NAND/.eternalos-psp-nand ]; then
  /opt/ppsspp/PPSSPPHeadless --install-firmware=/d/fw/EBOOT.PBP --nand=$NAND > /d/fw.log 2>&1 || { tail -3 /d/fw.log; exit 1; }
fi
mkdir -p $D/memstick $D/config
printf '[Graphics]\nGraphicsBackend = 3 (VULKAN)\n' > $D/config/ppsspp.ini   # llvmpipe: Vulkan; the default OpenGL fails here and costs a retry
cd /repo && python3 -B - <<'P'
import json, os, sys
sys.path.insert(0, "/repo/modes/common")
import psptiles
st = "/d/data/storage"
g = os.path.join(st, "games", "PSP", "savehb.pbp")
gid = "0123456789abcdef"
json.dump({"schema": 1, "games": {gid: {"id": gid, "system": "psp", "path": "PSP/savehb.pbp", "title": "EternalOS save test", "icon": None}}}, open(st + "/state/games.json", "w"))
print(psptiles.sync_index("/d/data/memstick", st))
P
if ! pgrep -f 'sb.py /d/sb.sock' >/dev/null; then
  PYTHONPATH=/repo/sysbridge:/repo/tests/unit python3 -B /repo/tests/ppsspp/deepsleep/sb.py /d/sb.sock /d/sb > /d/sb.log 2>&1 &
  for _ in $(seq 50); do [ -S /d/sb.sock ] && break; sleep 0.1; done
fi
echo setup-ok
