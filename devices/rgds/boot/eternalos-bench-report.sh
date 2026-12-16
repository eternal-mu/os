#!/bin/sh
# Bench tries only (same flag as eternalos-bench-mute: /flash/eternalos/bench-mute): a snapshot of the network, listeners, units and logs is written to the card's FAT
# (/flash/eternalos/bench-report.log, seen from ROCKNIX afterwards) at 15, 45, 90 and 180 s of uptime, because the journal and ssh may both be unreachable on the
# device (2026-12-16: eternalos-ssh active, port 22 closed, journals empty). Overwritten each time, bounded in size, private (it is not copied anywhere).
FLAG=${ETERNALOS_BENCH_MUTE_FLAG:-/run/eternalos/boot/eternalos/bench-mute}; OUT=${ETERNALOS_BENCH_REPORT:-/run/eternalos/boot/eternalos/bench-report.log}
[ -e "$FLAG" ] || exit 0
snap() {
  { echo "== $(date -u +%FT%TZ) uptime $(cut -d. -f1 /proc/uptime)s boot_id $(cat /proc/sys/kernel/random/boot_id) kernel $(uname -r)"
    echo "-- addresses"; ip -br a 2>&1; ip -4 route 2>&1
    echo "-- listeners"; ss -ltnp 2>&1
    echo "-- units"; systemctl --failed --no-legend 2>&1 | head -20; systemctl is-active eternalos-usbnet eternalos-ssh sysbridge kiosk eternalos-rescue NetworkManager systemd-journald 2>&1
    d=/run/eternalos-ssh; echo "-- $d"; ls -la $d 2>&1; cat $d/env 2>&1
    echo "-- journal dirs"; ls -la /run/log/journal /var/log/journal 2>&1 | head -12
    for u in eternalos-usbnet eternalos-ssh sysbridge eternalos-rescue; do echo "-- journal $u"; journalctl -b --no-pager -o short-monotonic -u $u.service -n 40 2>&1 | tail -40; done
    echo "-- journal (all, last 80)"; journalctl -b --no-pager -o short-monotonic -n 80 2>&1 | tail -80
    echo "-- dmesg (last 80)"; dmesg 2>&1 | tail -80
  } > "$OUT.tmp" 2>&1; head -c 200000 "$OUT.tmp" > "$OUT"; rm -f "$OUT.tmp"; sync
}
t=0; for at in 15 45 90 180; do sleep $((at - t)); t=$at; snap; done
