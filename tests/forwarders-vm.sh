#!/bin/bash
# VM check for the DS forwarders (docs/forwarders.md): boot the 7-partition test disk (DISK=...) with forwarder.tpl in /usr/share/eternalos/forwarder (FWD_DIR at image build),
# copy a synthetic homebrew .nds (tests/guest/mkcart.py --nds) through the usbbridge put path, sync, file the folders, restart HOME, and check: the forwarder title is installed,
# HOME's layout holds a "DS" folder with it, the DS tile is drawn, and starting it (mode.switch with the game id and origin 3ds, what the app sends) puts melonDS up on that file.
# Screenshots go to $SHOTS, a private dir outside the repo.   ETERNALOS_WORK=<dir> DISK=<disk-qemu-arm64.qcow2> SHOTS=<private dir> tests/forwarders-vm.sh
# The folder check is off until the real folder-membership field is found (docs/forwarders.md); the listing is checked.
cd "$(dirname "$0")/.." && HERE=$PWD; source host/mac/env.sh
: "${DISK:?DISK=disk-qemu-arm64.qcow2}" "${SHOTS:?SHOTS=<private dir outside the repo>}"
export R=$ETERNALOS_WORK/forwarders-vm; mkdir -p "$R" "$SHOTS"; FAILED=0
case $(cd "$SHOTS" && pwd) in "$HERE"*) echo "SHOTS must be outside the repo"; exit 2;; esac
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
gx() { python3 $HERE/tools/gx.py "$@"; }
AZ=/home/kiosk/.local/share/azahar-emu
export DISK; BOOTLINE=$(tools/run-arm64.sh --headless --keep --two-screens | tail -1); echo "$BOOTLINE"
trap 'p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null' EXIT
gx -t 60 'python3 -c "import sys,json; sys.path.insert(0,\"/opt/eternalos/sysbridge\"); import firstboot as f; json.dump({\"schema\": f.STATE_SCHEMA, \"done\": True, \"language_pending\": None}, open(f.DEFAULT_STATE, \"w\"))" && echo marked' | tail -1
PUT='import sys,os,time; sys.path.insert(0,"/opt/eternalos"); sys.path.insert(0,"/opt/eternalos/tests"); import mkcart
from usbbridge.files import FileService; from usbbridge.gamecheck import GAME_CHECKS; from usbbridge.usbd import GamesSync; from usbbridge.wire import crc32; from games.library import Library
hook = GamesSync(Library("/home/kiosk", "'$AZ'")); svc = FileService({"games": {"path": "/home/kiosk/games"}}, checks=GAME_CHECKS, on_change=hook)
d = mkcart.nds("Tiny Nds"); h, _ = svc.put_begin("games", "ds/tiny.nds", len(d), crc32(d)); svc.put_chunk(h, 0, d); svc.put_end(h)
while hook.running or hook.dirty: time.sleep(0.2)
print("put done")'
gx -t 120 "mkdir -p /home/kiosk/games/ds && python3 -c '$PUT'" | tail -2
check "the .nds is still on the card (DS files are never moved)" '[ "$(gx "ls /home/kiosk/games/ds | wc -l" | tail -1 | tr -d "\r ")" = 1 ]'
TID=$(gx "python3 -c \"import json; print(next(iter(json.load(open('/home/kiosk/state/forwarders.json'))['forwarders'].values()))['title_id'])\"" | tail -1 | tr -d '\r ')
GID=$(gx "python3 -c \"import json; print(next(iter(json.load(open('/home/kiosk/state/games.json'))['games'])))\"" | tail -1 | tr -d '\r ')
echo "forwarder $TID for game $GID"
check "forwarder title installed with a ticket" 'gx "ls $AZ/sdmc/Nintendo*3DS/*/*/title/00040000/$(echo $TID | cut -c9- | tr A-F a-f)/content/00000000.app; ls $AZ/nand/dbs/ticket.db | grep -c $TID" | tail -2 | tr -d "\r" | grep -q "^1$"'
# HOME lists a new title in its files only when a tile is launched (docs/forwarders.md "Folders"), so the folder pass lists it itself (one HOME restart). Filing into the folders is off
# (home_layout.FILE_INTO_FOLDERS): HOME ignores the folder id we write, so the check is that the forwarder is in SaveData.dat and Cache.dat and HOME comes back up.
gx -t 60 'systemctl restart kiosk && echo restarted' | tail -1; sleep 60
gx -t 300 "cd /opt/eternalos && python3 -m games --storage /home/kiosk --azahar $AZ folders --timeout 120" | tail -2
check "HOME's SaveData.dat and Cache.dat list the forwarder (written by the folder pass, HOME does not)" 'gx "python3 /opt/eternalos/tools/home_layout.py listed $AZ $TID" | tail -1 | grep -q True'
sleep 75; python3 tools/guestshot.py $R/ser.sock $SHOTS/forwarders-home.png Virtual-2
echo "screenshot of HOME's bottom panel: $SHOTS/forwarders-home.png (the DS folder tile; the forwarder's icon is the .nds banner's blue)"
# what the tile does: the same request the app sends
gx -t 60 "python3 - <<'PY'
import json, socket
s = socket.socket(socket.AF_UNIX); s.connect('/run/sysbridge.sock')
s.sendall((json.dumps({'id': 1, 'cmd': 'mode.switch', 'mode': 'ds', 'game': '$GID', 'origin': '3ds'}) + '\n').encode()); print(s.makefile().readline())
PY" | tail -1
sleep 30
check "melonDS runs the game from the card" 'gx "pgrep -u kiosk -a melonDS" | grep -q tiny.nds'
[ $FAILED = 0 ] && echo "forwarders-vm: ALL PASS" || { echo "forwarders-vm: FAILURES"; exit 1; }
