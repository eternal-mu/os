#!/bin/sh
# Bench tries only: with /flash/eternalos/bench-failsafe on the card (tryboot.sh writes the SECONDS into it, default 120; never part of the build output, so never in a public build)
# this boot reboots itself after that many seconds of kernel uptime unless /run/eternalos/failsafe-disarm exists. The one-shot was consumed before the kernel started, so the
# reboot lands on ROCKNIX. Disarm: `touch /run/eternalos/failsafe-disarm` (ssh) or `rescue disarm`; extend/re-arm: rewrite the seconds in the file (or `rescue extend N`, which also
# clears the disarm file). Behind this the hardware watchdog (armed by U-Boot, fed by systemd) still resets a wedged userspace.
# Order of events at the deadline: a line in /flash/eternalos/last-boot.log, a clean `systemctl reboot --no-block`, 30 s later a forced sysrq reboot.
FLAG=${ETERNALOS_FAILSAFE_FILE:-/run/eternalos/boot/eternalos/bench-failsafe}; DISARM=${ETERNALOS_FAILSAFE_DISARM:-/run/eternalos/failsafe-disarm}
LOG=${ETERNALOS_FAILSAFE_LOG:-/run/eternalos/boot/eternalos/last-boot.log}; UPT=${ETERNALOS_FAILSAFE_UPTIME:-/proc/uptime}
POLL=${ETERNALOS_FAILSAFE_POLL:-2}; GRACE=${ETERNALOS_FAILSAFE_GRACE:-30}
REBOOT=${ETERNALOS_FAILSAFE_REBOOT:-systemctl --no-block reboot}
FORCE=${ETERNALOS_FAILSAFE_FORCE:-"sh -c 'echo 1 > /proc/sys/kernel/sysrq; echo s > /proc/sysrq-trigger; sleep 2; echo b > /proc/sysrq-trigger'"}
[ -e "$FLAG" ] || exit 0
secs() { m=$(tr -dc '0-9' < "$FLAG" 2>/dev/null | head -c 5); case $m in ""|0*) m=120;; esac; echo "$m"; }
say() { echo "eternalos-bench-failsafe: $*" 2>/dev/null > /dev/kmsg; }
say "armed: reboot to ROCKNIX at $(secs) s of uptime unless $DISARM exists"
while :; do
  [ -e "$FLAG" ] || { say "flag gone: inert"; exit 0; }
  up=$(cut -d. -f1 "$UPT"); m=$(secs)
  if [ "$up" -ge "$m" ] && [ ! -e "$DISARM" ]; then
    say "deadline ($m s) reached and not disarmed: rebooting"
    { echo "eternalos-bench-failsafe: $(date -u +%FT%TZ) uptime ${up}s >= ${m}s, not disarmed: rebooting to ROCKNIX"; } >> "$LOG" 2>/dev/null; sync
    eval "$REBOOT"; sleep "$GRACE"
    say "still up ${GRACE}s after the reboot request: sysrq reboot"; { echo "eternalos-bench-failsafe: still up, forced (sysrq) reboot"; } >> "$LOG" 2>/dev/null; sync
    eval "$FORCE"; sleep "$GRACE"; exit 1
  fi
  sleep "$POLL"
done
