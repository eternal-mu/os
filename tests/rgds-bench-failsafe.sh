#!/bin/bash
# devices/rgds/boot/eternalos-bench-failsafe.sh with a fake clock (uptime file), fake reboot and fake forced reboot: no flag = inert, armed fires, disarmed does not,
# extend re-arms/changes the deadline, the forced reboot follows when the clean one does not take.
set -u; HERE=$(cd "$(dirname "$0")/.." && pwd); S=$HERE/devices/rgds/boot/eternalos-bench-failsafe.sh; T=$(mktemp -d); trap 'find "${T:?}" -mindepth 1 -delete; rmdir "$T"' EXIT; fail=0
ok() { echo "PASS  $*"; }; bad() { echo "FAIL  $*"; fail=1; }
export ETERNALOS_FAILSAFE_FILE=$T/flag ETERNALOS_FAILSAFE_DISARM=$T/disarm ETERNALOS_FAILSAFE_LOG=$T/last-boot.log ETERNALOS_FAILSAFE_UPTIME=$T/up ETERNALOS_FAILSAFE_POLL=0.2 ETERNALOS_FAILSAFE_GRACE=1
export ETERNALOS_FAILSAFE_REBOOT="echo reboot >> $T/calls" ETERNALOS_FAILSAFE_FORCE="echo force >> $T/calls"
run() { : > "$T/calls"; : > "$T/last-boot.log"; sh "$S" & P=$!; sleep "$1"; kill $P 2>/dev/null; wait $P 2>/dev/null; }
echo "100.00 1.0" > "$T/up"
rm -f "$ETERNALOS_FAILSAFE_FILE"; run 1; [ ! -s "$T/calls" ] && ok "no flag: inert (exits at once, never reboots even past any deadline)" || bad "no flag but it acted"
echo "5000.00 1.0" > "$T/up"; run 1; [ ! -s "$T/calls" ] && ok "no flag, long uptime: inert" || bad "no flag but it acted"
echo 600 > "$ETERNALOS_FAILSAFE_FILE"; echo "100.00 1.0" > "$T/up"; run 1; [ ! -s "$T/calls" ] && ok "armed 600 s, uptime 100 s: waits" || bad "fired early: $(cat $T/calls)"
echo "601.00 1.0" > "$T/up"; run 1; grep -qx reboot "$T/calls" && ok "armed 600 s, uptime 601 s: clean reboot requested" || bad "did not reboot"
grep -q 'not disarmed: rebooting to ROCKNIX' "$T/last-boot.log" && ok "the reason is in last-boot.log" || bad "no last-boot.log line"
run 3; grep -qx force "$T/calls" && ok "clean reboot did not take: forced (sysrq) reboot after the grace" || bad "no forced reboot: $(cat $T/calls)"
: > "$ETERNALOS_FAILSAFE_DISARM"; run 1; [ ! -s "$T/calls" ] && ok "disarmed: does not fire past the deadline" || bad "fired while disarmed"
echo 1200 > "$ETERNALOS_FAILSAFE_FILE"; rm -f "$ETERNALOS_FAILSAFE_DISARM"; run 1; [ ! -s "$T/calls" ] && ok "extended to 1200 s (uptime 601 s): waits" || bad "fired after extend"
: > "$T/calls"; sh "$S" & P=$!; sleep 0.5; echo 50 > "$ETERNALOS_FAILSAFE_FILE"; sleep 1; kill $P 2>/dev/null; wait $P 2>/dev/null; grep -qx reboot "$T/calls" && ok "minutes rewritten while running: new deadline honoured" || bad "rewrite not noticed"
echo garbage > "$ETERNALOS_FAILSAFE_FILE"; echo "100.00 1.0" > "$T/up"; run 1; [ ! -s "$T/calls" ] && ok "unreadable minutes: default 120 s, no early fire (uptime 100 s)" || bad "fired on garbage"
exit $fail
