#!/bin/bash
# VM check for our own applets on the shared image (docs/image.md "Applets"): boot the 7-partition test disk (DISK=...), let first boot install the
# EternalOS Settings app from the system image into the data partition, mark the setup wizard done, let HOME start, and check the tile: first page of HOME's grid
# (eternalos-home-layout.service, docs/image.md "Applets: where HOME shows the tile"), our icon when unwrapped, and D-pad left + A + A opens the app. Screenshots go to $SHOTS, which must be
# a private dir outside the repo (HOME shows the user's own titles). Needs the user's 3DS files in the disk's data partition (image/build-data.sh).
#   ETERNALOS_WORK=<dir under the colima mounts> DISK=<disk-qemu-arm64.qcow2> SHOTS=<private dir> tests/applets-vm.sh
cd "$(dirname "$0")/.." && HERE=$PWD; source host/mac/env.sh
: "${DISK:?DISK=disk-qemu-arm64.qcow2}" "${SHOTS:?SHOTS=<private dir outside the repo>}"
export R=$ETERNALOS_WORK/applets-vm; mkdir -p "$R" "$SHOTS"; FAILED=0
case $(cd "$SHOTS" && pwd) in "$HERE"*) echo "SHOTS must be outside the repo"; exit 2;; esac
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
gx() { python3 $HERE/tools/gx.py "$@"; }
source tests/vm-wait.sh
SD=/home/kiosk/.local/share/azahar-emu/sdmc
export DISK; BOOTLINE=$(tools/run-arm64.sh --headless --keep --two-screens | tail -1); echo "$BOOTLINE"
trap 'p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null' EXIT
check "boot marker printed (splash ran, firstframe saw the first frame)" 'echo "$BOOTLINE" | grep -q "power-on to first HOME frame"'
# one line per output per compositor start: a kiosk restart (this script does one) logs each output again, so count the distinct outputs, and any modeset fails
check "splash handed over to sway on both panels (adopted, no modeset)" '[ "$(gx "journalctl -b -o cat | grep \"splash handoff\" | grep -vc \" adopted\"" | tail -1 | tr -d "\r")" = 0 ] && [ "$(gx "journalctl -b -o cat | grep \"splash handoff .* adopted\" | cut -d\" \" -f3 | sort -u | wc -l" | tail -1 | tr -d "\r")" = 2 ]'
check "eternalos-applets.service installed the settings app on first boot" 'gx "systemctl is-failed eternalos-applets.service; ls $SD/Nintendo*/*/*/title/00040000/00d5b100/content/*.tmd" | tail -2 | grep -q tmd'
check "install stamp records the build the image ships" '[ "$(gx "python3 -c \"import json; print(list(json.load(open(\\\"/home/kiosk/.local/share/azahar-emu/eternalos-applets.json\\\")).values())[0] == json.load(open(\\\"/usr/share/eternalos/applets/3ds/manifest.json\\\"))[\\\"titles\\\"][0][\\\"sha256\\\"])\"" | tail -1 | tr -d "\r")" = True ]'
gx -t 60 'python3 -c "import sys,json; sys.path.insert(0,\"/opt/eternalos/sysbridge\"); import firstboot as f; json.dump({\"schema\": f.STATE_SCHEMA, \"done\": True, \"language_pending\": None}, open(f.DEFAULT_STATE, \"w\"))" && systemctl restart kiosk && echo marked' | tail -1
# HOME starts and writes Launcher.dat; eternalos-home-layout.service then primes the layout and restarts HOME once (stamp "home_layout" in eternalos-applets.json)
vm_home_or_exit applets-vm 120   # bounded: SKIP without the 3DS system files, FAIL when they are there
STAMPED=0
for _ in $(seq 100); do STAMPED=$(gx 'grep -c "\"primed\"" /home/kiosk/.local/share/azahar-emu/eternalos-applets.json' | tail -1 | tr -d '\r\n '); [ "$STAMPED" = 1 ] && break; sleep 5; done; echo "layout stamp primed: $STAMPED"
check "eternalos-home-layout.service primed HOME's layout once after HOME's first start" '[ "$STAMPED" = 1 ]'
sleep 75
shot() { python3 tools/guestshot.py $R/ser.sock $SHOTS/$1-top.png Virtual-1 && python3 tools/guestshot.py $R/ser.sock $SHOTS/$1-bot.png Virtual-2; }
tap() { python3 tools/qmp.py $R/qmp.sock mtap gpu0 1 "$1" "$2" >/dev/null; sleep "${3:-5}"; }       # a tap on the bottom panel, fractions of it
key() { python3 tools/qmp.py $R/qmp.sock key "$1" 250 >/dev/null; sleep "${2:-5}"; }
# purple (our icon) as a fraction of a box of a 640x480 panel shot; the icon is ours, so matching it is fine
purple() { python3 - "$@" <<'PY'
import sys
from PIL import Image
im = Image.open(sys.argv[1]).convert("RGB"); x0, y0, x1, y1 = map(int, sys.argv[2:6]); c = n = 0
for x in range(x0, x1):
    for y in range(y0, y1):
        r, g, b = im.getpixel((x, y)); n += 1; c += b > 110 and 30 < r < 190 and g < 110 and b - g > 70
print(round(c / n, 3))
PY
}
# HOME's first-run notices (theme shop intro, notification list) and "new software" (the user's own title): Next, X, Close, OK; then the first page
tap 0.5 0.81; tap 0.04 0.93; tap 0.75 0.95; tap 0.5 0.95 8
for _ in 1 2 3 4 5 6; do tap 0.02 0.6 3; done
shot home1
# the keyboard (the VM's stand-in for the pad) goes to the focused window: focus the top window, then D-pad left (F), A unwraps, A opens
gx "export XDG_RUNTIME_DIR=/run/user/\$(id -u kiosk); export SWAYSOCK=\$(ls \$XDG_RUNTIME_DIR/sway-ipc*); swaymsg '[title=\"^Azahar [0-9a-f]\"] focus'" >/dev/null
key f 4; shot home2
key a 8; shot home3
TILE=$(purple $SHOTS/home3-bot.png 70 280 200 400); OTHERS=$(for b in "200 280 330 400" "330 280 460 400" "460 280 640 400"; do purple $SHOTS/home3-bot.png $b; done | sort -n | tail -1); TOPP=$(purple $SHOTS/home3-top.png 0 48 640 432)
echo "purple: first tile $TILE, other tiles (max) $OTHERS, top screen $TOPP"
check "our icon is the first tile of HOME's first page (purple $TILE in the tile, $OTHERS in the others) and on the top screen ($TOPP)" 'python3 -c "import sys; t,o,p=map(float,sys.argv[1:]); sys.exit(0 if t>0.02 and o<0.005 and p>0.01 else 1)" $TILE $OTHERS $TOPP'
key a 30; shot app
check "A on the tile opens the settings app (Azahar loads title 0004000000D5B100)" 'gx "grep -c \"Program ID: 0004000000D5B100\" /home/kiosk/.local/share/azahar-emu/log/azahar_log.txt" | tail -1 | tr -d "\r" | grep -qv "^0$"'
lit() { python3 - "$@" <<'PY'
import sys
from PIL import Image
im = Image.open(sys.argv[1]).convert("RGB")
print(round(sum(1 for x in range(0, im.width, 8) for y in range(0, im.height, 8) if sum(im.getpixel((x, y))) > 90) / ((im.width // 8) * (im.height // 8)), 2))
PY
}
LT=$(lit $SHOTS/app-top.png); LB=$(lit $SHOTS/app-bot.png); echo "lit fraction app-top $LT app-bot $LB"
check "the settings UI shows (both screens lit: $LT / $LB)" 'python3 -c "import sys; sys.exit(0 if float(sys.argv[1])>0.05 and float(sys.argv[2])>0.05 else 1)" $LT $LB'
# the HOME "menu" exception (Azahar's error dialog after HOME dies): any fatal/ErrDisp/abort line in Azahar's log (the Critical graphics-API/audio lines are benign VM noise) is shown and fails the run
EXC=$(gx "grep -iE 'fatal|errdisp|unhandled|undefined instruction|data abort|prefetch abort|ERR:f' /home/kiosk/.local/share/azahar-emu/log/azahar_log.txt /home/kiosk/.local/share/azahar-emu/log/azahar_log.old.txt 2>/dev/null | cut -c1-240 | head -6" | tr -d '\r'); [ -z "$EXC" ] || echo "$EXC"
check "no fatal/abort lines in Azahar's log (HOME menu exception)" '[ -z "$EXC" ]'
[ $FAILED = 0 ] && echo "applets-vm: ALL PASS" || { echo "applets-vm: FAILURES"; exit 1; }
