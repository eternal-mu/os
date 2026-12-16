#!/bin/bash
# System Update from Nintendo's own menu (System Settings > Other Settings > System Update) runs the ds-os OTA engine through the NIM HLE
# and sysbridge update.* (docs/system-update.md). In the VM, against a local update server that serves test-key-signed releases:
#   up to date -> no network (error) -> low battery (error) -> new release offered + download progress -> reboot -> new slot boots -> boot_ok
#   -> up to date again -> a release whose slot never gets healthy -> automatic rollback to the previous slot.
# The VM has no A/B bootloader: tests/guest/ota-vm-fixture.py plays one (ota.bootctl.FakeBootControl on files) and the release server.
# The UI route is the Mac image's (fresh HOME dialogs, grid view, Settings on grid page 3); shots land in $S as su-*.png.
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
F=/opt/eternalos/tests/ota-vm-fixture.py
LOG=/home/kiosk/.local/share/azahar-emu/log/azahar_log.txt
fx() { gx "python3 $F $*" | tail -1; }
upd() { bridge '{"id":1,"cmd":"update.status"}'; }
field() { jq_ "$1"; }                                   # python expression over d = the reply (see lib.sh jq_)
phase() { upd | jq_ 'd["result"]["phase"]'; }
# Taps are written in the 1280x800 "scaled" layout (bottom screen x 373..907, y 400..800). Under the native layout (screenshots 640x480,
# bottom screen at x 160..480, y 240..480; qmp still takes 1280x800 fractions) they are converted.
NATIVE=
tp() {
  local name=$1; shift; local a=()
  if [ -n "$NATIVE" ]; then
    while [ $# -ge 3 ] && [ "$1" = tap ]; do a+=(tap $(python3 -c "
x,y=$2,$3; nx,ny=(x-373)/1.6667,(y-400)/1.6667; print(round((160+nx)*2), round((240+ny)/0.6))")); shift 3; done
  else a=("$@"); fi
  TAPWAIT=${W:-3} $T/ui.sh $name "${a[@]}" >/dev/null
}
detect_layout() { tp lay; NATIVE=; [ "$(python3 -W ignore -c "from PIL import Image; print(Image.open('$S/lay.png').size[0])")" = 640 ] && NATIVE=1; echo "layout: $([ -n "$NATIVE" ] && echo native 640x480 || echo scaled 1280x800)"; }
# crop box in scaled coordinates -> the same box on the current layout
box() { if [ -n "$NATIVE" ]; then python3 -c "
x0,y0,x1,y1=$1,$2,$3,$4; f=lambda x,y:(round(160+(x-373)/1.6667),round(240+(y-400)/1.6667)); print(*f(x0,y0),*f(x1,y1))"; else echo "$1 $2 $3 $4"; fi; }
wait_for() { local n=$1 i; shift; for i in $(seq $n); do eval "$*" >/dev/null 2>&1 && return 0; sleep 2; done; return 1; }

# ---- guest services: release server, fake bootloader (before sysbridge), boot-health step (after the frontend) -------------------------------
setup_guest() {
  gx "python3 $F init && python3 $F publish 0.1.0 10 >/dev/null
mkdir -p /run/fakebat; echo 100 > /run/fakebat/capacity; echo Discharging > /run/fakebat/status
grep -q fakebat /etc/eternalos/device.json || sed -i 's#/sys/class/power_supply/test_battery#/run/fakebat#' /etc/eternalos/device.json
cat > /etc/systemd/system/ota-vm-server.service <<U
[Service]
ExecStart=/usr/bin/python3 $F serve --rate 1024
[Install]
WantedBy=multi-user.target
U
cat > /etc/systemd/system/ota-fakeboot.service <<U
[Unit]
Before=sysbridge.service
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 $F boot
[Install]
WantedBy=multi-user.target
U
cat > /etc/systemd/system/ota-health.service <<U
[Unit]
After=kiosk.service
[Service]
ExecStart=/bin/sh -c 'sleep 20; /usr/bin/python3 $F health'
[Install]
WantedBy=multi-user.target
U
systemctl daemon-reload; systemctl enable ota-vm-server ota-fakeboot ota-health >/dev/null 2>&1
systemctl restart ota-vm-server sysbridge; sleep 3; echo ready" | tail -1
}
battery() { gx "mkdir -p /run/fakebat; echo $1 > /run/fakebat/capacity; echo $2 > /run/fakebat/status; sleep 1" >/dev/null; }   # percent Charging|Discharging

# ---- guest comes back after a real reboot (power.reboot -> systemctl reboot); QMP reset if it does not -----------------------------------------
wait_guest() {
  local i; sleep 15
  for i in $(seq 40); do timeout 20 python3 $T/gx.py -t 10 'systemctl is-active kiosk sysbridge' 2>/dev/null | grep -c '^active' | grep -q 2 && return 0; sleep 3
    [ $i = 25 ] && python3 $T/qmp.py $R/qmp.sock cmd '{"name":"system_reset"}' >/dev/null 2>&1; done
  return 1
}

# ---- UI route: HOME dialogs, grid view, System Settings, Other Settings page 5, System Update ----------------------------------------------
yellow() { python3 -W ignore -c "
from PIL import Image; im=Image.open('$S/$1.png').convert('RGB').crop(tuple(map(int,'$(box 400 520 900 760)'.split()))); px=list(im.getdata())
print(sum(1 for r,g,b in px if r>225 and g>215 and b<190)/len(px))"; }
dialog_up() { tp hd; [ "$(yellow hd | cut -c1-3)" != 0.0 ] && python3 -c "import sys; sys.exit(0 if float('$(yellow hd)')>0.12 else 1)"; }
# the first-run HOME dialogs reappear on every Mac-image boot (Theme Shop notice x2, tutorial X, notifications Close); the first only shows
# once HOME is up, so wait for it (a tap before that would open whatever is under it)
home_dismiss() {
  local i; for i in $(seq 25); do dialog_up && break; sleep 3; done
  W=3 tp d1 tap 640 725; W=3 tp d2 tap 640 725; W=3 tp d3 tap 404 775; W=4 tp d4 tap 640 777; sleep 3
}
wrench_here() { python3 -W ignore -c "
from PIL import Image; im=Image.open('$S/$1.png').convert('L').crop(tuple(map(int,'$(box 470 500 540 570)'.split()))); n=sum(1 for v in im.getdata() if v<110); import sys; print('wrench-dark-pixels', n, file=sys.stderr); print(n>450 if '$NATIVE'=='' else n>180)" | grep -q True; }
# HOME remembers the view (icons or grid) across boots, so the toggle must not be tapped blindly: the left toggle button is darker in grid view
grid_view() { python3 -W ignore -c "
from PIL import Image; im=Image.open('$S/$1.png').convert('L').crop(tuple(map(int,'$(box 823 407 860 444)'.split()))); import sys; print(min(im.getdata())<190)" | grep -q True; }
open_system_update() {
  wait_for 30 "gx 'pgrep -x azahar'"; home_dismiss
  W=3 tp g0; grid_view g0 || W=5 tp g1 tap 885 424
  # the grid scrolls by pages and the animation is slow under load: tap right once, then wait (screenshots only) until the wrench shows; a second
  # tap while it still scrolls overshoots into empty pages
  local i j found=; for i in 1 2 3; do
    W=6 tp g2 tap 889 606
    for j in 1 2 3 4; do tp g2; wrench_here g2 && { found=1; break; }; sleep 4; done
    [ -n "$found" ] && break
  done
  W=3 tp g3 tap 504 533; W=30 tp g4 tap 768 779; W=10 tp g5 tap 761 680; W=4 tp g6 tap 761 432; W=4 tp $1 tap 640 598
}
# after a result dialog the applet quits to HOME with the grid and Settings still selected: Open it again
reopen_system_update() { W=30 tp g4 tap 768 779; W=10 tp g5 tap 761 680; W=4 tp g6 tap 761 432; W=4 tp $1 tap 640 598; }
accept_prompts() { W=8 tp ac1 tap 880 779; W=6 tp ac2 tap 821 779; W=5 tp ac3 tap 640 740; }   # "Connect and update?" OK, notice: I Accept, AC adapter OK

# The HOME route depends on HOME's remembered state (view, page, selection) and is fragile under load. If it did not reach the HLE, the update is started
# through sysbridge so the engine part of the scenario still runs, and the failed route shows up as its own FAIL.
ensure_started() {
  bridge '{"id":9,"cmd":"update.status"}' >/dev/null
  if ! wait_for 12 '[ "$(phase)" != idle ]'; then echo "NOTE: $1: the UI route did not start the update; starting it through sysbridge (source app)"; bridge '{"id":9,"cmd":"update.start","source":"app"}' >/dev/null; fi
  OWNER=$(upd | jq_ 'd["result"]["owner"]'); check "$1: Nintendo's menu started the update through the NIM HLE (owner nim)" '[ "$OWNER" = nim ]'
}
undone() { bridge '{"id":9,"cmd":"update.dismiss"}' >/dev/null; }
vm_up; trap 'vm_down' EXIT; sleep 8
detect_layout
setup_guest
check "sysbridge has update.* and the engine (ota: true)" 'bridge "{\"id\":1,\"cmd\":\"hello\"}" | grep -q "\"ota\": true"'

# 1. up to date -----------------------------------------------------------------------------------------------------------------------------
open_system_update su-01-prompt
accept_prompts; ensure_started 'up to date'; sleep 6; tp su-02-uptodate
check "up to date: sysbridge phase up_to_date, owner nim" '[ "$(phase)" = up_to_date ]'

# 2. error: no network (server stopped) ------------------------------------------------------------------------------------------------------
W=4 tp ok1 tap 640 740
gx 'systemctl stop ota-vm-server' >/dev/null
undone; reopen_system_update su-03-start; accept_prompts; ensure_started 'no network'; sleep 8; tp su-04-error-network
check "no network: error 052-0901 (network)" 'upd | grep -q "052-0901"'
check "no network: phase error (the applet error dialog is in su-04)" '[ "$(phase)" = error ]'
W=4 tp ok2 tap 640 740                                  # "The system will now be restarted": real reboot
wait_guest; check "guest rebooted after the error screen" 'gx "uptime -s" >/dev/null'
fx slots

# 3. error: low battery ---------------------------------------------------------------------------------------------------------------------
fx publish 0.2.0 20 --sys-mib 24 --notes "Faster HOME launch." >/dev/null; gx 'systemctl restart ota-vm-server sysbridge' >/dev/null; battery 12 Discharging; sleep 3
open_system_update su-05-prompt; accept_prompts; ensure_started 'low battery'; sleep 8; tp su-06-error-battery
check "low battery: error 052-0930 (low_battery), nothing written" 'upd | grep -q "052-0930" && fx slots | grep -q "active=a"'
W=4 tp ok3 tap 640 740; wait_guest; battery 100 Discharging

# 4. update offered -> download with progress -> both menus see one update -> reboot -------------------------------------------------------
gx 'systemctl restart sysbridge'; sleep 3
open_system_update su-07-prompt; accept_prompts; ensure_started 'update'
wait_for 40 '[ "$(phase)" = downloading ]'
sleep 6; tp su-08-downloading
P=$(upd | jq_ 'd["result"]["progress"]["pct"]'); echo "download progress: ${P}%"
check "download shows real progress (0 < pct < 100) mid-download" '[ "$P" -gt 0 ] && [ "$P" -lt 100 ]'
R2=$(bridge '{"id":2,"cmd":"update.start","source":"app"}')
check "second menu (our app) joins instead of starting a second update" 'echo "$R2" | grep -q "\"started\": false" && echo "$R2" | grep -q "\"owner\": \"$OWNER\""'
check "second menu sees the first menu progress" 'bridge "{\"id\":3,\"cmd\":\"update.status\"}" | grep -q "\"phase\": \"downloading\""'
check "engine ota.status agrees (downloading, busy)" 'bridge "{\"id\":4,\"cmd\":\"ota.status\"}" | grep -q "\"busy\": true"'
wait_for 80 '[ "$(phase)" = reboot_required ]'; sleep 5; tp su-09-complete
check "update installed: sysbridge reboot_required" '[ "$(phase)" = reboot_required ]'
check "install marked the staged slot (active=b, a still booted)" 'fx slots | grep -q "booted=a active=b"'
W=4 tp ok4 tap 640 740                                    # "The system will now be restarted" -> NS RebootSystem -> power.reboot
wait_guest
check "reboot was a real one (new slot booted: b)" 'fx slots | grep -q "booted=b"'
check "running the new version, unconfirmed until healthy" 'bridge "{\"id\":5,\"cmd\":\"ota.status\"}" | grep -q "\"version\": \"0.2.0\""'
wait_for 60 'fx slots | grep -q "b_ok=True"'
check "boot_ok: the new slot is marked successful by the health step" 'fx slots | grep -q "b_ok=True"'
check "ota.status: confirmed, can roll back to 0.1.0" 'bridge "{\"id\":6,\"cmd\":\"ota.status\"}" | grep -q "\"can_rollback\": true"'

# 5. up to date on the new version ------------------------------------------------------------------------------------------------------------
undone; open_system_update su-10-prompt; accept_prompts; ensure_started 'new version'; sleep 6; tp su-11-uptodate-new
check "up to date again on 0.2.0" '[ "$(phase)" = up_to_date ]'
W=4 tp ok5 tap 640 740

# 6. rollback: a release whose slot never gets healthy ------------------------------------------------------------------------------------------
fx publish 0.3.0 30 --sys-mib 24 --broken --notes "Broken on purpose." >/dev/null; gx 'systemctl restart ota-vm-server' >/dev/null
undone; reopen_system_update su-12-start; accept_prompts; ensure_started 'broken release'
wait_for 80 '[ "$(phase)" = reboot_required ]'; sleep 4; tp su-13-complete-broken
W=4 tp ok6 tap 640 740
wait_guest
for i in $(seq 60); do timeout 30 python3 $T/gx.py -t 15 "python3 $F slots" 2>/dev/null | grep -q "booted=b.*a_bad=True" && break; sleep 10; done
wait_guest
check "automatic rollback: bootloader fell back to slot b, a marked bad" 'fx slots | grep -q "booted=b.*a_bad=True"'
wait_for 60 'bridge "{\"id\":7,\"cmd\":\"ota.status\"}" | grep -q rolled_back'
check "ota.status reports rolled_back (0.3.0 refused)" 'bridge "{\"id\":7,\"cmd\":\"ota.status\"}" | grep -q rolled_back'
check "back on 0.2.0" 'bridge "{\"id\":8,\"cmd\":\"ota.status\"}" | grep -q "\"version\": \"0.2.0\""'
tp su-14-after-rollback

echo "shots: $S/su-*.png"
[ $FAILED = 0 ] && echo "system-update: ALL PASS" || { echo "system-update: FAILURES"; exit 1; }
