#!/bin/bash
# VM check: zram swap is active after boot (zstd, about 50% of RAM, priority 100) and holds pages under memory pressure. Mac: ETERNALOS_WORK=... tests/zram-vm.sh
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd); export R=${R:-${ETERNALOS_WORK:-$HOME/eternalos/work}}; source "$HERE/tests/lib.sh"; FAILED=0
if [ "$(uname)" = Darwin ]; then "$HERE/host/mac/run.sh" --headless --keep | tail -1; else vm_up; fi
sleep 20
gx 'swapon --show; cat /sys/block/zram0/comp_algorithm; grep -E "MemTotal|SwapTotal" /proc/meminfo; systemctl is-active eternalos-zram.service'
check "eternalos-zram.service ran" "[ \"\$(gx 'systemctl is-active eternalos-zram.service' | tr -d '\r\n ')\" = active ]"
check "zram0 is swap at priority 100" "gx 'swapon --show=NAME,PRIO --noheadings' | grep -q 'zram0 *100'"
check "compressor is zstd" "gx 'cat /sys/block/zram0/comp_algorithm' | grep -q '\[zstd\]'"
check "size is 45..55% of MemTotal" "[ \"\$(gx \"awk '/MemTotal/{t=\\\$2} /SwapTotal/{s=\\\$2} END{print int(s*100/t)}' /proc/meminfo\" | tr -d '\r\n ')\" -ge 45 ] && [ \"\$(gx \"awk '/MemTotal/{t=\\\$2} /SwapTotal/{s=\\\$2} END{print int(s*100/t)}' /proc/meminfo\" | tr -d '\r\n ')\" -le 55 ]"
# pressure: a 600 MB blob in a 300 MB cgroup (swap allowed) must be pushed out to zram while it is still alive
O=$(gx 'systemd-run --scope -q -p MemoryMax=300M python3 -c "b=bytearray(b\"ab\"*300*1024*1024); import time; time.sleep(6)" & sleep 4; v=$(cut -d" " -f1 /sys/block/zram0/mm_stat); wait; echo MM=$v' | tr -d '\r' | grep -o 'MM=[0-9]*' | tail -1 | cut -d= -f2)   # the shell prints a "Done" line for the job: read the value by tag
check "pages were pushed into zram under pressure (mm_stat orig_data_size = $O bytes)" "[ '$O' -gt 100000000 ] 2>/dev/null"
[ $FAILED = 0 ] && echo "zram-vm: ALL PASS" || echo "zram-vm: FAILURES"
vm_down; exit $FAILED
