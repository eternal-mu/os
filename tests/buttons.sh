#!/bin/bash
# System keys end to end in the VM: QMP input-send-event on the virtio keyboard -> /dev/input -> buttons.service (profile "qemu",
# devices/qemu/buttons.toml: F9 HOME, F10 power, F11 screenshot, F12 overlay, VOLUME keys) -> sysbridge / Azahar.
# Needs the image synced with tools/imgsync.sh (buttons.service + devices/). Runs in the Linux VM only (KVM); not run on mac.
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
key() { python3 tools/qmp.py $R/qmp.sock key "$1" "${2:-120}"; sleep "${3:-1.5}"; }
blog() { gx -t 30 "journalctl -u buttons --no-pager | grep -c 'action $1'" | tail -1 | tr -d '\r'; }
bget() { bridge "{\"id\":1,\"cmd\":\"$1\"$2}" | tail -1; }
topmean() { convert $R/shots/$1-s.png -crop 400x230+80+10 +repage -colorspace Gray -scale 1x1 -format '%[fx:int(mean*255)]' info:; }
vm_up; sleep 8
# the image must not be in the first-boot wizard (an image prepared by tests/firstboot.sh is: the top screen is then the setup screen, not HOME,
# and the power-menu check below reads 47 -> 47): mark setup done in the guest and restart the kiosk onto HOME
if [ "$(gx -t 60 'python3 /opt/eternalos/sysbridge/firstboot.py phase' | tail -1 | tr -d '\r')" != home ]; then
  gx -t 60 'mkdir -p /var/lib/eternalos; printf "{\"schema\":1,\"done\":true,\"language_pending\":null}" > /var/lib/eternalos/firstboot.json; systemctl restart kiosk' >/dev/null
  for _ in $(seq 90); do gx -t 30 'test -e /run/eternalos/home-frame || { pgrep -x azahar >/dev/null && [ "$(cat /run/eternalos/phase)" = home ]; }' >/dev/null 2>&1 && break; sleep 2; done; sleep 20
fi
PL=$(gx -t 30 "journalctl -u buttons --no-pager | grep 'profile'" | tail -1)
check "buttons.service picked the qemu profile ($PL)" 'echo "$PL" | grep -q "profile qemu"'
# HOME: injects Azahar's Home key (B) through the virtual keyboard
AZ=$(gx -t 30 'pgrep -n -x azahar' | tail -1 | tr -d '\r'); key f9
check "HOME key -> action home, Azahar alive" '[ "$(blog home)" -ge 1 ] && [ "$(gx -t 30 "pgrep -n -x azahar" | tail -1 | tr -d "\r")" = "$AZ" ]'
# HOME held 1 s = overlay (no HOME Menu); HOME + F8 (stand-in for R) = screenshot, no overlay, no HOME tap
H0=$(blog home); O0=$(bget overlay.state | jq_ 'd["result"]["toggles"]'); key f9 1500 1.5
O1=$(bget overlay.state | jq_ 'd["result"]["toggles"]'); H1=$(blog home)
check "HOME held 1.5 s -> overlay.toggle, not HOME ($O0 -> $O1, home $H0 -> $H1)" '[ "$O1" = $((O0+1)) ] && [ "$H1" = "$H0" ]'
gx -t 30 'find /storage/eternalos/screenshots -name "*.png" -delete 2>/dev/null; true' >/dev/null; key f9,f8 300 4
O2=$(bget overlay.state | jq_ 'd["result"]["toggles"]'); H2=$(blog home)
NS=$(gx -t 30 'ls /storage/eternalos/screenshots/*.png | wc -l' | tail -1 | tr -d '\r')
check "HOME + F8 -> one screenshot, no overlay, no HOME (png $NS, overlay $O1 -> $O2, home $H1 -> $H2)" '[ "$NS" = 1 ] && [ "$O2" = "$O1" ] && [ "$H2" = "$H1" ]'
# volume: settings follow the keys (step 5)
bget settings.set ',"key":"audio.mute","value":false' >/dev/null; bget settings.set ',"key":"audio.volume","value":50' >/dev/null
key volumeup; V1=$(bget settings.get ',"key":"audio.volume"' | jq_ 'd["result"]["value"]')
key volumedown 120 1; key volumedown; V2=$(bget settings.get ',"key":"audio.volume"' | jq_ 'd["result"]["value"]')
check "volume up then 2x down: 55 then 45 (got $V1, $V2)" '[ "$V1" = 55 ] && [ "$V2" = 45 ]'
# overlay key: the bridge call only (overlay UI may not be merged)
O0=$(bget overlay.state | jq_ 'd["result"]["toggles"]'); key f12; O1=$(bget overlay.state | jq_ 'd["result"]["toggles"]')
check "overlay key -> overlay.toggle ($O0 -> $O1)" '[ "$O1" = $((O0+1)) ]'
# screenshot: a PNG of the whole layout (both 3DS screens) appears
gx -t 30 'find /storage/eternalos/screenshots -name "*.png" -delete 2>/dev/null; true' >/dev/null; key f11 120 4
SH=$(gx -t 30 'python3 -c "
import glob,struct
f=sorted(glob.glob(\"/storage/eternalos/screenshots/*.png\"))
d=open(f[0],\"rb\").read() if f else b\"\"
print(len(f), *(struct.unpack(\">II\", d[16:24]) if d[:4]==b\"\\x89PNG\" else (0,0)), len(d))"' | tail -1 | tr -d '\r')
read -r SN SW SHH SB < <(echo "$SH" | awk '{print $(NF-3),$(NF-2),$(NF-1),$NF}')   # not set --: check() eval sees its own $1..
check "screenshot key saved one PNG of both screens in /storage/eternalos/screenshots (count/w/h/bytes: $SH)" '[ "$SN" = 1 ] && [ "$SW" -ge 640 ] && [ "$SHH" -ge 480 ] && [ "$SB" -gt 20000 ]'
# power long: opens the HOME power menu (dark screen), and does not also sleep. The overlay must be closed first (an odd toggle count
# = open = dim top screen) and HOME must have drawn (a loaded VM lags), and the menu is judged against HOME's own brightness, not a
# fixed level: the first power-menu run saw 205 -> 94 on a loaded host, and 47 -> 47 when it started dark.
O=$(bget overlay.state | jq_ 'd["result"]["toggles"]'); [ $((O % 2)) = 1 ] && key f12 120 2
HB=0; for _ in $(seq 20); do tapseq bt-home >/dev/null; HB=$(topmean bt-home); [ "$HB" -gt 120 ] && break; sleep 3; done
key f10 1500 8; tapseq bt-menu >/dev/null; MB=$(topmean bt-menu)
ST=$(python3 tools/qmp.py $R/qmp.sock cmd '{"name":"query-status"}')
check "power long press opens the power menu (top brightness $HB -> $MB) without sleeping" '[ "$HB" -gt 120 ] && [ "$MB" -lt $((HB * 7 / 10)) ] && echo "$ST" | grep -q running'
check "power long was logged as power_long, not power_short" '[ "$(blog power_long)" = 1 ] && [ "$(blog power_short)" = 0 ]'
# power short: sleeps (S3), same boot resumes. Last: the guest screenshots (ui.sh) do not come back after S3 in this VM.
BID=$(gx -t 30 'cat /proc/sys/kernel/random/boot_id' | tail -1 | tr -d '\r')
key f10 100 0
for _ in $(seq 60); do python3 tools/qmp.py $R/qmp.sock cmd '{"name":"query-status"}' | grep -q suspended && break; sleep 1; done
check "power short press suspends the VM" 'python3 tools/qmp.py $R/qmp.sock cmd "{\"name\":\"query-status\"}" | grep -q suspended'
python3 tools/qmp.py $R/qmp.sock cmd '{"name":"system_wakeup"}' >/dev/null; sleep 6
BID2=$(gx -t 90 'cat /proc/sys/kernel/random/boot_id' | tail -1 | tr -d '\r')
check "wake resumes the same boot" '[ -n "$BID" ] && [ "$BID" = "$BID2" ]'
check "power short was logged once" '[ "$(blog power_short)" = 1 ]'
vm_down
[ $FAILED = 0 ] && echo "buttons: ALL PASS" || { echo "buttons: FAILURES"; exit 1; }
