#!/bin/sh
# Runs from eternalos-usbnet.sh when the command line has eternalos.selftest=wdt-hang or wdt-panic (devices/rgds/preflight.sh, qemu with an i6300esb watchdog).
# Proves, in the booted system: systemd holds the watchdog (RuntimeWatchdogSec), and that a hung PID 1 / a panicked kernel ends in a RESET by the watchdog
# (the VM test passes panic=0 for the panic case, so no `panic=` reboot can mask it). On the device the same two commands are the supervised hang test.
M=$(sed -n 's/.*eternalos.selftest=\(wdt-[a-z]*\).*/\1/p' /proc/cmdline)
say() { echo "ETERNALOS-WDT-TEST $*" > /dev/kmsg; }
for _ in 1 2 3 4 5 6 7 8 9 10; do ls -l /proc/1/fd 2>/dev/null | grep -q watchdog && break; sleep 1; done
if ls -l /proc/1/fd 2>/dev/null | grep -q watchdog; then say "systemd-holds-watchdog"; else say "systemd-does-NOT-hold-watchdog"; fi
say "kiosk-load=$(systemctl show -p LoadState --value kiosk.service 2>/dev/null)"
say "$(journalctl -b -o cat -u init.scope 2>/dev/null | grep -i 'watchdog' | head -3 | tr '\n' ' ')"
case $M in
  wdt-hang)  say "hang-now"; sleep 1; kill -SEGV 1;;                                         # systemd's crash handler freezes PID 1: it stops feeding the watchdog
  wdt-panic) say "panic-now"; sleep 1; echo 1 > /proc/sys/kernel/sysrq; echo c > /proc/sysrq-trigger;;
esac
