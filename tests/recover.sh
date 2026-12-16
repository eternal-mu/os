#!/bin/bash
# Items 5+6 headless check: crash recovery, hang watchdog, and real power off / reboot through sysbridge.
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
vm_up; sleep 8
getpid() { for _ in 1 2 3 4 5; do p=$(gx -t 30 'pgrep -n -x azahar' 2>/dev/null | tail -1 | tr -d '\r'); [ -n "$p" ] && { echo $p; return; }; done; }
PID=$(getpid)
gx "kill -ABRT $PID" >/dev/null
OUT=$(gx -t 90 "/opt/eternalos/tests/home-wait.sh $PID" | tail -1); echo "after crash: $OUT"
check "crash (SIGABRT): Azahar is back at HOME in under 45 s (about 4 s on a quiet host)" 'echo "$OUT" | awk "/HOME-AGAIN/ && \$2 < 45 {ok=1} END{exit !ok}"'
PID=$(getpid)
gx "kill -STOP $PID" >/dev/null                      # a hung emulator: process alive, no heartbeats
OUT=$(gx -t 150 "/opt/eternalos/tests/home-wait.sh $PID" | tail -1); echo "after hang: $OUT"
check "hang (SIGSTOP): watchdog restarts Azahar to HOME within 90 s" 'echo "$OUT" | awk "/HOME-AGAIN/ && \$2 < 90 {ok=1} END{exit !ok}"'
B0=$(gx 'cat /proc/sys/kernel/random/boot_id' | tail -1 | tr -d '\r')
bridge '{"id":1,"cmd":"power.reboot"}' >/dev/null
B1=$B0; for i in $(seq 1 40); do sleep 3; B1=$(gx -t 5 'cat /proc/sys/kernel/random/boot_id' 2>/dev/null | tail -1 | tr -d '\r'); [ -n "$B1" ] && [ "$B1" != "$B0" ] && break; done
check "power.reboot really reboots the guest (boot id changes)" '[ -n "$B1" ] && [ "$B1" != "$B0" ]'
QP=$(cat $R/qemu.pid); kill -0 $QP || echo "qemu not running before power.off"
for _ in 1 2 3 4 5 6 7 8; do bridge '{"id":2,"cmd":"power.off"}' 2>/dev/null | grep -q '"ok": true' && break; sleep 5; done
gone=0; for i in $(seq 1 25); do sleep 2; kill -0 $QP 2>/dev/null || { gone=1; break; }; done
check "power.off really powers the VM off (QEMU exits within 50 s)" '[ $gone = 1 ]'
[ $FAILED = 0 ] && echo "recover: ALL PASS" || { echo "recover: FAILURES"; exit 1; }
