#!/bin/bash
# Items 5+6 headless check: crash recovery, hang watchdog, and real power off / reboot through sysbridge.
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
vm_up; sleep 8
PID=$(gx 'pgrep -n -x azahar' | tail -1 | tr -d '\r')
gx "kill -SEGV $PID" >/dev/null
OUT=$(gx -t 90 "/opt/eternalos/tests/home-wait.sh $PID" | tail -1); echo "after crash: $OUT"
check "crash (SIGSEGV): Azahar is back at HOME in under 20 s" 'echo "$OUT" | awk "/HOME-AGAIN/ && \$2 < 20 {ok=1} END{exit !ok}"'
PID=$(gx 'pgrep -n -x azahar' | tail -1 | tr -d '\r')
gx "kill -STOP $PID" >/dev/null                      # a hung emulator: process alive, no heartbeats
OUT=$(gx -t 120 "/opt/eternalos/tests/home-wait.sh $PID" | tail -1); echo "after hang: $OUT"
check "hang (SIGSTOP): watchdog restarts Azahar to HOME within 45 s" 'echo "$OUT" | awk "/HOME-AGAIN/ && \$2 < 45 {ok=1} END{exit !ok}"'
B0=$(gx 'cat /proc/sys/kernel/random/boot_id' | tail -1 | tr -d '\r')
bridge '{"id":1,"cmd":"power.reboot"}' >/dev/null
B1=$B0; for i in $(seq 1 40); do sleep 3; B1=$(gx -t 5 'cat /proc/sys/kernel/random/boot_id' 2>/dev/null | tail -1 | tr -d '\r'); [ -n "$B1" ] && [ "$B1" != "$B0" ] && break; done
check "power.reboot really reboots the guest (boot id changes)" '[ -n "$B1" ] && [ "$B1" != "$B0" ]'
sleep 15; QP=$(cat $R/qemu.pid); kill -0 $QP || echo "qemu not running before power.off"
bridge '{"id":2,"cmd":"power.off"}' >/dev/null
gone=0; for i in $(seq 1 25); do sleep 2; kill -0 $QP 2>/dev/null || { gone=1; break; }; done
check "power.off really powers the VM off (QEMU exits within 50 s)" '[ $gone = 1 ]'
[ $FAILED = 0 ] && echo "recover: ALL PASS" || { echo "recover: FAILURES"; exit 1; }
