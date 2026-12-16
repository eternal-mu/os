#!/bin/bash
# VM check for the real 3DS HOME cycle (Mac: ETERNALOS_WORK=... tests/home-cycle.sh). The HOME Menu is the boot title, the test game is started from
# its tile, and the applet manager runs the whole cycle:
#   a. HOME press during play -> the game is suspended (its picture is the dimmed capture on the top screen, frozen) and HOME shows on both screens
#   b. Resume (tap, then HOME press again) -> the game continues and its picture moves again
#   c. HOME + Close + OK -> the game exits (exit notice, signal 0xA), HOME is responsive, the tile is not "suspended" any more
#   d. the test game is started again from HOME and runs
# Evidence: screenshots in $R/shots/hc-*.png (means of the top/bottom screen, frame differences) and the APT lines in azahar_log.txt
# (PrepareToJumpToHomeMenu, JumpToHomeMenu, signals 0xB/0xC/0xA, PrepareToCloseApplication, CloseApplication). The HOME press is the keyboard binding
# of the HOME button (qcode b), the same input the overlay's "Return to HOME" injects (HID input override, see tests/overlay.sh, docs/overlay.md).
# HOME blocked by a game (saving) is not tested: no reachable blocked moment, see docs/overlay.md "HOME cycle".
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd); export R=${R:-${ETERNALOS_WORK:-$HOME/eternalos/work}}; source "$HERE/tests/lib.sh"
LOG=/home/kiosk/.local/share/azahar-emu/log/azahar_log.txt; FAILED=0

tap() { python3 $T/qmp.py $R/qmp.sock tap "$1" "$2"; sleep "${3:-1.5}"; }
key() { python3 $T/qmp.py $R/qmp.sock key "$1" 200; sleep "${2:-1.5}"; }
snap() { TAPWAIT=0.5 tapseq "hc-$1" >/dev/null; }
# mean grey of a screen in a 640x480 shot: top = x 119..520, y 0..240; bottom = x 160..480, y 240..480
mean() { python3 -c "
from PIL import Image, ImageStat
b={'top':(119,0,520,240),'bot':(160,240,480,480)}['$2']; print(round(ImageStat.Stat(Image.open('$S/hc-$1.png').convert('L').crop(b)).mean[0]))"; }
# pixels that differ clearly (> 12 of 255) between two shots in the top screen
topdiff() { python3 -c "
from PIL import Image, ImageChops
a,b=[Image.open('$S/hc-%s.png'%n).convert('L').crop((119,30,520,200)) for n in ('$1','$2')]
print(sum(ImageChops.difference(a,b).histogram()[13:]))"; }
# HOME's tab strip (icon row on the bottom screen) is 216 grey on a clean tile page and dimmed (< 190) under any dialog or notice
strip() { python3 -c "
from PIL import Image, ImageStat
print(round(ImageStat.Stat(Image.open('$S/hc-$1.png').convert('L').crop((160,246,480,272))).mean[0]))"; }
popup() { [ "$(strip "$1")" -lt 190 ] && echo 1 || echo 0; }
homebot() { s=$(strip "$1"); [ "$s" -ge 210 ] && [ "$s" -le 222 ]; }
alog() { gx "grep -a 'Service.APT' $LOG | grep -a '$1' | wc -l"; }
# HOME's first-run notices (theme tutorial, "new notification", "software suspended"): B then A until the tab strip is clean
clear_popups() { local i; for i in 1 2 3 4 5 6; do snap pp; [ "$(popup pp)" = 0 ] && return 0; key s 2; snap pp; [ "$(popup pp)" = 0 ] && return 0; key a 2.5; done; }
# A through the game's first-run dialogs until it idles on a moving scene with a lit bottom screen (file select / title)
settle_game() { local i; for i in $(seq 14); do snap g1; sleep 2; snap g2; [ "$(topdiff g1 g2)" -gt 3000 ] && [ "$(mean g1 top)" -gt 100 ] && [ "$(mean g1 bot)" -gt 100 ] && return 0; key a 2; done; return 1; }
# a HOME press; when HOME came up (top screen dimmed) its first-run notices are cleared
home_press() { key b 5; snap hp; if [ "$(mean hp top)" -lt $((PLAYTOP * 7 / 10)) ]; then clear_popups; fi; }
"$HERE/host/mac/run.sh" --headless --keep | tail -1
# 1. APT debug lines are what the checks read; HOME shows its notices (theme tutorial, "new notification") over the first minute
gx "sed -i 's|^log_filter=.*|log_filter=*:Info Service.APT:Debug|; s|^log_filter.default=true|log_filter\\\\default=false|' /home/kiosk/.config/azahar-emu/qt-config.ini; systemctl restart kiosk" >/dev/null
sleep 30; clear_popups
snap home0
check "HOME Menu is up (clean tile page)" "homebot home0"
# the tiles page 3 at a time with the right arrow (the D-pad drops presses under llvmpipe): card slot -> 4 pages -> ds-os settings, then its right neighbour
for i in 1 2 3 4; do clear_popups; tap 939 604 2.5; done
clear_popups; tap 808 673 2.5
clear_popups
key a 7; key a 9                        # unwrap (the new title is a gift on a fresh image), Open
check "the test game was launched from its HOME tile" "[ \$(gx \"grep -a 'PrepareToStartApplication' $LOG | grep -ac 'title_id=0X400000007AE00'\") -ge 1 ]"
[ $FAILED = 0 ] || { echo "home-cycle: wrong tile or no HOME, stopping (screenshots $S/hc-*.png)"; vm_down; exit 1; }
sleep 8
settle_game; check "test game runs and its picture moves" "[ \$? = 0 ]"
snap play; PLAYTOP=$(mean play top)
J0=$(alog PrepareToJumpToHomeMenu)

# a. HOME press during play
home_press; sleep 1; snap sus1; sleep 3; snap sus2
check "a: APT PrepareToJumpToHomeMenu + JumpToHomeMenu ran" "[ \$(alog JumpToHomeMenu) -gt $J0 ] && [ \$(alog PrepareToJumpToHomeMenu) -gt $J0 ]"
check "a: top screen shows the dimmed capture (game picture replaced by HOME)" "[ \$(mean sus1 top) -lt \$((PLAYTOP * 7 / 10)) ]"
check "a: HOME tile page on the bottom screen" "homebot sus2"
check "a: the game's frame is frozen (capture identical 3 s apart)" "[ \$(topdiff sus1 sus2) -lt 300 ]"

# b. Resume by touch (tile page: Resume button bottom right), then by a second HOME press
tap 825 781 5; snap res1; sleep 3; snap res2
check "b: Resume (tap): the game's picture is back" "[ \$(mean res1 top) -gt \$((PLAYTOP * 7 / 10)) ]"
check "b: Resume (tap): frames advance again" "[ \$(topdiff res1 res2) -gt 1500 ]"
home_press; snap sus3; key b 5; snap res3; sleep 3; snap res4
check "b: HOME press again suspends, HOME press once more resumes with frames advancing" "[ \$(mean sus3 top) -lt \$((PLAYTOP * 7 / 10)) ] && [ \$(mean res3 top) -gt \$((PLAYTOP * 7 / 10)) ] && [ \$(topdiff res3 res4) -gt 1500 ]"

# c. HOME, Close, OK
C0=$(alog 'CloseApplication')
home_press; tap 384 781 3; snap cls1       # Close (bottom left)
check "c: Close asks first (white confirm box)" "[ \$(popup cls1) = 1 ]"
key a 8; snap cls2; sleep 3; snap cls3
check "c: exit notice reached the game (OrderToCloseApplication, CloseApplication ran)" "[ \$(alog 'CloseApplication') -gt $C0 ] && [ \$(alog OrderToCloseApplication) -ge 1 ]"
check "c: HOME stays up on both screens, no suspended capture" "[ \$(mean cls3 top) -gt 170 ] && homebot cls3"
check "c: Azahar still running (no crash, no hang)" "[ -n \"\$(gx 'pgrep -x azahar | head -1')\" ]"

# d. start it again
S0=$(gx "grep -a 'StartApplication' $LOG | wc -l")
key a 12
check "d: the test game starts again from HOME" "[ \$(gx \"grep -a 'StartApplication' $LOG | wc -l\") -gt $S0 ]"
settle_game; check "d: and its picture moves" "[ \$? = 0 ]"

echo "screenshots: $S/hc-*.png"
[ $FAILED = 0 ] && echo "home-cycle: ALL PASS" || echo "home-cycle: FAILURES"
vm_down; exit $FAILED
