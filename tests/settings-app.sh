#!/bin/bash
# VM check for the ds-os settings app (3DS homebrew) + the Azahar eos:sb service.   host/mac:  ETERNALOS_WORK=... tests/settings-app.sh
#   A. scripted round trip (selftest mode): the app sends requests through eos:sb, replies land in sdmc:/eternalos-selftest.out
#   B. UI: start installed app, Screen page, top screen -> Fill; sysbridge holds "fill" and the top picture widens; START back to HOME; screenshot
# Needs the image built with the app installed (host/mac/build.sh). Keys are the Azahar keyboard defaults (A=a, d-pad t/f/g/h, START=m).
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd); export R=${R:-${ETERNALOS_WORK:-$HOME/eternalos/work/sh}}; source "$HERE/tests/lib.sh"
SD=/home/kiosk/.local/share/azahar-emu/sdmc; FAILED=0
key() { python3 $T/qmp.py $R/qmp.sock key "$1" 150; sleep "${2:-3}"; }
br() { bridge "$1" | tail -1; }
getv() { br "{\"v\":1,\"cmd\":\"settings.get\",\"key\":\"$1\"}" | jq_ 'd["result"]["value"]'; }
# width in px of the non-black part of the top screen row y=200 (1280x800 window; the stacked top screen is centred)
topw() { python3 -c "
from PIL import Image
im=Image.open('$S/$1.png').convert('RGB'); xs=[x for x in range(1280) if sum(im.getpixel((x,200)))>90]; print(max(xs)-min(xs) if xs else 0)"; }
dark_bar() { python3 -c "
from PIL import Image
r,g,b=Image.open('$S/$1.png').convert('RGB').getpixel((640,20)); print('bar' if r<80 and g<80 and b<80 else 'no')"; }

vm_up_mac() { "$HERE/host/mac/run.sh" --headless --keep | tail -1; sleep 15; }
# Start the app straight from its title (kiosk drop-in: azahar -f <app .app>), or put HOME back. Navigating HOME's icon pages by keys is too
# timing-fragile under llvmpipe to automate; the HOME launch itself was checked by hand (docs/settings-app.md, "Checked in the VM").
app_path() { gx "ls $SD/Nintendo*/*/*/title/00040000/00d5b100/content/*.app" | tail -1; }
run_app() { gx "mkdir -p /etc/systemd/system/kiosk.service.d; printf '[Service]\nExecStart=\nExecStart=/usr/bin/cage -s -- /opt/azahar/usr/bin/azahar -f \"%s\"\n' \"\$(ls $SD/Nintendo*/*/*/title/00040000/00d5b100/content/*.app | tail -1)\" > /etc/systemd/system/kiosk.service.d/zz-app.conf; systemctl daemon-reload; systemctl restart kiosk" >/dev/null; sleep ${1:-45}; }
back_home() { gx "rm -f /etc/systemd/system/kiosk.service.d/zz-app.conf; systemctl daemon-reload; systemctl restart kiosk" >/dev/null; sleep 40; }

vm_up_mac
br '{"v":1,"cmd":"settings.set","key":"screen.top.mode","value":"original"}' >/dev/null
check "app installed in the guest" "gx 'ls $SD/Nintendo*/*/*/title/00040000/00d5b100/content/*.tmd' | grep -q tmd"

# A. selftest round trip: the app reads the requests, sends each through eos:sb to sysbridge, writes the replies, exits
gx "rm -f $SD/eternalos-selftest.out; printf '%s\n' '{\"v\":1,\"cmd\":\"about.get\"}' '{\"v\":1,\"cmd\":\"settings.set\",\"key\":\"screen.top.mode\",\"value\":\"integer\"}' '{\"v\":1,\"cmd\":\"settings.get\",\"key\":\"screen.top.mode\"}' > $SD/eternalos-selftest; chown kiosk: $SD/eternalos-selftest" >/dev/null
run_app 60
OUT=$(gx "cat $SD/eternalos-selftest.out 2>/dev/null")
check "selftest: 3 replies through eos:sb, all ok" "[ \$(echo \"\$OUT\" | grep -c '\"ok\": true') -ge 3 ]"
check "selftest: the set reached sysbridge" "[ \"\$(getv screen.top.mode)\" = integer ]"
echo "$OUT" | cut -c1-160

# B. UI: Screen page, top screen Original -> Fill
br '{"v":1,"cmd":"settings.set","key":"screen.top.mode","value":"original"}' >/dev/null
run_app 60
tapseq ui-pages >/dev/null
check "app UI is up (Void dark background)" "[ \"\$(dark_bar ui-pages)\" = bar ]"
W0=$(topw ui-pages)
key g 4; key h 4; key a 6                            # Screen page
key a 4; key g 4; key a 8                            # Upper Screen: Original -> Fill, OK
tapseq ui-fill >/dev/null; W1=$(topw ui-fill)
check "sysbridge screen.top.mode == fill" "[ \"\$(getv screen.top.mode)\" = fill ]"
check "picture changed (top width $W0 -> $W1)" "[ $W1 -gt $W0 ]"
check "azahar log shows the display service ticking" "gx \"grep -a 'EternalOS:' /home/kiosk/.local/share/azahar-emu/log/azahar_log.txt | tail -50\" | grep -q resolution"
br '{"v":1,"cmd":"settings.set","key":"screen.top.mode","value":"original"}' >/dev/null
back_home; tapseq ui-home >/dev/null
echo "screenshots: $S/ui-pages.png $S/ui-fill.png $S/ui-home.png"
[ $FAILED = 0 ] && echo "settings-app: ALL PASS" || echo "settings-app: FAILURES"
vm_down; exit $FAILED
