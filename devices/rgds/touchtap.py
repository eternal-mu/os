#!/usr/bin/python3
"""Run on the RG DS: a virtual touchscreen with the GT911's name and ids (sway sees the same identifier as the real
panels, so ROCKNIX's seat rules apply), then taps. Checks that touch reaches the Azahar window under sway without a finger.
It carries no libinput calibration matrix (that is keyed on the real I2C path), so it spans the whole 1280x480 layout:
virtual x in 0..639 covers DSI-2 (left half of the layout) and 640..1279 would be DSI-1; the range here is 0..1279.
usage: touchtap.py <wait_s> <layout_x> <layout_y> [<layout_x> <layout_y> ...]   (layout pixels, 0..1279 x 0..479)"""
import os, struct, sys, time, fcntl
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_ABSBIT, UI_SET_PROPBIT = 0x40045564, 0x40045565, 0x40045567, 0x4004556e
UI_DEV_CREATE, UI_DEV_DESTROY = 0x5501, 0x5502
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
fd = os.open('/dev/uinput', os.O_WRONLY)
for t in (EV_KEY, EV_ABS): fcntl.ioctl(fd, UI_SET_EVBIT, t)
fcntl.ioctl(fd, UI_SET_KEYBIT, 0x14a); fcntl.ioctl(fd, UI_SET_PROPBIT, 1)
AX, AY, SLOT, TID, MX, MY = 0, 1, 0x2f, 0x39, 0x35, 0x36
for c in (AX, AY, SLOT, TID, MX, MY): fcntl.ioctl(fd, UI_SET_ABSBIT, c)
mx, mn = [0] * 64, [0] * 64
mx[AX] = mx[MX] = 1279; mx[AY] = mx[MY] = 479; mx[SLOT] = 9; mx[TID] = 65535
name = b'Goodix Capacitive TouchScreen'.ljust(80, b'\0')
os.write(fd, struct.pack('80sHHHHI', name, 3, 0x416, 0x38f, 0x100, 0) + struct.pack('64i', *mx) + struct.pack('64i', *mn) + b'\0' * 512)
fcntl.ioctl(fd, UI_DEV_CREATE)
def ev(t, c, v): os.write(fd, struct.pack('llHHi', 0, 0, t, c, v))
time.sleep(float(sys.argv[1]))
a = [int(v) for v in sys.argv[2:]]
for x, y in zip(a[::2], a[1::2]):
    ev(EV_ABS, SLOT, 0); ev(EV_ABS, TID, 1); ev(EV_ABS, MX, x); ev(EV_ABS, MY, y); ev(EV_ABS, AX, x); ev(EV_ABS, AY, y); ev(EV_KEY, 0x14a, 1); ev(EV_SYN, 0, 0)
    time.sleep(0.15)
    ev(EV_ABS, SLOT, 0); ev(EV_ABS, TID, -1); ev(EV_KEY, 0x14a, 0); ev(EV_SYN, 0, 0)
    time.sleep(0.5)
fcntl.ioctl(fd, UI_DEV_DESTROY)
