#!/usr/bin/env python3
"""Test headphone jack: a uinput device 'eternalos-test-jack' with SW_HEADPHONE_INSERT. Follows /run/jack-state ("0"/"1")."""
import fcntl, os, struct, sys, time
UI_SET_EVBIT, UI_SET_SWBIT, UI_DEV_CREATE = 0x40045564, 0x4004556D, 0x5501
EV_SYN, EV_SW, SW_HEADPHONE_INSERT = 0, 5, 2
fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
fcntl.ioctl(fd, UI_SET_EVBIT, EV_SW); fcntl.ioctl(fd, UI_SET_EVBIT, EV_SYN); fcntl.ioctl(fd, UI_SET_SWBIT, SW_HEADPHONE_INSERT)
os.write(fd, struct.pack("80sHHHHI", b"eternalos-test-jack", 0x19, 1, 1, 1, 0) + bytes(256 * 4))
fcntl.ioctl(fd, UI_DEV_CREATE)
open("/run/jack.pid", "w").write(str(os.getpid()))
STATE = "/run/jack-state"; last = None
while True:
    try:
        v = int(open(STATE).read().strip() or 0)
    except (OSError, ValueError):
        v = 0
    if v != last:
        t = time.time(); s, us = int(t), int((t % 1) * 1e6)
        os.write(fd, struct.pack("qqHHi", s, us, EV_SW, SW_HEADPHONE_INSERT, v) + struct.pack("qqHHi", s, us, EV_SYN, 0, 0))
        last = v
    time.sleep(0.1)
