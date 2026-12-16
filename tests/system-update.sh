#!/bin/bash
# System Update from Nintendo's own menu (System Settings > Other Settings > System Update) runs the ds-os OTA engine through the NIM HLE
# and sysbridge update.* (docs/system-update.md). In the VM, against a local update server that serves test-key-signed releases:
#   1 up to date -> 2 no network (error + real reboot) -> 3 new release offered + download progress -> 4 a second menu joins -> 5 complete dialog,
#   real reboot, new slot boots, boot_ok, up to date again -> 6 a release whose slot never gets healthy -> automatic rollback -> 7 low battery refuses.
# The VM has no A/B bootloader: tests/guest/ota-vm-fixture.py plays one (ota.bootctl.FakeBootControl on files) and the release server.
# The UI route boots System Settings directly (see "UI route" below); shots land in $S as su-*.png and show Nintendo's UI: keep them private.
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
F=/opt/eternalos/tests/ota-vm-fixture.py
LOG=/home/kiosk/.local/share/azahar-emu/log/azahar_log.txt
fx() { gx "python3 $F $(printf '%q ' "$@")" | tail -1; }       # args re-quoted (a --notes with spaces survived neither gx nor the guest shell before)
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
detect_layout() { local i; NATIVE=; rm -f $S/lay.png
  for i in 1 2 3 4 5 6; do tp lay 2>/dev/null; [ -s $S/lay.png ] && break; sleep 5; done
  [ "$(python3 -W ignore -c "from PIL import Image; print(Image.open('$S/lay.png').size[0])" 2>/dev/null)" = 640 ] && NATIVE=1
  [ -n "$NATIVE" ] || { echo "FAIL: this test needs the native 640x480 layout (no screenshot, or another size)"; exit 1; }; }
# the serial shell answers again: after Settings quits to HOME the guest is busy (HOME loads on llvmpipe) and a gx can sit unanswered for over a minute
guest_ready() { local i; for i in $(seq 30); do timeout 60 python3 $T/gx.py -t 40 true >/dev/null 2>&1 && return 0; sleep 3; done; return 1; }
wait_for() { local n=$1 i; shift; for i in $(seq $n); do eval "$*" >/dev/null 2>&1 && return 0; sleep 2; done; return 1; }

# ---- guest services: release server, fake bootloader (before sysbridge), boot-health step (after the frontend) -------------------------------
setup_guest() {
  gx "python3 $F init && python3 $F publish 0.1.0 10 >/dev/null
mkdir -p /var/lib/fakebat; echo 100 > /var/lib/fakebat/capacity; echo Discharging > /var/lib/fakebat/status
grep -q fakebat /etc/eternalos/device.json || sed -i 's#/sys/class/power_supply/test_battery#/var/lib/fakebat#' /etc/eternalos/device.json
cat > /etc/systemd/system/ota-vm-server.service <<U
[Service]
ExecStart=/usr/bin/python3 $F serve --rate 512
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
systemctl restart ota-vm-server sysbridge; sleep 3
${TRACE:+printf '[Service]\\nExecStart=/bin/sh /opt/eternalos/tests/console-trace.sh\\n[Install]\\nWantedBy=multi-user.target\\n' > /etc/systemd/system/ctrace.service; systemctl daemon-reload; systemctl enable --now ctrace >/dev/null 2>&1}
echo ready" | tail -1
}
battery() { gx "mkdir -p /var/lib/fakebat; echo $1 > /var/lib/fakebat/capacity; echo $2 > /var/lib/fakebat/status; sleep 1" >/dev/null; }   # percent Charging|Discharging

# ---- guest comes back after a real reboot (power.reboot -> systemctl reboot); QMP reset if it does not -----------------------------------------
wait_guest() {
  local i; sleep 15
  for i in $(seq 40); do timeout 20 python3 $T/gx.py -t 10 'systemctl is-active kiosk sysbridge' 2>/dev/null | grep -c '^active' | grep -q 2 && return 0; sleep 3
    [ $i = 25 ] && python3 $T/qmp.py $R/qmp.sock cmd '{"name":"system_reset"}' >/dev/null 2>&1; done
  return 1
}

# ---- UI route: System Settings is booted directly (test-only, no HOME), then Other Settings page 5 > System Update --------------------------------
# HOME's own route (view, page, animations, first-run dialogs) depends on remembered state and host load, so it is not used. eternalos-azahar boots the
# title named in /run/eternalos-test/boot-file instead of HOME (a tmpfs file: gone after every guest reboot, so a reboot comes up on HOME again). This
# script writes the Settings app there and restarts Azahar. The update is then started only by the taps below: nothing starts it through sysbridge.
settings_up() { tp su 2>/dev/null; python3 -W ignore -c "
from PIL import Image; import sys; p=Image.open('$S/su.png').convert('RGB').getpixel((320,30)) if Image.open('$S/su.png').size[0]==640 else (0,0,0)
sys.exit(0 if abs(p[0]-242)<8 and abs(p[1]-236)<8 and abs(p[2]-177)<12 else 1)"; }
# bottom screen stable (two equal captures in a row): animations and page loads are over
settle() { local i h= n; for i in $(seq ${2:-20}); do tp $1; n=$(python3 -W ignore -c "
from PIL import Image; import hashlib; print(hashlib.md5(Image.open('$S/$1.png').convert('RGB').crop((160,240,480,480)).tobytes()).hexdigest())"); [ "$n" = "$h" ] && return 0; h=$n; sleep 2; done; return 1; }
open_settings() {
  gx 'mkdir -p /run/eternalos-test; chmod 755 /run/eternalos-test
D=/home/kiosk/.local/share/azahar-emu/nand/00000000000000000000000000000000/title/00040010/00021000/content
ls $D/*.app | sort | tail -1 > /run/eternalos-test/boot-file
k=$(pgrep -x azahar); [ -n "$k" ] && kill -9 $k; sleep 3' >/dev/null
  wait_for 40 'gx "pgrep -x azahar"' || { echo "FAIL: Azahar did not come back"; exit 1; }
  wait_for 30 settings_up || { echo "FAIL: System Settings did not come up (see $S/su.png)"; exit 1; }
  settle s0 || echo "NOTE: Settings top menu still moving"
}
open_system_update() {   # $1 = shot name of the "Connect and update?" prompt
  open_settings; W=3 tp s1 tap 761 680; settle s1b; W=3 tp s2 tap 761 432; settle s2b; W=3 tp $1 tap 640 598; settle $1
}
accept_prompts() { W=8 tp ac1 tap 880 779; W=6 tp ac2 tap 821 779; W=5 tp ac3 tap 640 740; }   # "Connect and update?" OK, notice: I Accept, AC adapter OK
# the update must have been started by Nintendo's menu (owner nim); if not the route failed, which is a FAIL of its own and the run stops
must_start() {
  bridge '{"id":9,"cmd":"update.status"}' >/dev/null
  wait_for 20 '[ "$(phase)" != idle ]' || { echo "FAIL  $1: the UI route did not start an update (see $S/su-*.png, ac*.png)"; exit 1; }
  local i; for i in 1 2 3; do OWNER=$(upd | jq_ 'd["result"]["owner"]' 2>/dev/null); [ -n "$OWNER" ] && break; sleep 2; done
  check "$1: Nintendo's menu started the update through the NIM HLE (owner nim)" '[ "$OWNER" = nim ]'
}
undone() { bridge '{"id":9,"cmd":"update.dismiss"}' >/dev/null; }
vm_up; trap 'vm_down' EXIT; sleep 8
detect_layout
setup_guest
check "sysbridge has update.* and the engine (ota: true)" 'bridge "{\"id\":1,\"cmd\":\"hello\"}" | grep -q "\"ota\": true"'

# 1. up to date -----------------------------------------------------------------------------------------------------------------------------
echo "== 1. up to date"
open_system_update su-01-prompt
accept_prompts; must_start 'up to date'; wait_for 20 '[ "$(phase)" = up_to_date ]'; sleep 3; tp su-02-uptodate
check "1. up to date: sysbridge phase up_to_date, owner nim" '[ "$(phase)" = up_to_date ]'
NOSHOT=1 W=4 tp ok1 tap 640 740; guest_ready

# 2. error: no network (server stopped) ------------------------------------------------------------------------------------------------------
echo "== 2. no network"
gx 'systemctl stop ota-vm-server' >/dev/null; wait_for 5 'gx "systemctl is-active ota-vm-server" | grep -q inactive'
undone; open_system_update su-03-start; accept_prompts; must_start 'no network'; wait_for 30 '[ "$(phase)" = error ]'; sleep 3; tp su-04-error-network
check "2. no network: error 052-0901 (network)" 'upd | grep -q "052-0901"'
check "2. no network: phase error (the applet error dialog is in su-04)" '[ "$(phase)" = error ]'
NOSHOT=1 W=4 tp ok2 tap 640 740                                  # "The system will now be restarted": real reboot
wait_guest; check "2. guest rebooted after the error screen" 'gx "uptime -s" >/dev/null'
fx slots

# 3. update offered -> download with progress ------------------------------------------------------------------------------------------------
echo "== 3. download progress"
fx publish 0.2.0 20 --sys-mib 24 --notes "Faster HOME launch." >/dev/null; gx 'systemctl restart ota-vm-server sysbridge' >/dev/null; sleep 3
open_system_update su-05-prompt; accept_prompts; must_start 'update'
wait_for 40 '[ "$(phase)" = downloading ]'
sleep 6; tp su-08-downloading
P=$(upd | jq_ 'd["result"]["progress"]["pct"]'); echo "download progress: ${P}%"
check "3. download shows real progress (0 < pct < 100) mid-download" '[ "$P" -gt 0 ] && [ "$P" -lt 100 ]'
check "3. Azahar log shows the phase lines (flushed while it runs)" '[ "$(gx "grep -a -c \"eternalos: system update phase\" $LOG" | tail -1 | tr -dc 0-9)" -gt 0 ]'

# 4. a second menu joins the running update ---------------------------------------------------------------------------------------------------
echo "== 4. second menu"
R2=$(bridge '{"id":2,"cmd":"update.start","source":"app"}')
check "4. second menu (our app) joins instead of starting a second update" 'echo "$R2" | grep -q "\"started\": false" && echo "$R2" | grep -q "\"owner\": \"$OWNER\""'
check "4. second menu sees the first menu progress" 'bridge "{\"id\":3,\"cmd\":\"update.status\"}" | grep -q "\"phase\": \"downloading\""'
check "4. engine ota.status agrees (downloading, busy)" 'bridge "{\"id\":4,\"cmd\":\"ota.status\"}" | grep -q "\"busy\": true"'

# 5. complete dialog -> reboot into the new slot -> boot_ok -> up to date again -----------------------------------------------------------------
echo "== 5. complete, reboot, boot_ok"
wait_for 80 '[ "$(phase)" = reboot_required ]'; sleep 5; tp su-09-complete
check "5. update installed: sysbridge reboot_required" '[ "$(phase)" = reboot_required ]'
check "5. install marked the staged slot (active=b, a still booted)" 'fx slots | grep -q "booted=a active=b"'
NOSHOT=1 W=4 tp ok4 tap 640 740                                    # "The system will now be restarted" -> NS RebootSystem -> power.reboot
wait_guest
check "5. reboot was a real one (new slot booted: b)" 'fx slots | grep -q "booted=b"'
check "5. running the new version, unconfirmed until healthy" 'bridge "{\"id\":5,\"cmd\":\"ota.status\"}" | grep -q "\"version\": \"0.2.0\""'
wait_for 60 'fx slots | grep -q "b_ok=True"'
check "5. boot_ok: the new slot is marked successful by the health step" 'fx slots | grep -q "b_ok=True"'
check "5. ota.status: confirmed, can roll back to 0.1.0" 'bridge "{\"id\":6,\"cmd\":\"ota.status\"}" | grep -q "\"can_rollback\": true"'
undone; open_system_update su-10-prompt; accept_prompts; must_start 'new version'; wait_for 20 '[ "$(phase)" = up_to_date ]'; sleep 3; tp su-11-uptodate-new
check "5. up to date again on 0.2.0" '[ "$(phase)" = up_to_date ]'
NOSHOT=1 W=4 tp ok5 tap 640 740; guest_ready

# 6. rollback: a release whose slot never gets healthy ------------------------------------------------------------------------------------------
echo "== 6. rollback"
fx publish 0.3.0 30 --sys-mib 24 --broken --notes "Broken on purpose." >/dev/null; gx 'systemctl restart ota-vm-server' >/dev/null
undone; open_system_update su-12-start; accept_prompts; must_start 'broken release'
wait_for 80 '[ "$(phase)" = reboot_required ]'; sleep 4; tp su-13-complete-broken
NOSHOT=1 W=4 tp ok6 tap 640 740
wait_guest
for i in $(seq 60); do timeout 30 python3 $T/gx.py -t 15 "python3 $F slots" 2>/dev/null | grep -q "booted=b.*a_bad=True" && break; sleep 10; done
wait_guest
check "6. automatic rollback: bootloader fell back to slot b, a marked bad" 'fx slots | grep -q "booted=b.*a_bad=True"'
wait_for 60 'bridge "{\"id\":7,\"cmd\":\"ota.status\"}" | grep -q rolled_back'
check "6. ota.status reports rolled_back (0.3.0 refused)" 'bridge "{\"id\":7,\"cmd\":\"ota.status\"}" | grep -q rolled_back'
check "6. update.status (both menus) reports the rollback: last_result rolled_back, 0.3.0" 'upd | grep -q "\"kind\": \"rolled_back\"" && upd | grep -q "\"version\": \"0.3.0\""'
check "6. back on 0.2.0" 'bridge "{\"id\":8,\"cmd\":\"ota.status\"}" | grep -q "\"version\": \"0.2.0\""'
tp su-14-after-rollback

# 7. low battery refuses the update --------------------------------------------------------------------------------------------------------------
# Two layers, and Nintendo's is the stricter. Its applet checks the battery before it calls the NIM service: on battery it needs level 3 (Azahar maps
# the percentage linearly, level = pct*4+1, so 50 % and up; probed: 55 % goes on, 40 % and 30 % stop). Below that it shows "Battery power is running low
# ... the update will begin automatically" and never starts anything, so sysbridge sees nothing (7a, through the UI). sysbridge's own pre-check (below 30 %
# and not charging: error 052-0930) is the backstop for every other caller, e.g. the ds-os settings app, which has no such gate (7b, over the bridge).
echo "== 7. low battery"
fx publish 0.4.0 40 --sys-mib 24 --notes "Next." >/dev/null; gx 'systemctl restart ota-vm-server sysbridge' >/dev/null; battery 12 Discharging; sleep 3
S0=$(fx slots)
undone; open_system_update su-15-prompt; accept_prompts; sleep 8; tp su-16-applet-battery
check "7a. 12 % on battery: Nintendo's applet holds the update itself (sysbridge never asked: idle)" '[ "$(phase)" = idle ]'
check "7a. nothing written (slots unchanged)" '[ "$(fx slots)" = "$S0" ]'
battery 25 Discharging; sleep 3; undone
bridge '{"id":10,"cmd":"update.start","source":"app"}' >/dev/null
wait_for 30 '[ "$(phase)" = error ]'
check "7b. 25 % on battery, a client without the applet gate (ds-os app): sysbridge refuses with 052-0930 (low_battery)" 'upd | grep -q "052-0930"'
check "7b. nothing written (slots unchanged, still 0.2.0)" '[ "$(fx slots)" = "$S0" ] && bridge "{\"id\":8,\"cmd\":\"ota.status\"}" | grep -q "\"version\": \"0.2.0\""'
battery 100 Discharging; undone

echo "shots: $S/su-*.png"
[ $FAILED = 0 ] && echo "system-update: ALL PASS" || { echo "system-update: FAILURES"; exit 1; }
