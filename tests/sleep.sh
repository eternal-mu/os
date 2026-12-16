#!/bin/bash
# Hybrid sleep (docs/sleep.md), VM: power.sleep -> suspend; the RTC alarm wakes it quietly -> sysbridge asks Azahar to save a state to
# the reserved slot, writes resume-pending and powers off -> the next boot loads the slot (the HOME power-menu screen is still up with no
# input) and clears the marker. A load that fails keeps the state file. Needs the image built with azahar patch 0005.
# Runs on a COPY of the image with --persist (the marker and the state file must survive the power-off); the original is untouched.
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
export IMG=$R/out/sleep-test.img; cp --sparse=always $R/out/eternalos.img $IMG
topmean() { convert $R/shots/$1-s.png -crop 400x230+80+10 +repage -colorspace Gray -scale 1x1 -format '%[fx:int(mean*255)]' info:; }
up() { "$HERE/run.sh" --headless --keep --persist | tail -1; }
st() { bridge '{"id":1,"cmd":"sleep.status"}' | tail -1; }
STATE='/home/kiosk/.local/share/azahar-emu/states'
up; sleep 8
tapseq sl-home >/dev/null; HB=$(topmean sl-home)
python3 tools/qmp.py $R/qmp.sock key v 300; sleep 8; tapseq sl-menu >/dev/null; MB=$(topmean sl-menu)
check "setup: the power menu is up (dark $MB) where HOME is bright ($HB)" '[ "$HB" -gt 120 ] && [ "$MB" -lt 90 ]'
gx 'rm -f /var/lib/eternalos/resume-pending /var/lib/eternalos/resume-failed' >/dev/null
read -r QP < $R/qemu.pid
bridge '{"id":2,"cmd":"power.sleep","deep_after_s":25}' >/dev/null
for _ in $(seq 40); do python3 tools/qmp.py $R/qmp.sock cmd '{"name":"query-status"}' | grep -q suspended && break; sleep 1; done
python3 tools/qmp.py $R/qmp.sock cmd '{"name":"query-status"}' | grep -q suspended; SUSP=$?
check "power.sleep suspends the VM" '[ $SUSP = 0 ]'
# nobody wakes it: the RTC alarm (25 s) must. QEMU leaves 'suspended' by itself, the guest saves and powers off.
S=$(date +%s); for _ in $(seq 150); do kill -0 "$QP" 2>/dev/null || break; sleep 1; done; D=$(( $(date +%s) - S ))
check "RTC wake -> state saved -> VM powered off by itself (${D}s)" '! kill -0 "$QP" 2>/dev/null'
# boot again from the same disk. HOME comes up and sysbridge hands Azahar the load request.
up; sleep 12
J=$(st); echo "sleep.status: $J"
check "marker cleared after the load succeeded" 'echo "$J" | grep -q "\"resume_pending\": false" && echo "$J" | grep -q "\"last_failure\": null"'
check "the state file is still there (never deleted)" 'gx "ls $STATE/*.99.cst" | grep -q "\.99\.cst"'
tapseq sl-resumed >/dev/null; RB=$(topmean sl-resumed)
check "same screen as before the power-off (power menu, dark $RB), no input given" '[ "$RB" -lt 90 ]'
# failed load: a marker whose slot has no state file in the emulator. The real slot-99 file must survive, we land on HOME.
F=$(gx "ls $STATE/*.99.cst" | tail -1 | tr -d '\r'); TID=$(basename "$F" | cut -d. -f1)
gx "printf '%s' '{\"v\":1,\"title_id\":\"$TID\",\"slot\":98,\"ts\":1,\"reason\":\"test\"}' > /var/lib/eternalos/resume-pending && systemctl restart sysbridge && sleep 1 && systemctl restart kiosk" >/dev/null
sleep 25; J=$(st); echo "sleep.status: $J"
check "failed load: marker cleared, failure recorded" 'echo "$J" | grep -q "\"resume_pending\": false" && echo "$J" | grep -q "\"error\": \"state_missing\""'
check "failed load: the saved state file was kept" 'gx "test -f $F && echo kept" | grep -q kept'
tapseq sl-failed >/dev/null; FB=$(topmean sl-failed)
check "failed load: HOME (bright $FB)" '[ "$FB" -gt 120 ]'
vm_down; find $R/out -maxdepth 1 -name sleep-test.img -delete
[ $FAILED = 0 ] && echo "sleep: ALL PASS" || { echo "sleep: FAILURES"; exit 1; }
