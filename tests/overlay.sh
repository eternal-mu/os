#!/bin/bash
# VM check for the quick overlay (Mac: ETERNALOS_WORK=... tests/overlay.sh). One cold boot, the test game started straight from its title:
#   enabled by default -> bridge overlay.toggle pauses and draws the panel -> a brightness change reaches sysbridge -> toggle resumes -> the game reacts again
#   overlay.enabled=false -> toggle does nothing -> re-enabled -> works again.   Screenshots in $R/shots/ov-*.png (before, during, after, off).
# Trigger: sysbridge overlay.toggle (the buttons daemon sends it on HOME held 1 s). Keys: QMP qcodes (down, left, a). The VM has one window (cage), so the overlay draws both halves in it.
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd); export R=${R:-${ETERNALOS_WORK:-$HOME/eternalos/work}}; source "$HERE/tests/lib.sh"
SD=/home/kiosk/.local/share/azahar-emu/sdmc; FAILED=0
key() { python3 $T/qmp.py $R/qmp.sock key "$1" 150; sleep "${2:-1.5}"; }
br() { bridge "$1" | tail -1; }
getv() { br "{\"v\":1,\"cmd\":\"settings.get\",\"key\":\"$1\"}" | jq_ 'd["result"]["value"]'; }
setv() { br "{\"v\":1,\"cmd\":\"settings.set\",\"key\":\"$1\",\"value\":$2}" >/dev/null; }
snap() { TAPWAIT=1 tapseq "ov-$1" >/dev/null; }
# number of pixels that differ clearly between two screenshots (ImageMagick; fuzz 10%)
diffpx() { compare -metric AE -fuzz 10% "$S/ov-$1.png" "$S/ov-$2.png" null: 2>&1 | grep -oE '^[0-9]+' | head -1; }
toggle() { br '{"v":1,"cmd":"overlay.toggle"}' >/dev/null; sleep "${1:-3}"; }
game_app() { gx "ls $SD/Nintendo*/*/*/title/00040000/*/content/*.app | grep -v 00d5b100 | head -1"; }
run_game() { gx "mkdir -p /etc/systemd/system/kiosk.service.d; printf '[Service]\nExecStart=\nExecStart=/usr/bin/cage -s -- /opt/azahar/usr/bin/azahar -f \"%s\"\n' \"\$(ls $SD/Nintendo*/*/*/title/00040000/*/content/*.app | grep -v 00d5b100 | head -1)\" > /etc/systemd/system/kiosk.service.d/zz-game.conf; systemctl daemon-reload; systemctl restart kiosk" >/dev/null; sleep ${1:-75}; }
back_home() { gx "rm -f /etc/systemd/system/kiosk.service.d/zz-game.conf; systemctl daemon-reload; systemctl restart kiosk" >/dev/null; }

"$HERE/host/mac/run.sh" --headless --keep | tail -1; sleep 15
check "overlay enabled by default" "[ \"\$(getv overlay.enabled)\" = True ]"
setv display.brightness 100
run_game 75
snap before

toggle 3; snap during; sleep 3; snap during2
check "overlay.toggle draws the panel over the picture" "[ \$(diffpx before during) -gt 40000 ]"
check "panel is steady (4 s apart)" "[ \$(diffpx during during2) -lt 300 ]"
# Quick Settings page 1: Resume, Save, Load, Fast forward; Down x5 = Brightness (page 2, second row)
for i in 1 2 3 4 5; do key down 0.8; done
snap rows
key left 2; snap changed
check "brightness lowered through sysbridge (100 -> 75)" "[ \"\$(getv display.brightness)\" = 75 ]"
key right 1.5
check "brightness back to 100" "[ \"\$(getv display.brightness)\" = 100 ]"
toggle 4; snap after
check "toggle closes the panel (picture is back)" "[ \$(diffpx before after) -lt 3000 ]"
key a 3; snap moved
check "game resumed: it reacts to input again (A advances the title)" "[ \$(diffpx after moved) -gt 3000 ]"

setv overlay.enabled false; sleep 3
snap pre-off
toggle 3; snap off
check "disabled: overlay.toggle does nothing" "[ \$(diffpx pre-off off) -lt 3000 ]"
setv overlay.enabled true; sleep 3
toggle 3; snap again
check "re-enabled: toggle opens it again (no restart)" "[ \$(diffpx off again) -gt 40000 ]"
toggle 2
echo "screenshots: $S/ov-before.png ov-during.png ov-rows.png ov-changed.png ov-after.png ov-off.png ov-again.png"
back_home
[ $FAILED = 0 ] && echo "overlay: ALL PASS" || echo "overlay: FAILURES"
vm_down; exit $FAILED
