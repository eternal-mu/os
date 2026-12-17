#!/bin/sh
# Bench tries only (same flag as bench-mute: /flash/eternalos/bench-mute): a snapshot of the network, listeners, units and logs is written to the card's FAT
# (/flash/eternalos/bench-report.log, seen from ROCKNIX afterwards) at 15, 45, 90 and 180 s of uptime, because the journal and ssh may both be unreachable on the
# device (2026-12-16: eternalos-ssh active, port 22 closed, journals empty). Overwritten each time, bounded in size, private (it is not copied anywhere).
FLAG=${ETERNALOS_BENCH_MUTE_FLAG:-/run/eternalos/boot/eternalos/bench-mute}; OUT=${ETERNALOS_BENCH_REPORT:-/run/eternalos/boot/eternalos/bench-report.log}
[ -e "$FLAG" ] || exit 0
snap() {
  { echo "== $(date -u +%FT%TZ) uptime $(cut -d. -f1 /proc/uptime)s boot_id $(cat /proc/sys/kernel/random/boot_id) kernel $(uname -r)"
    echo "-- addresses"; ip -br a 2>&1; ip -4 route 2>&1
    echo "-- link counters / neighbours"; ip -s link show dev usb0 2>&1 | head -8; ip neigh 2>&1; ip -6 neigh 2>&1; ss -tn 2>&1 | head
    echo "-- sniff (first sight of each flow on usb0, python AF_PACKET)"; cat "$OUT.sniff" 2>&1 | head -60
    echo "-- listeners"; ss -ltnp 2>&1
    echo "-- units"; systemctl --failed --no-legend 2>&1 | head -20; systemctl is-active eternalos-usbnet eternalos-ssh sysbridge kiosk eternalos-rescue NetworkManager systemd-journald 2>&1
    d=/run/eternalos-ssh; echo "-- $d"; ls -la $d 2>&1; cat $d/env 2>&1
    echo "-- journal dirs"; ls -la /run/log/journal /var/log/journal 2>&1 | head -12
    for u in eternalos-usbnet eternalos-ssh sysbridge eternalos-rescue; do echo "-- journal $u"; journalctl -b --no-pager -o short-monotonic -u $u.service -n 40 2>&1 | tail -40; done
    echo "-- journal (all, last 80)"; journalctl -b --no-pager -o short-monotonic -n 80 2>&1 | tail -80
    echo "-- dmesg (last 80)"; dmesg 2>&1 | tail -80
  } > "$OUT.tmp" 2>&1; head -c 200000 "$OUT.tmp" > "$OUT"; rm -f "$OUT.tmp"; sync
}
# first sight of every flow on the USB link (who talks to us, from when, to which port): the lease said "the ssh tunnel does not reach the device" while both listeners were up
if command -v python3 >/dev/null 2>&1; then python3 - "$OUT.sniff" <<'PY' &
import socket, struct, sys, time
out = sys.argv[1]; seen = {}; t0 = time.time()
try:
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3)); s.bind(("usb0", 0)); s.settimeout(1.0)
except Exception as e:
    open(out, "w").write("sniff: %s\n" % e); sys.exit(0)
last = 0
while time.time() - t0 < 170:
    try:
        b = s.recv(2048)
    except socket.timeout:
        b = b""
    if len(b) >= 14:
        et = struct.unpack("!H", b[12:14])[0]; k = None
        if et == 0x0806: k = "arp op%d" % struct.unpack("!H", b[20:22])[0]
        elif et == 0x0800 and len(b) >= 34:
            pr = b[23]; src = socket.inet_ntoa(b[26:30]); dst = socket.inet_ntoa(b[30:34]); ihl = (b[14] & 15) * 4
            if pr in (6, 17) and len(b) >= 14 + ihl + 4:
                sp, dp = struct.unpack("!HH", b[14 + ihl:18 + ihl]); fl = b[14 + ihl + 13] if pr == 6 and len(b) > 14 + ihl + 13 else 0
                k = "ip4 %s %s:%d>%s:%d%s" % ("tcp" if pr == 6 else "udp", src, sp, dst, dp, " SYN" if pr == 6 and fl & 2 else "")
            else: k = "ip4 proto%d %s>%s" % (pr, src, dst)
        elif et == 0x86dd and len(b) >= 54:
            nh = b[20]; k = "ip6 nh%d %s>%s" % (nh, socket.inet_ntop(socket.AF_INET6, b[22:38]), socket.inet_ntop(socket.AF_INET6, b[38:54]))
            if nh == 6 and len(b) >= 58: k += " port%d" % struct.unpack("!H", b[56:58])[0] + (" SYN" if b[67 - 0] & 2 and len(b) > 67 else "")
            if nh == 58: k += " icmp6 type%d" % b[54]
        if k and k not in seen:
            seen[k] = "%.1fs" % (time.time() - t0)
    if time.time() - last > 5:
        last = time.time(); open(out, "w").write("".join("%s  %s\n" % (v, k) for k, v in sorted(seen.items(), key=lambda x: x[1]))[:6000])
PY
fi
t=0; for at in 15 45 80 110; do sleep $((at - t)); t=$at; snap; done
