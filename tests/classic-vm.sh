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
source tests/vm-wait.sh
AZ=/home/kiosk/.local/share/azahar-emu
export DISK; BOOTLINE=$(tools/run-arm64.sh --headless --keep --two-screens | tail -1); echo "$BOOTLINE"
trap 'p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null' EXIT
gx -t 60 'python3 -c "import sys,json; sys.path.insert(0,\"/opt/eternalos/sysbridge\"); import firstboot as f; json.dump({\"schema\": f.STATE_SCHEMA, \"done\": True, \"language_pending\": None}, open(f.DEFAULT_STATE, \"w\"))" && echo marked' | tail -1
[ "$(gx 'test -x /opt/retroarch/retroarch && echo yes' | tail -1 | tr -d '\r ')" = yes ] || { echo "SKIP  no /opt/retroarch in the image (build with --release / RETROARCH_DIR)"; echo "classic-vm: SKIP"; exit 0; }
check "retroarch is in the image and is aarch64" '[ "$(gx "od -An -tx1 -j18 -N1 /opt/retroarch/retroarch" | tail -1 | tr -d "\r ")" = b7 ]'
# one dummy per system, put through the same path Connect and USB use, so the index, the forwarders and the folders all run
PUT='import sys,os,time; sys.path.insert(0,"/opt/eternalos"); sys.path.insert(0,"/opt/eternalos/tests"); import mkclassic
from usbbridge.files import FileService; from usbbridge.gamecheck import GAME_CHECKS; from usbbridge.usbd import GamesSync; from usbbridge.wire import crc32; from games.library import Library
hook = GamesSync(Library("/storage/eternalos", "'$AZ'")); svc = FileService({"games": {"path": "/storage/eternalos/games"}}, checks=GAME_CHECKS, on_change=hook)
os.makedirs("/home/kiosk/tmp-classic", exist_ok=True); mkclassic.write_all("/home/kiosk/tmp-classic")
for n in sorted(os.listdir("/home/kiosk/tmp-classic")):
    d = open("/home/kiosk/tmp-classic/" + n, "rb").read(); h, _ = svc.put_begin("games", "classic/" + n, len(d), crc32(d)); svc.put_chunk(h, 0, d); svc.put_end(h)
while hook.running or hook.dirty: time.sleep(0.2)
print("put done")'
gx -t 300 "mkdir -p /storage/eternalos/games/classic && python3 -c '$PUT'" | tail -2
gx -t 60 'systemctl restart kiosk && echo restarted' | tail -1; sleep 120
gx -t 700 "cd /opt/eternalos && python3 -m games --storage /storage/eternalos --azahar $AZ folders --timeout 300" | tail -2
sleep 75; python3 tools/guestshot.py $R/ser.sock $SHOTS/classic-home.png Virtual-2
sb() { gx -t 90 "python3 -c \"import json,socket; s=socket.socket(socket.AF_UNIX); s.connect('/run/sysbridge.sock'); s.sendall((json.dumps($1)+chr(10)).encode()); print(s.makefile().readline().strip())\"" | tail -1; }   # no heredoc: a heredoc over the serial console wedges the shell when the guest is loaded (Mac llvmpipe)
LIST=$(gx "python3 -c \"import json; g=json.load(open('/storage/eternalos/state/games.json'))['games']; print(' '.join(i+':'+v['system'] for i,v in g.items() if v['system'] not in ('3ds','ds','dsi')))\"" | tail -1 | tr -d '\r')
echo "games: $(echo $LIST | wc -w)"
CORES=$(python3 -c "import json; print(json.dumps(json.load(open('modes/modes.json'))['retroarch']['cores']))")
STANDALONE=$(python3 -c "import json; print(json.dumps(json.load(open('modes/modes.json'))['retroarch'].get('standalone', {})))")   # N64: mupen64plus, not a libretro core
RAN=0; SKIPPED=0
for e in $LIST; do gid=${e%%:*}; sys=${e##*:}
  core=$(python3 -c "import json,sys; print(json.loads(sys.argv[1]).get(sys.argv[2],''))" "$CORES" "$sys"); PROC=retroarch; WHERE=/opt/retroarch/cores/$core
  if [ -z "$core" ]; then   # a standalone app: its binary is the "core", its process the one to watch
    core=$(python3 -c "import json,sys; d=json.loads(sys.argv[1]).get(sys.argv[2],{}); print(d.get('binary',''))" "$STANDALONE" "$sys"); PROC=$(python3 -c "import json,sys; print(json.loads(sys.argv[1]).get(sys.argv[2],{}).get('process',''))" "$STANDALONE" "$sys"); WHERE=$core
  fi
  if [ -z "$core" ] || [ "$(gx "ls $WHERE 2>/dev/null | wc -l" | tail -1 | tr -d '\r ')" = 0 ]; then echo "SKIP  $sys (core $core not in the image)"; SKIPPED=$((SKIPPED+1)); continue; fi
  RAN=$((RAN+1))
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
vm_all_skipped classic-vm $RAN $SKIPPED && exit 0   # nothing to launch: end now, do not wait for a game that cannot start
# --- the Classic consoles page: what the settings apps draw comes from settings.schema; the rows are set and read back through sysbridge (the same calls the apps make)
jq1() { python3 -c "import sys,json; d=json.loads(sys.stdin.read()); $1"; }
set_row() { sb "{'id': 1, 'cmd': 'settings.set', 'key': '$1', 'value': $2}"; }
get_row() { sb "{'id': 2, 'cmd': 'settings.get', 'key': '$1'}" | jq1 'print(d["result"]["value"])'; }
status_n() { sb "{'id': 3, 'cmd': 'classic.status'}" | jq1 'print(len([c for c in d["result"]["consoles"] if c["games"]]))'; }
SCH=$(sb "{'id': 1, 'cmd': 'settings.schema'}")
check "Classic page: the schema has its 5 setting rows (Screen, Integer scale, Smoothing, Handheld LCD look, Save on exit)" '[ "$(echo "$SCH" | jq1 "
def walk(x):
    if isinstance(x, dict):
        if x.get(\"page\") == \"classic\" and \"key\" in x: yield x[\"key\"]
        for v in x.values(): yield from walk(v)
    elif isinstance(x, list):
        for v in x: yield from walk(v)
print(\",\".join(sorted(walk(d))))")" = "classic.lcd,classic.resume,classic.screen.integer,classic.screen.mode,classic.smooth" ]'
for kv in "classic.screen.mode:'fill'" "classic.screen.mode:'fit'" "classic.screen.integer:False" "classic.screen.integer:True" "classic.smooth:True" "classic.smooth:False" "classic.lcd:True" "classic.lcd:False" "classic.resume:False" "classic.resume:True"; do
  k=${kv%%:*}; v=${kv#*:}; want=$(echo "$v" | tr -d "'")
  check "Classic page: $k = $v is accepted and read back" 'set_row $k "$v" | grep -q "\"ok\": true" && [ "$(get_row $k)" = "$want" ]'
done
ZOOM="'zoom'"
ZR=$(set_row classic.screen.mode "$ZOOM"); echo "not-a-choice reply: $ZR"
check "Classic page: a Screen value that is not a choice is refused" 'echo "$ZR" | grep -q bad_value'
check "Classic page: Games found lists the systems that have a game on the card" '[ "$(status_n)" = "$(echo $LIST | wc -w)" ]'
# --- Fit / Fill / Integer scale: the dummy GB draws a white 160x144 picture; its size on the 640x480 top panel is what each row changes. Also the aspect_ratio_index in the written config
GB=$(echo $LIST | tr ' ' '\n' | grep ':gb$' | head -1 | cut -d: -f1)
screen_case() {   # name fit|fill integer(True|False) expected-WxH (w/h tolerance 4 px)
  sb "{'id': 1, 'cmd': 'settings.set', 'key': 'classic.screen.mode', 'value': '$2'}" >/dev/null; sb "{'id': 1, 'cmd': 'settings.set', 'key': 'classic.screen.integer', 'value': $3}" >/dev/null
  sb "{'id': 1, 'cmd': 'mode.switch', 'mode': 'retro', 'game': '$GB', 'origin': '3ds'}" >/dev/null; sleep 25
  python3 tools/guestshot.py $R/ser.sock $SHOTS/classic-screen-$1.png Virtual-1
  GOT=$(magick "$SHOTS/classic-screen-$1.png" -fuzz 12% -trim -format '%wx%h' info: 2>/dev/null)
  case "$GOT" in ''|1x1) [ "$(magick "$SHOTS/classic-screen-$1.png" -format '%[fx:mean>0.9?1:0]' info: 2>/dev/null)" = 1 ] && GOT=$(magick identify -format '%wx%h' "$SHOTS/classic-screen-$1.png" 2>/dev/null);; esac   # all-white (the dummy's picture fills the panel, nothing to trim; host run: Fill); an all-black shot stays a failure
  echo "screen $1: picture $GOT (want about $4)"
  CFG=$(gx "grep -E '^(aspect_ratio_index|video_scale_integer) ' /run/eternalos/retro/retroarch.cfg | tr -d '\"' | tr '\n' ' '" | tail -1)
  python3 tools/qmp.py $R/qmp.sock key b 250 >/dev/null; sleep 20
}
near() { python3 -c "import sys; a=[int(x) for x in sys.argv[1].lower().split('x')]; b=[int(x) for x in sys.argv[2].lower().split('x')]; sys.exit(0 if all(abs(p-q)<=4 for p,q in zip(a,b)) else 1)" "$1" "$2"; }
screen_case fit-int fit True 480x432;     check "Fit + Integer scale: whole-number scale of the core's picture (3x = 480x432), index 22" 'near "$GOT" 480x432 && echo "$CFG" | grep -q "aspect_ratio_index = 22 " && echo "$CFG" | grep -q "video_scale_integer = true"'
screen_case fit-free fit False 533x480;   check "Fit without Integer scale: grows to the panel height keeping the core aspect (533x480)" 'near "$GOT" 533x480 && echo "$CFG" | grep -q "video_scale_integer = false"'
screen_case fill fill True 640x480;       check "Fill: the picture fills the whole panel (640x480), index 24, Integer scale ignored" 'near "$GOT" 640x480 && echo "$CFG" | grep -q "aspect_ratio_index = 24 " && echo "$CFG" | grep -q "video_scale_integer = false"'
sb "{'id': 1, 'cmd': 'settings.set', 'key': 'classic.screen.mode', 'value': 'fit'}" >/dev/null; sb "{'id': 1, 'cmd': 'settings.set', 'key': 'classic.screen.integer', 'value': True}" >/dev/null
echo "screenshots (private, outside the repo): $SHOTS/classic-*.png"
[ $FAILED = 0 ] && echo "classic-vm: ALL PASS" || echo "classic-vm: FAILURES"
