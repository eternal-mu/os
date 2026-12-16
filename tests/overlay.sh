#!/bin/bash
# VM check for the quick overlay (Mac: ETERNALOS_WORK=... tests/overlay.sh). One cold boot, the test game started straight from its title:
#   enabled by default -> F12 pauses and draws the panel -> a brightness change reaches sysbridge -> F12 resumes -> the game moves again
#   overlay.enabled=false -> F12 does nothing -> re-enabled -> works again.   Screenshots in $R/shots/ov-*.png (before, during, after, off).
# Keys: QMP qcodes (f12, down, left, ret). The VM has one window (cage), so the overlay draws both halves in it.
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd); export R=${R:-${ETERNALOS_WORK:-$HOME/eternalos/work}}; source "$HERE/tests/lib.sh"
SD=/home/kiosk/.local/share/azahar-emu/sdmc; FAILED=0
key() { python3 $T/qmp.py $R/qmp.sock key "$1" 150; sleep "${2:-1.5}"; }
br() { bridge "$1" | tail -1; }
getv() { br "{\"v\":1,\"cmd\":\"settings.get\",\"key\":\"$1\"}" | jq_ 'd["result"]["value"]'; }
setv() { br "{\"v\":1,\"cmd\":\"settings.set\",\"key\":\"$1\",\"value\":$2}" >/dev/null; }
snap() { TAPWAIT=1 tapseq "ov-$1" >/dev/null; }
# number of pixels that differ clearly between two screenshots
diffpx() { python3 -I -c "
from PIL import Image, ImageChops
a=Image.open('$S/ov-$1.png').convert('L'); b=Image.open('$S/ov-$2.png').convert('L')
print(sum(1 for v in ImageChops.difference(a,b).getdata() if v>24))"; }
game_app() { gx "ls $SD/Nintendo*/*/*/title/00040000/*/content/*.app | grep -v 00d5b100 | head -1"; }
run_game() { gx "mkdir -p /etc/systemd/system/kiosk.service.d; printf '[Service]\nExecStart=\nExecStart=/usr/bin/cage -s -- /opt/azahar/usr/bin/azahar -f \"%s\"\n' \"\$(ls $SD/Nintendo*/*/*/title/00040000/*/content/*.app | grep -v 00d5b100 | head -1)\" > /etc/systemd/system/kiosk.service.d/zz-game.conf; systemctl daemon-reload; systemctl restart kiosk" >/dev/null; sleep ${1:-75}; }
back_home() { gx "rm -f /etc/systemd/system/kiosk.service.d/zz-game.conf; systemctl daemon-reload; systemctl restart kiosk" >/dev/null; }

"$HERE/host/mac/run.sh" --headless --keep | tail -1; sleep 15
check "overlay enabled by default" "[ \"\$(getv overlay.enabled)\" = True ]"
check "the profile reserves f12" "br '{\"v\":1,\"cmd\":\"profile.reserved_keys\"}' | grep -q f12"
setv display.brightness 100
run_game 75
snap before; sleep 3; snap before2
check "game running: frames advance (before vs 3 s later)" "[ \$(diffpx before before2) -gt 200 ]"

key f12 3; snap during; sleep 4; snap during2
check "F12 draws the panel over the picture" "[ \$(diffpx before during) -gt 40000 ]"
check "paused: nothing moves behind the panel (4 s apart)" "[ \$(diffpx during during2) -lt 300 ]"
# Quick Settings page 1: Resume, Save, Load, Fast forward; Down x5 = Brightness (page 2, second row)
for i in 1 2 3 4 5; do key down 0.8; done
snap rows
key left 2; snap changed
check "brightness lowered through sysbridge (100 -> 75)" "[ \"\$(getv display.brightness)\" = 75 ]"
key right 1.5
check "brightness back to 100" "[ \"\$(getv display.brightness)\" = 100 ]"
key f12 4; snap after; sleep 3; snap after2
check "F12 closes the panel" "[ \$(diffpx during after) -gt 40000 ]"
check "game resumed: frames advance again" "[ \$(diffpx after after2) -gt 200 ]"

setv overlay.enabled false; sleep 3
key f12 3; snap off; sleep 3; snap off2
check "disabled: F12 does nothing (game keeps moving)" "[ \$(diffpx off off2) -gt 200 ]"
setv overlay.enabled true; sleep 3
key f12 3; snap again
check "re-enabled: F12 opens it again (no restart)" "[ \$(diffpx off again) -gt 40000 ]"
key f12 2
echo "screenshots: $S/ov-before.png ov-during.png ov-rows.png ov-changed.png ov-after.png ov-off.png ov-again.png"
back_home
[ $FAILED = 0 ] && echo "overlay: ALL PASS" || echo "overlay: FAILURES"
vm_down; exit $FAILED
