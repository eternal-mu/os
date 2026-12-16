#!/bin/bash
# Hybrid sleep (docs/sleep.md), VM. Part 1: power.sleep -> S3 -> the RTC alarm wakes it quietly -> sysbridge picks the timer deep sleep.
# Part 2 (fresh VM, see the note below): sleep.deep_now -> Azahar saves slot 99, marker, power off -> the next boot loads the slot (the HOME
# power-menu screen is still up with no input) and clears the marker. Failed loads (missing / corrupt state) keep the file and land on HOME.
# Needs the image built with azahar patch 0005.
# Runs on a COPY of the image with --persist (the marker and the state file must survive the power-off); the original is untouched.
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
export IMG=$R/out/sleep-test.img; cp --sparse=always $R/out/eternalos.img $IMG
topmean() { convert $R/shots/$1-s.png -crop 400x230+80+10 +repage -colorspace Gray -scale 1x1 -format '%[fx:int(mean*255)]' info:; }
up() { BOOT_TIMEOUT=${BOOT_TIMEOUT:-45} "$HERE/run.sh" --headless --keep --persist | tail -1; }
waitb() { for _ in $(seq 60); do bridge '{"id":9,"cmd":"ping"}' 2>/dev/null | grep -q '"ok": true' && return 0; sleep 2; done; return 1; }  # the guest answers late on a loaded host
st() { bridge '{"id":1,"cmd":"sleep.status"}' | tail -1; }
STATE='/home/kiosk/.local/share/azahar-emu/states'
up; waitb; sleep 5
tapseq sl-home >/dev/null; HB=$(topmean sl-home)
python3 tools/qmp.py $R/qmp.sock key v 300; sleep 8; tapseq sl-menu >/dev/null; MB=$(topmean sl-menu)
check "setup: the power menu is up (dark $MB) where HOME is bright ($HB)" '[ "$HB" -gt 90 ] && [ "$MB" -lt 90 ] && [ $((HB - MB)) -gt 25 ]'
gx 'rm -f /var/lib/eternalos/resume-pending /var/lib/eternalos/resume-failed' >/dev/null
# Part 1 - suspend + RTC wake. QEMU's RTC alarm does wake the S3 guest; sysbridge sees its own alarm and picks the timer deep sleep (journal).
# What cannot be shown here: the save that follows. After S3 the virtio-gpu GL path of this VM stays wedged (EmuThread blocks in
# virtio_gpu_queue_fenced_ctrl_buffer; tests/power.sh notes the same for grim), so the emulator never services the save request. On the
# device the panel resumes. Part 2 therefore proves the save/off/resume chain with sleep.deep_now on a VM that was never suspended.
if [ "$(uname)" = Darwin ]; then echo "SKIP  power.sleep suspend + RTC wake (S3): QEMU's arm64 virt machine has no suspend-to-RAM; device only (RG DS run)"; else
bridge '{"id":2,"cmd":"power.sleep","deep_after_s":25}' >/dev/null
for _ in $(seq 40); do python3 tools/qmp.py $R/qmp.sock cmd '{"name":"query-status"}' | grep -q suspended && break; sleep 1; done
python3 tools/qmp.py $R/qmp.sock cmd '{"name":"query-status"}' | grep -q suspended; SUSP=$?
check "power.sleep suspends the VM" '[ $SUSP = 0 ]'
# nobody wakes it: the RTC alarm (25 s) must.
for _ in $(seq 120); do python3 tools/qmp.py $R/qmp.sock cmd '{"name":"query-status"}' | grep -q running && break; sleep 1; done
for _ in $(seq 20); do J=$(gx -t 30 'journalctl -b -u sysbridge --no-pager | grep "sleep: "' 2>/dev/null); echo "$J" | grep -q "quiet wake" && break; sleep 3; done; echo "$J" | cut -c1-200
check "RTC alarm woke the suspended guest and sysbridge chose the timer deep sleep" 'echo "$J" | grep -q "quiet wake after .*reason=timer"'
fi
vm_down
# Part 2 - a never-suspended VM: deep sleep = save to slot 99, marker, power off; the next power-on resumes the same screen with no input.
export IMG=$R/out/sleep-test.img; cp --sparse=always $R/out/eternalos.img $IMG
up; waitb; sleep 5
tapseq sl-home2 >/dev/null; python3 tools/qmp.py $R/qmp.sock key v 300; sleep 8; tapseq sl-menu2 >/dev/null; MB=$(topmean sl-menu2)
check "setup 2: the power menu is up (dark $MB)" '[ "$MB" -lt 90 ]'
read -r QP < $R/qemu.pid
bridge '{"id":3,"cmd":"sleep.deep_now"}' >/dev/null
S=$(date +%s); for _ in $(seq 90); do kill -0 "$QP" 2>/dev/null || break; sleep 1; done; D=$(( $(date +%s) - S ))
check "deep sleep: state saved, VM powered off by itself (${D}s)" '! kill -0 "$QP" 2>/dev/null'
# boot again from the same disk. HOME comes up and sysbridge hands Azahar the load request.
up; waitb; sleep 15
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
check "failed load: HOME, not the dark power menu (bright $FB)" '[ "$FB" -gt 85 ]'
# corrupt state: valid 256-byte header, garbage body. Azahar must not ack ok (load_failed / load_dead), HOME comes up, the file stays.
gx "cp $F $F.good && head -c 256 $F > $F.new && head -c 40000 /dev/urandom >> $F.new && cp $F.new $F && rm $F.new" >/dev/null
gx "printf '%s' '{\"v\":1,\"title_id\":\"$TID\",\"slot\":99,\"boot_file\":\"/home/kiosk/.local/share/azahar-emu/nand/00000000000000000000000000000000/title/00040030/00008f02/content/0000008a.app\",\"ts\":1,\"reason\":\"test\"}' > /var/lib/eternalos/resume-pending && systemctl restart sysbridge && sleep 1 && systemctl restart kiosk" >/dev/null
sleep 45; J=$(st); echo "sleep.status: $J" | cut -c1-400
check "corrupt state: not acked ok (marker cleared, failure load_failed/load_dead/state_invalid)" 'echo "$J" | grep -q "\"resume_pending\": false" && echo "$J" | grep -Eq "\"error\": \"(load_failed|load_dead|state_invalid)\""'
check "corrupt state: the (corrupt) file was kept" 'gx "test -s $F && echo kept" | grep -q kept'
tapseq sl-corrupt >/dev/null; CB=$(topmean sl-corrupt)
check "corrupt state: back on HOME (bright $CB)" '[ "$CB" -gt 85 ]'
vm_down; find $R/out -maxdepth 1 -name sleep-test.img -delete
[ $FAILED = 0 ] && echo "sleep: ALL PASS" || { echo "sleep: FAILURES"; exit 1; }
