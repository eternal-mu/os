#!/bin/bash
# VM check for the games index and 3DS install (docs/games.md): boot the 7-partition test disk (DISK=...), copy a synthetic homebrew cart image (tests/guest/mkcart.py, ours)
# through the usbbridge put path, sync, restart HOME, and check: the title is installed with its ticket, the source file is gone, the index lists it, a save survives uninstall +
# re-copy, and the red tile (the cart's icon is flat red) shows on HOME's bottom panel. Screenshots go to $SHOTS, a private dir outside the repo.
#   ETERNALOS_WORK=<dir under the colima mounts> DISK=<disk-qemu-arm64.qcow2> SHOTS=<private dir> tests/games-vm.sh
# NOT RUN yet (written on a Linux host without the image harness); the host-side equivalent is tests/unit/test_games_library.py::ConnectEndToEnd.
cd "$(dirname "$0")/.." && HERE=$PWD; source host/mac/env.sh
: "${DISK:?DISK=disk-qemu-arm64.qcow2}" "${SHOTS:?SHOTS=<private dir outside the repo>}"
export R=$ETERNALOS_WORK/games-vm; mkdir -p "$R" "$SHOTS"; FAILED=0
case $(cd "$SHOTS" && pwd) in "$HERE"*) echo "SHOTS must be outside the repo"; exit 2;; esac
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
gx() { python3 $HERE/tools/gx.py "$@"; }
AZ=/home/kiosk/.local/share/azahar-emu; TITLE=$AZ/sdmc/Nintendo*3DS/*/*/title/00040000/00dd0001
export DISK; BOOTLINE=$(tools/run-arm64.sh --headless --keep --two-screens | tail -1); echo "$BOOTLINE"
trap 'p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null' EXIT
# mark first boot done so HOME is the foreground, like applets-vm.sh
gx -t 60 'python3 -c "import sys,json; sys.path.insert(0,\"/opt/eternalos/sysbridge\"); import firstboot as f; json.dump({\"schema\": f.STATE_SCHEMA, \"done\": True, \"language_pending\": None}, open(f.DEFAULT_STATE, \"w\"))" && echo marked' | tail -1
# the VM has no USB controller: drive the same FileService put (with the real game checks and the games hook) in a guest process, as the daemon does
PUT='import sys,os,time; sys.path.insert(0,"/opt/eternalos"); sys.path.insert(0,"/opt/eternalos/tests"); import mkcart
from usbbridge.files import FileService; from usbbridge.gamecheck import GAME_CHECKS; from usbbridge.usbd import GamesSync; from usbbridge.wire import crc32; from games.library import Library
hook = GamesSync(Library("/home/kiosk", "'$AZ'")); svc = FileService({"games": {"path": "/home/kiosk/games"}}, checks=GAME_CHECKS, on_change=hook)
d = mkcart.cart(0x0004000000DD0001, "Tiny Hello"); h, _ = svc.put_begin("games", "3ds/tiny.3ds", len(d), crc32(d)); svc.put_chunk(h, 0, d); svc.put_end(h)
while hook.running or hook.dirty: time.sleep(0.2)
print("put done")'
gx -t 120 "mkdir -p /home/kiosk/games/3ds && python3 -c '$PUT'" | tail -2
check "source file is gone after the install" '[ "$(gx "ls /home/kiosk/games/3ds | wc -l" | tail -1 | tr -d "\r ")" = 0 ]'
check "title content and ticket installed" 'gx "ls $TITLE/content/00000000.app $TITLE/content/00000000.tmd; ls $AZ/nand/dbs/ticket.db | grep -c 0004000000DD0001" | tail -3 | tr -d "\r" | grep -q "^1$"'
check "index lists it as installed homebrew" 'gx "python3 -c \"import json; g=json.load(open(\\\"/home/kiosk/state/games.json\\\"))[\\\"games\\\"]; print([(e[\\\"title\\\"], e[\\\"install\\\"][\\\"state\\\"], e[\\\"homebrew\\\"]) for e in g.values()])\"" | tail -1 | grep -q "Tiny Hello.*installed.*True"'
# a save, uninstall, copy again: the save survives (D6)
gx 'for d in '"$TITLE"'; do mkdir -p "$d/data" && echo save > "$d/data/s.sav"; done' >/dev/null   # the glob matches "Nintendo 3DS" (a space): loop, quote
gx -t 60 'cd /opt/eternalos && python3 -m games --storage /home/kiosk --azahar '$AZ' remove $(python3 -c "import json; print(next(iter(json.load(open(\"/home/kiosk/state/games.json\"))[\"games\"])))") && echo removed' | tail -1
gx -t 120 "python3 -c '$PUT'" | tail -1
check "save survived uninstall and reinstall" '[ "$(gx "cat $TITLE/data/s.sav" | tail -1 | tr -d "\r ")" = save ]'
# HOME shows the tile: restart HOME, wait, red (the cart's icon colour) on the bottom panel
gx -t 60 'systemctl restart kiosk && echo restarted' | tail -1
for _ in $(seq 60); do [ "$(gx 'pgrep -u kiosk -x azahar | head -1' | tr -d '\r\n')" != "" ] && break; sleep 3; done; sleep 75
# HOME's first-run notices (theme shop intro, notification list) cover the tile page: Next/Close/OK like applets-vm.sh
tap() { python3 tools/qmp.py $R/qmp.sock mtap gpu0 1 "$1" "$2" >/dev/null; sleep "${3:-5}"; }
tap 0.5 0.81; tap 0.04 0.93; tap 0.75 0.95; tap 0.5 0.95 8
for _ in 1 2 3 4 5 6; do tap 0.02 0.6 3; done
python3 tools/guestshot.py $R/ser.sock $SHOTS/games-bot.png Virtual-2
RED=$(python3 - "$SHOTS/games-bot.png" <<'PY'
import sys
from PIL import Image
im = Image.open(sys.argv[1]).convert("RGB"); c = n = 0
for x in range(0, im.width, 2):
    for y in range(0, im.height, 2):
        r, g, b = im.getpixel((x, y)); n += 1; c += r > 200 and g < 60 and b < 60
print(round(c / n, 4))
PY
)
echo "red fraction on HOME's bottom panel: $RED"
check "HOME shows the red tile" '[ "$(python3 -c "print(1 if $RED > 0.002 else 0)")" = 1 ]'
[ $FAILED = 0 ] && echo "games-vm: ALL PASS" || echo "games-vm: FAILURES"
