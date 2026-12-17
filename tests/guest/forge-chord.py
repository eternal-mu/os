#!/usr/bin/env python3
"""Runs INSIDE the VM (root). What a compromised kiosk process could do: make a uinput keyboard named like the real one and hold the
confirmation chord on it. buttons.py must not pass these keys to sysbridge (SR-06: tests/confirm-vm.sh).   forge-chord.py KEY KEY SECONDS"""
import sys, time
sys.path.insert(0, "/opt/eternalos/sysbridge")
import buttons
a, b, secs = buttons.keycode(sys.argv[1]), buttons.keycode(sys.argv[2]), float(sys.argv[3])
u = buttons.Uinput("virtio-forged-keyboard", [a, b])   # the qemu profile matches names containing "virtio"
time.sleep(4)                                          # buttons.py rescans the inputs every 3 s
for k in (a, b):
    u.emit(buttons.EV_KEY, k, 1)
u.emit(buttons.EV_SYN, 0, 0)
time.sleep(secs)
for k in (a, b):
    u.emit(buttons.EV_KEY, k, 0)
u.emit(buttons.EV_SYN, 0, 0)
time.sleep(0.5)
u.close()
