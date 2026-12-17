"""The handheld's lid (RG DS: a hall switch, evdev EV_SW / SW_LID). The input device is found by its switch capability (bit SW_LID in
/sys/class/input/eventN/device/capabilities/sw), never by name or number. `power.status` carries `lid` (true = closed) only when such a device exists.
Pure stdlib; every system touch is injectable so the tests feed a fake evdev stream."""
import fcntl
import os
import struct

EV_SW, SW_LID = 5, 0
EVFMT = "llHHi"                 # struct input_event on a 64-bit kernel (timeval, type, code, value)
EVSZ = struct.calcsize(EVFMT)
EVIOCGSW_LEN = 8


def has_lid_cap(sw_caps):
    """`capabilities/sw` is hex words, most significant first, each as wide as a long (space separated); SW_LID is bit 0 of the last word."""
    try:
        return bool(int(sw_caps.split()[-1], 16) & (1 << SW_LID))
    except (ValueError, IndexError):
        return False


def find_lid_node(sysroot="/sys", devroot="/dev/input", listdir=os.listdir, read=None):
    """-> '/dev/input/eventN' of the first input device that declares SW_LID, else None."""
    def rd(p):
        try:
            with open(p) as f:
                return f.read()
        except OSError:
            return ""
    read = read or rd
    base = os.path.join(sysroot, "class/input")
    try:
        names = sorted(n for n in listdir(base) if n.startswith("event"))
    except OSError:
        return None
    for n in names:
        if has_lid_cap(read(os.path.join(base, n, "device/capabilities/sw"))):
            return os.path.join(devroot, n)
    return None


def parse_events(buf):
    """-> [(type, code, value)] for whole input_event records in buf (a trailing partial record is ignored)."""
    return [struct.unpack_from(EVFMT, buf, i)[2:] for i in range(0, len(buf) - len(buf) % EVSZ, EVSZ)]


def _ioc_r(nr, size):
    return (2 << 30) | (size << 16) | (ord("E") << 8) | nr


class LidSwitch:
    """status() -> {"lid": bool} or {} (no lid switch). Reads what the kernel queued since the last call; the first call also asks for the
    switch's present state (EVIOCGSW), so a lid already closed at boot is seen."""

    def __init__(self, finder=find_lid_node, opener=None, initial=None):
        self._finder, self._open, self._initial = finder, opener or self._real_open, initial or self._real_initial
        self.fd, self.closed, self._tried = None, False, False

    @staticmethod
    def _real_open(path):
        return os.open(path, os.O_RDONLY | os.O_NONBLOCK)

    @staticmethod
    def _real_initial(fd):
        buf = fcntl.ioctl(fd, _ioc_r(0x1b, EVIOCGSW_LEN), b"\0" * EVIOCGSW_LEN)
        return bool(buf[0] >> SW_LID & 1)

    def _connect(self):
        self._tried = True
        path = self._finder()
        if not path:
            return
        try:
            self.fd = self._open(path)
        except OSError:
            return
        try:
            self.closed = bool(self._initial(self.fd))
        except OSError:
            pass

    def status(self):
        if not self._tried:
            self._connect()
        if self.fd is None:
            return {}
        while True:
            try:
                buf = os.read(self.fd, EVSZ * 32)
            except BlockingIOError:
                break
            except OSError:
                break
            if not buf:
                break
            for typ, code, val in parse_events(buf):
                if typ == EV_SW and code == SW_LID:
                    self.closed = bool(val)
        return {"lid": self.closed}
