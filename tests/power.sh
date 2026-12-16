#!/bin/bash
# Item 5, UI path: the 3DS power button (Azahar's Power binding = keyboard "v", delivered over QMP) opens the real HOME power menu; tapping
# its Power Off makes the guest power off (Azahar NS::ShutdownAsync -> sysbridge power.off -> systemctl poweroff -> QEMU exits).
# Reboot and the sysbridge side of sleep are covered in tests/recover.sh; the 3DS has no reboot/sleep button of its own.
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
topmean() { convert $R/shots/$1-s.png -crop 400x230+80+10 +repage -colorspace Gray -scale 1x1 -format '%[fx:int(mean*255)]' info:; }
vm_up; sleep 8
tapseq pw-home >/dev/null; HB=$(topmean pw-home)
python3 tools/qmp.py $R/qmp.sock key v 300; sleep 8; tapseq pw-menu >/dev/null; MB=$(topmean pw-menu)
echo "top screen brightness: HOME $HB, power menu $MB"
check "power button opens the HOME power menu (dark sleep-mode screen; HOME about 107 on the Mac VM, 120+ on KVM/virgl: compare, do not pin)" '[ "$HB" -gt 90 ] && [ "$MB" -lt 90 ] && [ $((HB - MB)) -gt 25 ]'
read -r QP < $R/qemu.pid
TAPWAIT=2 tapseq pw-off tap 640 700 >/dev/null 2>&1
S=$(date +%s); for _ in $(seq 90); do kill -0 "$QP" 2>/dev/null || break; sleep 1; done
D=$(( $(date +%s) - S ))
check "tapping Power Off powers the machine off (QEMU exited ${D}s later)" '! kill -0 "$QP" 2>/dev/null'
if [ "$(uname)" = Darwin ]; then echo "SKIP  power.sleep / wake (S3): QEMU's arm64 virt machine has no suspend-to-RAM; device only (RG DS run)"; else
# Sleep: sysbridge power.sleep -> systemctl suspend (S3); QMP system_wakeup resumes the same boot with Azahar still running.
# (No screenshot after resume: grim over virtio-vga-gl wedges the guest after S3 in QEMU; real display resume needs hardware.)
vm_up; sleep 8
BID=$(gx -t 30 'cat /proc/sys/kernel/random/boot_id' | tail -1 | tr -d '\r'); AZ=$(gx -t 30 'pgrep -n -x azahar' | tail -1 | tr -d '\r')
bridge '{"id":1,"cmd":"power.sleep"}' >/dev/null
for _ in $(seq 60); do python3 tools/qmp.py $R/qmp.sock cmd '{"name":"query-status"}' | grep -q suspended && break; sleep 1; done
ST=$(python3 tools/qmp.py $R/qmp.sock cmd '{"name":"query-status"}')
check "power.sleep suspends the machine (QEMU status suspended)" 'echo "$ST" | grep -q suspended'
python3 tools/qmp.py $R/qmp.sock cmd '{"name":"system_wakeup"}' >/dev/null; sleep 6
BID2=$(gx -t 90 'cat /proc/sys/kernel/random/boot_id' | tail -1 | tr -d '\r'); AZ2=$(gx -t 30 'pgrep -n -x azahar' | tail -1 | tr -d '\r')
check "wake resumes the same boot with Azahar still running" '[ -n "$BID" ] && [ "$BID" = "$BID2" ] && [ -n "$AZ" ] && [ "$AZ" = "$AZ2" ]'
R2=$(bridge '{"id":2,"cmd":"ping"}'); check "sysbridge answers after wake" 'echo "$R2" | grep -q "\"ok\": true"'
fi
vm_down
[ $FAILED = 0 ] && echo "power: ALL PASS" || { echo "power: FAILURES"; exit 1; }
