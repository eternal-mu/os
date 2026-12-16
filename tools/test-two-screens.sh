#!/bin/bash
# Two-screen VM test: cold boot reaches HOME with the top screen on output 1 and the bottom on output 2; a tap on the bottom
# panel's touch device lands on the matching 3DS touch point; a tap on the top panel's does nothing. Screenshots go to $S.
#   R=<build root> [IMG=<image>] [S=<shots dir>] tools/test-two-screens.sh        (run through the build wrapper)
# HOME targets: the selected title sits mid-row; the System Settings icon is its left neighbour (0.24,0.69 of the bottom
# panel), the title's icon sits at 0.5,0.69 (the row does not scroll) (0.5,0.69). Selecting an icon
# changes the speech bubble above the row (box 130,90..510,230 of the 640x480 panel).
set -uo pipefail
R=${R:-/mnt/build/eternalos}; HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd); S=${S:-$R/shots}; mkdir -p "$S"
TOP=${TOP:-Virtual-1}; BOT=${BOT:-Virtual-2}; BUBBLE="130 90 510 230"; fail=0
q() { python3 $HERE/qmp.py $R/qmp.sock "$@"; }
shot() { python3 $HERE/guestshot.py $R/ser.sock "$S/$1.png" "$2"; }
ok() { if [ "$2" = 0 ]; then echo "PASS $1"; else echo "FAIL $1"; fail=1; fi; }
out=$(${RUN:-$HERE/../run.sh} --headless --keep --two-screens) || { echo "$out"; echo "FAIL boot to HOME"; exit 1; }
echo "$out" | head -1; echo "PASS boot to HOME"
sleep 6
shot ts-top $TOP; shot ts-bottom $BOT; shot ts-b0 $BOT
python3 $HERE/check_screens.py top $S/ts-top.png $S/ts-bottom.png; ok "top screen on $TOP, bottom screen on $BOT" $?
c=$(python3 $HERE/ser.py $R/ser.sock 'eternalos-ctl /usr/local/bin/eternalos-inputs --check' 15 | grep -o 'INPUTS ignored=[0-9/]*' | tail -1); echo "$c"
[ "$c" = "INPUTS ignored=1/1" ]; ok "top panel's touch device disabled in the compositor" $?
q mtap gpu0 1 0.24 0.69; sleep 3; shot ts-b1 $BOT
n=$(python3 $HERE/check_screens.py diff $S/ts-b0.png $S/ts-b1.png $BUBBLE); echo "tap on Settings icon: $n bubble pixels changed"; [ "$n" -gt 2000 ]; ok "bottom tap on the Settings icon selects it" $?
q mtap gpu0 1 0.5 0.69; sleep 3; shot ts-b2 $BOT
n=$(python3 $HERE/check_screens.py diff $S/ts-b0.png $S/ts-b2.png $BUBBLE); echo "tap back on the title icon: $n bubble pixels differ from the start"; [ "$n" -lt 500 ]; ok "bottom tap on the title icon selects it again" $?
q ptap gpu0 0 0.24 0.69; q ptap gpu0 0 0.5 0.5; sleep 3; shot ts-b3 $BOT
n=$(python3 $HERE/check_screens.py diff $S/ts-b2.png $S/ts-b3.png $BUBBLE); echo "top-panel taps (on the title row and the Settings icon spot): $n bubble pixels changed"; [ "$n" -lt 500 ]; ok "tap on the top panel does nothing" $?
q cmd '{"name":"quit"}' >/dev/null || true
for _ in $(seq 1 50); do pgrep -x -F $R/qemu.pid >/dev/null 2>&1 || break; sleep 0.2; done
exit $fail
