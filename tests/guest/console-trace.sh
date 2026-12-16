#!/bin/sh
# Debug aid (tests/system-update.sh with TRACE=1): the guest keeps writing to its serial console, which QEMU also records ($R/serial.log),
# so a hung guest leaves its last words: kernel messages at loglevel 7, the journal of the units that matter, and a heartbeat with load,
# free memory, uninterruptible tasks and Azahar's state every 3 s. Run it detached (systemd-run).
dmesg -n 7; echo 7 > /proc/sys/kernel/printk
C=/dev/ttyAMA0
journalctl -f -n0 -k -o short-monotonic > $C 2>&1 &
journalctl -f -n0 -o short-monotonic -u sysbridge -u kiosk -u systemd-logind -u ota-health -u ota-fakeboot > $C 2>&1 &
while :; do
  set -- $(cat /proc/loadavg); az=$(pgrep -x azahar | head -1)
  echo "HB up=$(cut -d' ' -f1 /proc/uptime) load=$1 memavail=$(awk '/MemAvail/{print $2}' /proc/meminfo)k D=$(ps -eo stat,comm | awk '$1 ~ /^D/{printf "%s ", $2}') az=${az:-none} azst=$(cut -d' ' -f3 /proc/${az:-0}/stat 2>/dev/null)" > $C
  sleep 3
done
