"""A virtual keyboard through /dev/uinput (no dependencies), for the few key taps the DS modes need that melonDS only takes as keys
(its save/load-state shortcuts). Root or a udev rule for the user is required."""
import fcntl, os, struct, time

KEYS = {"shift": 42, "f1": 59, "f2": 60, "f3": 61, "f4": 62, "f5": 63, "f6": 64, "f7": 65, "f8": 66, "b": 48, "v": 47, "f11": 87}
UI_SET_EVBIT, UI_SET_KEYBIT, UI_DEV_SETUP, UI_DEV_CREATE, UI_DEV_DESTROY = 0x40045564, 0x40045565, 0x405C5503, 0x5501, 0x5502


class Keyboard:
    def __init__(self, name="eternalos-modes-kbd"):
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, 1)
        for c in KEYS.values(): fcntl.ioctl(self.fd, UI_SET_KEYBIT, c)
        fcntl.ioctl(self.fd, UI_DEV_SETUP, struct.pack("HHHH80sI", 3, 0x1209, 0xD005, 1, name.encode(), 0))
        fcntl.ioctl(self.fd, UI_DEV_CREATE)
        time.sleep(0.5)  # let the compositor pick the new device up

    def _ev(self, t, c, v): os.write(self.fd, struct.pack("llHHi", 0, 0, t, c, v))

    def tap(self, *keys, hold=0.08):
        codes = [KEYS[k] for k in keys]
        for c in codes: self._ev(1, c, 1)
        self._ev(0, 0, 0); time.sleep(hold)
        for c in reversed(codes): self._ev(1, c, 0)
        self._ev(0, 0, 0)

    def close(self):
        try: fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        finally: os.close(self.fd)
