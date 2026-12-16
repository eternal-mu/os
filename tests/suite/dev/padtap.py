#!/usr/bin/python3
"""Run on the RG DS: a virtual gamepad that looks like ROCKNIX's InputPlumber DualSense to SDL (same GUID), to check that
Azahar's button profile reaches HOME / a game without a person at the buttons. Does not test the physical buttons or InputPlumber.
usage: padtap.py <wait_s> <name[:hold_s]> ...   names: a b x y l r up down left right start select home
   a = joystick button 1 (BTN_EAST), b = 0 (BTN_SOUTH), dpad = ABS_HAT0 (Azahar profile 1: button:1 / button:0 / hat:0)"""
import os, struct, sys, time, fcntl
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_ABSBIT = 0x40045564, 0x40045565, 0x40045567
UI_DEV_CREATE, UI_DEV_DESTROY = 0x5501, 0x5502
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
BTN = {'b': 0x130, 'a': 0x131, 'y': 0x133, 'x': 0x134, 'l': 0x136, 'r': 0x137, 'select': 0x13a, 'start': 0x13b, 'home': 0x13c}  # home = BTN_MODE (added for the suite)
HAT = {'up': (0x11, -1), 'down': (0x11, 1), 'left': (0x10, -1), 'right': (0x10, 1)}
fd = os.open('/dev/uinput', os.O_WRONLY)
for t in (EV_KEY, EV_ABS): fcntl.ioctl(fd, UI_SET_EVBIT, t)
# the real DualSense also has the triggers as buttons (0x138/0x139): without them SDL's button indices run two short (select 6 instead of 8, HOME/guide 8 instead of 10)
for c in list(BTN.values()) + [0x138, 0x139]: fcntl.ioctl(fd, UI_SET_KEYBIT, c)
for c in (0x10, 0x11): fcntl.ioctl(fd, UI_SET_ABSBIT, c)
name = b'Sony Interactive Entertainment DualSense Wireless Controller'.ljust(80, b'\0')
absmax, absmin = [0] * 64, [0] * 64
for c in (0x10, 0x11): absmax[c], absmin[c] = 1, -1
os.write(fd, struct.pack('80sHHHHI', name, 3, 0x054c, 0x0ce6, int(os.environ.get('PADVER','0x8111'),16), 0) + struct.pack('64i', *absmax) + struct.pack('64i', *absmin) + b'\0' * 512)
fcntl.ioctl(fd, UI_DEV_CREATE)
def ev(t, c, v): os.write(fd, struct.pack('llHHi', 0, 0, t, c, v))
time.sleep(float(sys.argv[1]))
for a in sys.argv[2:]:
    n, _, h = a.partition(':'); h = float(h or 0.15)
    if n in BTN: ev(EV_KEY, BTN[n], 1); ev(EV_SYN, 0, 0); time.sleep(h); ev(EV_KEY, BTN[n], 0); ev(EV_SYN, 0, 0)
    else: c, v = HAT[n]; ev(EV_ABS, c, v); ev(EV_SYN, 0, 0); time.sleep(h); ev(EV_ABS, c, 0); ev(EV_SYN, 0, 0)
    time.sleep(0.4)
fcntl.ioctl(fd, UI_DEV_DESTROY)
