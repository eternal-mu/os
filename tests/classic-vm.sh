#!/bin/bash
# VM check for the older-console games (docs/classic-consoles.md): boot the 7-partition test disk (DISK=...) built with RETROARCH_DIR (retroarch/build.sh output),
# write one dummy game per installed core (tests/guest/mkclassic.py: generated files with valid headers, no real game data), sync, and for each system: the games index has the
# game, a forwarder is installed, mode.switch {mode: retro, game, origin: 3ds} (what the tile sends) starts retroarch on that file with that core, a screenshot of both panels
# goes to $SHOTS, and HOME (the B key) returns to the 3DS home. Systems whose core is not in the image are skipped, not failed. The BIOS consoles (PlayStation, Saturn)
# are also launched once with no BIOS, which must answer bios_missing and start nothing.
#   ETERNALOS_WORK=<dir> DISK=<disk-qemu-arm64.qcow2> SHOTS=<private dir outside the repo> tests/classic-vm.sh
# NOT RUN yet: written on an x86 Linux host with no arm64 image (the maintainer runs it on the Mac); the unit tests cover the logic, the aspect indexes in
# modes/modes.json (retroarch.aspect) and the HOME key name below still need a real run.
cd "$(dirname "$0")/.." && HERE=$PWD; source host/mac/env.sh
: "${DISK:?DISK=disk-qemu-arm64.qcow2}" "${SHOTS:?SHOTS=<private dir outside the repo>}"
export R=$ETERNALOS_WORK/classic-vm; mkdir -p "$R" "$SHOTS"; FAILED=0
case $(cd "$SHOTS" && pwd) in "$HERE"*) echo "SHOTS must be outside the repo"; exit 2;; esac
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
gx() { python3 $HERE/tools/gx.py "$@"; }
AZ=/home/kiosk/.local/share/azahar-emu
export DISK; BOOTLINE=$(tools/run-arm64.sh --headless --keep --two-screens | tail -1); echo "$BOOTLINE"
trap 'p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null' EXIT
gx -t 60 'python3 -c "import sys,json; sys.path.insert(0,\"/opt/eternalos/sysbridge\"); import firstboot as f; json.dump({\"schema\": f.STATE_SCHEMA, \"done\": True, \"language_pending\": None}, open(f.DEFAULT_STATE, \"w\"))" && echo marked' | tail -1
check "retroarch is in the image and is aarch64" '[ "$(gx "file -b /opt/retroarch/retroarch | grep -c aarch64" | tail -1 | tr -d "\r ")" = 1 ]'
# one dummy per system, put through the same path Connect and USB use, so the index, the forwarders and the folders all run
PUT='import sys,os,time; sys.path.insert(0,"/opt/eternalos"); sys.path.insert(0,"/opt/eternalos/tests/guest"); import mkclassic
from usbbridge.files import FileService; from usbbridge.gamecheck import GAME_CHECKS; from usbbridge.usbd import GamesSync; from usbbridge.wire import crc32; from games.library import Library
hook = GamesSync(Library("/home/kiosk", "'$AZ'")); svc = FileService({"games": {"path": "/home/kiosk/games"}}, checks=GAME_CHECKS, on_change=hook)
os.makedirs("/home/kiosk/tmp-classic", exist_ok=True); mkclassic.write_all("/home/kiosk/tmp-classic")
for n in sorted(os.listdir("/home/kiosk/tmp-classic")):
    d = open("/home/kiosk/tmp-classic/" + n, "rb").read(); h, _ = svc.put_begin("games", "classic/" + n, len(d), crc32(d)); svc.put_chunk(h, 0, d); svc.put_end(h)
while hook.running or hook.dirty: time.sleep(0.2)
print("put done")'
gx -t 300 "python3 -c '$PUT'" | tail -2
gx -t 60 'systemctl restart kiosk && echo restarted' | tail -1; sleep 120
gx -t 700 "cd /opt/eternalos && python3 -m games --storage /home/kiosk --azahar $AZ folders --timeout 300" | tail -2
sleep 75; python3 tools/guestshot.py $R/ser.sock $SHOTS/classic-home.png Virtual-2
sb() { gx -t 60 "python3 - <<'PY'
import json, socket
s = socket.socket(socket.AF_UNIX); s.connect('/run/eternalos/sysbridge.sock')
s.sendall((json.dumps($1) + '\n').encode()); print(s.makefile().readline())
PY" | tail -1; }
LIST=$(gx "python3 -c \"import json; g=json.load(open('/home/kiosk/state/games.json'))['games']; print(' '.join(i+':'+v['system'] for i,v in g.items() if v['system'] not in ('3ds','ds','dsi')))\"" | tail -1 | tr -d '\r')
echo "games: $(echo $LIST | wc -w)"
CORES=$(python3 -c "import json; print(json.dumps(json.load(open('modes/modes.json'))['retroarch']['cores']))")
STANDALONE=$(python3 -c "import json; print(json.dumps(json.load(open('modes/modes.json'))['retroarch'].get('standalone', {})))")   # N64: mupen64plus, not a libretro core
for e in $LIST; do gid=${e%%:*}; sys=${e##*:}
  core=$(python3 -c "import json,sys; print(json.loads(sys.argv[1]).get(sys.argv[2],''))" "$CORES" "$sys"); PROC=retroarch; WHERE=/opt/retroarch/cores/$core
  if [ -z "$core" ]; then   # a standalone app: its binary is the "core", its process the one to watch
    core=$(python3 -c "import json,sys; d=json.loads(sys.argv[1]).get(sys.argv[2],{}); print(d.get('binary',''))" "$STANDALONE" "$sys"); PROC=$(python3 -c "import json,sys; print(json.loads(sys.argv[1]).get(sys.argv[2],{}).get('process',''))" "$STANDALONE" "$sys"); WHERE=$core
  fi
  if [ -z "$core" ] || [ "$(gx "ls $WHERE 2>/dev/null | wc -l" | tail -1 | tr -d '\r ')" = 0 ]; then echo "SKIP  $sys (core $core not in the image)"; continue; fi
  r=$(sb "{'id': 1, 'cmd': 'mode.switch', 'mode': 'retro', 'game': '$gid', 'origin': '3ds'}")
  if echo "$r" | grep -q bios_missing; then
    check "$sys: no BIOS answers bios_missing and starts nothing" '! gx "pgrep -u kiosk -x $PROC" | tail -1 | grep -q "^[0-9]"'; continue
  fi
  sleep 25
  check "$sys: $PROC runs the game with its core" 'gx "pgrep -u kiosk -a $PROC" | grep -q "$core"'
  python3 tools/guestshot.py $R/ser.sock $SHOTS/classic-$sys-top.png Virtual-1; python3 tools/guestshot.py $R/ser.sock $SHOTS/classic-$sys-bot.png Virtual-2
  python3 tools/qmp.py $R/qmp.sock key b 250 >/dev/null; sleep 20
  check "$sys: HOME returns to the 3DS home and $PROC is gone" '! gx "pgrep -u kiosk -x $PROC" | tail -1 | grep -q "^[0-9]" && gx "pgrep -u kiosk -x azahar" | tail -1 | grep -q "^[0-9]"'
done
echo "screenshots (private, outside the repo): $SHOTS/classic-*.png"
[ $FAILED = 0 ] && echo "classic-vm: ALL PASS" || echo "classic-vm: FAILURES"
