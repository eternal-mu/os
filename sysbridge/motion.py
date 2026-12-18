"""Motion for 3DS games: the device's IMU (IIO sysfs) served to Azahar as a local DSU ("otherhook") UDP pad.

Azahar already has a DSU client (src/input_common/udp); its motion device `engine:otherhookudp` reads accel and gyro from a server on
127.0.0.1:26760. This module is that server, so Azahar needs no patch for motion (docs/input.md).

Frames. The IMU's own axes are first rotated into the device frame by its mount matrix (the kernel exposes it as `in_accel_mount_matrix`,
from the device tree). Device frame: x right, y up the top edge, z out of the screen (what IIO calls the natural frame). `rotate` turns that
into the picture's frame when the picture is shown rotated (a sway output transform). Then it goes onto the DSU wire as Azahar's client
expects: accel in g as the gravity vector in (right, out of the screen, down) axes, so a device lying flat face up reads (0, -1, 0); gyro
(pitch, yaw, roll) in degrees per second. Derived from Azahar's own frame comment (core/frontend/input.h) and the sign flips in
udp/client.cpp OnPadData; confirmed only by the unit tests until the first tilt test on the device (release checklist).

The sensor is read only while a client has asked for pad data in the last 5 s (the DSU rule), so a game that is not running costs nothing.
Pure functions up top, the sysfs reader, the protocol state machine (DsuServer, clock-injected) and the socket thread (MotionService) below."""
import functools
import glob
import math
import os
import select
import socket
import struct
import threading
import time
import zlib

DSU_PORT = 26760
PROTOCOL = 1001
T_VERSION, T_PORTS, T_PAD = 0x100000, 0x100001, 0x100002
SUBSCRIBE_S = 5.0     # the DSU rule: a server stops sending when the client has been silent this long
MAX_SUBSCRIBERS = 8   # loopback only, so this is generous: Azahar is the one client
TICK_S = 1 / 60       # 60 Hz: the 3DS HID rate (100 Hz cost 40% more I2C reads for nothing a game can use)
G = 9.80665
IDENTITY = ((1, 0, 0), (0, 1, 0), (0, 0, 1))


def _read(path):
    with open(path) as f:
        return f.read()


# ---- frames ----
def rotation_for_transform(t):
    """Degrees the picture is rotated clockwise for a sway output transform ("normal", "90", "180", "270"); anything else is natural."""
    return {"normal": 0, "90": 90, "180": 180, "270": 270}.get(t, 0)


def rotate(v, deg):
    """Vector in the device frame -> the frame of a picture shown rotated `deg` clockwise (0/90/180/270; anything else is natural). z is kept."""
    x, y, z = v
    return {90: (-y, x, z), 180: (-x, -y, z), 270: (y, -x, z)}.get(deg, (x, y, z))


def parse_mount_matrix(text):
    """IIO mount matrix text ("-1, 0, 0; 0, 1, 0; 0, 0, -1") -> 3x3 tuple. Anything else is the identity."""
    try:
        rows = [tuple(float(c) for c in r.split(",")) for r in text.strip().split(";")]
        if len(rows) == 3 and all(len(r) == 3 for r in rows):
            return tuple(tuple(int(c) if c == int(c) else c for c in r) for r in rows)
    except (AttributeError, ValueError):
        pass
    return IDENTITY


def apply_matrix(m, v):
    return tuple(sum(m[i][j] * v[j] for j in range(3)) for i in range(3))


def to_dsu(accel, gyro, matrix, rotate_deg):
    """accel in m/s2 (specific force: +g up when at rest) and gyro in rad/s, both in the chip's frame -> ((x, y, z) in g, (pitch, yaw, roll) in deg/s)."""
    a = rotate(apply_matrix(matrix, accel), rotate_deg)
    w = rotate(apply_matrix(matrix, gyro), rotate_deg)
    d = 180.0 / math.pi
    return ((-a[0] / G, -a[2] / G, a[1] / G), (w[0] * d, -w[2] * d, w[1] * d))


def dsu_converter(matrix, rotate_deg):
    """to_dsu for one fixed mount matrix and rotation as two 3x3 products (to_dsu is linear): built once from to_dsu itself, so the two cannot drift.
    The 60 Hz tick used to rebuild the matrix and rotation tuples on every sample (about 0.3 ms of the A55's tick)."""
    cols = [to_dsu(e, e, matrix, rotate_deg) for e in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))]   # to_dsu(e, e): accel and gyro halves are independent
    (a00, a10, a20), (a01, a11, a21), (a02, a12, a22) = (c[0] for c in cols)
    (w00, w10, w20), (w01, w11, w21), (w02, w12, w22) = (c[1] for c in cols)

    def convert(accel, gyro):
        x, y, z = accel
        gx, gy, gz = gyro
        return ((a00 * x + a01 * y + a02 * z, a10 * x + a11 * y + a12 * z, a20 * x + a21 * y + a22 * z),
                (w00 * gx + w01 * gy + w02 * gz, w10 * gx + w11 * gy + w12 * gz, w20 * gx + w21 * gy + w22 * gz))
    return convert


# ---- DSU wire ----
def _packet(server_id, typ, payload):
    body = struct.pack("<I", typ) + payload
    head = b"DSUS" + struct.pack("<HHII", PROTOCOL, len(body), 0, server_id)
    pkt = head + body
    return pkt[:8] + struct.pack("<I", zlib.crc32(pkt) & 0xFFFFFFFF) + pkt[12:]


@functools.lru_cache(maxsize=2)
def _pad_info(connected):
    # slot 0, state (2 connected / 0 not), model 2 (full gyro), connection 1 (usb), mac, battery 5 (full), active
    return bytes([0, 2 if connected else 0, 2, 1]) + bytes([0, 0, 0, 0, 0, 1]) + bytes([5, 1 if connected else 0])


def version_packet(server_id):
    return _packet(server_id, T_VERSION, struct.pack("<H", PROTOCOL))


def port_info_packet(server_id, connected):
    return _packet(server_id, T_PORTS, _pad_info(connected))


_PAD_MID = struct.Struct("<I2x6s24xQ6f")   # packet counter, 2 bytes of buttons, sticks (centered), two touch pads (unused), timestamp, accel, gyro
_PAD_STICKS = bytes([0, 0, 128, 128, 128, 128])


def pad_packet(server_id, counter, ts_us, accel, gyro, connected):
    pad = (_pad_info(bool(connected)) + _PAD_MID.pack(counter & 0xFFFFFFFF, _PAD_STICKS, int(ts_us), *accel, *gyro))
    return _packet(server_id, T_PAD, pad)


def parse_request(data):
    """-> (type, body) of a valid client packet, else None (magic, protocol, length and CRC32 all checked)."""
    if len(data) < 20 or data[:4] != b"DSUC":
        return None
    ver, length, crc = struct.unpack_from("<HHI", data, 4)
    if ver != PROTOCOL or length + 16 != len(data) or length < 4:
        return None
    if zlib.crc32(data[:8] + b"\0\0\0\0" + data[12:]) & 0xFFFFFFFF != crc:
        return None
    return struct.unpack_from("<I", data, 16)[0], data[20:]


# ---- the sensor ----
class IioImu:
    """An IIO IMU found by its `name` file, read as polled sysfs attributes (scale applied). read() -> {accel m/s2, gyro rad/s, matrix} or None.
    One device called `name` (accel and gyro together), or two called `<name>-accel` and `<name>-gyro` (the RG DS's icm42607p)."""

    RESCAN_S = 5.0   # a sensor that is not there is looked for this often, not at every 100 Hz tick (each look reads every iio name)
    DIR_CHECK_S = 1.0   # a sensor that was there is checked for this often (two stats); between checks only the six preads run, and a vanished device fails them anyway

    def __init__(self, root="/sys/bus/iio/devices", name="icm42607p", matrix=None, now=time.monotonic):
        self.root, self.name, self.fallback_matrix, self.now = root, name, matrix, now
        self.dirs, self.matrix, self._miss_at = None, None, None   # dirs: {"accel": path, "gyro": path}
        self._scale, self._offset_cache, self._fds = {}, {}, {}   # per device: scales and offsets are read once, the six raw attributes stay open
        self._plan, self._checked_at = None, 0.0   # _plan: [(fd, offset, scale)] x6 (accel xyz, gyro xyz) once a full read has worked; the steady-state read is just these

    def _find(self):
        found = {}
        for d in sorted(glob.glob(os.path.join(self.root, "iio:device*"))):
            try:
                n = _read(os.path.join(d, "name")).strip()
            except OSError:
                continue
            if n == self.name:
                return {"accel": d, "gyro": d}
            if n == self.name + "-accel":
                found["accel"] = d
            elif n == self.name + "-gyro":
                found["gyro"] = d
        return found if len(found) == 2 else None

    def _num(self, kind, name):
        return float(_read(os.path.join(self.dirs["accel" if kind == "accel" else "gyro"], name)).strip())

    def _matrix(self):
        for n in ("in_accel_mount_matrix", "mount_matrix"):
            try:
                return parse_mount_matrix(_read(os.path.join(self.dirs["accel"], n)))
            except OSError:
                pass
        return self.fallback_matrix or IDENTITY

    def _raw(self, kind, attr):
        """One raw attribute through a descriptor kept open (sysfs rereads from offset 0): a read at 100 Hz must not open files."""
        fd = self._fds.get(attr)
        if fd is None:
            fd = self._fds[attr] = os.open(os.path.join(self.dirs["accel" if kind == "accel" else "gyro"], attr), os.O_RDONLY | os.O_CLOEXEC)
        return float(os.pread(fd, 64, 0).strip())

    def _vec(self, kind):
        if kind not in self._scale:
            self._scale[kind] = self._num(kind, f"in_{kind}_scale")
        s = self._scale[kind]
        out = []
        for ax in "xyz":
            if (kind, ax) not in self._offset_cache:
                try:
                    self._offset_cache[(kind, ax)] = self._num(kind, f"in_{kind}_{ax}_offset")
                except (OSError, ValueError):
                    self._offset_cache[(kind, ax)] = 0.0
            out.append((self._raw(kind, f"in_{kind}_{ax}_raw") + self._offset_cache[(kind, ax)]) * s)
        return tuple(out)

    def _forget(self):
        for fd in self._fds.values():
            try:
                os.close(fd)
            except OSError:
                pass
        self.dirs, self._scale, self._offset_cache, self._fds, self._plan = None, {}, {}, {}, None

    def _make_plan(self):
        self._plan = [(self._fds[f"in_{k}_{ax}_raw"], self._offset_cache[(k, ax)], self._scale[k]) for k in ("accel", "anglvel") for ax in "xyz"]

    def read(self):
        try:
            plan = self._plan
            if plan is not None:
                now = self.now()
                if now - self._checked_at < self.DIR_CHECK_S:
                    v = [(float(os.pread(fd, 64, 0)) + off) * sc for fd, off, sc in plan]
                    return {"accel": (v[0], v[1], v[2]), "gyro": (v[3], v[4], v[5]), "matrix": self.matrix}
                self._checked_at = now
            if not self.dirs or not all(os.path.isdir(d) for d in self.dirs.values()):
                self._forget()
                if self._miss_at is not None and self.now() - self._miss_at < self.RESCAN_S:
                    return None
                self.dirs = self._find()
                self.matrix = None
                if not self.dirs:
                    self._miss_at = self.now()
                    return None
                self._miss_at = None
            if self.matrix is None:
                self.matrix = self._matrix()
            r = {"accel": self._vec("accel"), "gyro": self._vec("anglvel"), "matrix": self.matrix}
            if self._plan is None:
                self._make_plan()
                self._checked_at = self.now()
            return r
        except (OSError, ValueError):
            self._forget()   # the device may have re-probed under another number: find it again next time
            return None


# ---- the server ----
class DsuServer:
    """Protocol state: who asked for pad data and what to send them. No sockets and no sleeping; `now` is passed in (tests drive it)."""

    def __init__(self, imu, enabled=lambda: True, rotate=0, server_id=None, clock=time.time):
        self.imu, self.enabled, self.rotate, self.clock = imu, enabled, rotate, clock
        self.server_id = server_id if server_id is not None else int(clock()) & 0xFFFFFFFF
        self.counter = int(clock() * 100) & 0xFFFFFFFF   # time-seeded: a restarted sysbridge never goes below what Azahar already saw
        self.subs = {}                                    # addr -> last request time
        self._conv = None

    def subscribers(self, now):
        self.subs = {a: t for a, t in self.subs.items() if now - t <= SUBSCRIBE_S}
        return list(self.subs)

    def _connected(self, sample):
        return bool(self.enabled()) and sample is not None

    def handle(self, data, addr, now):
        """One client datagram -> [(addr, reply)]. Pad data is not answered here: the request subscribes, tick() sends."""
        req = parse_request(data)
        if req is None:
            return []
        typ, _ = req
        if typ == T_VERSION:
            return [(addr, version_packet(self.server_id))]
        if typ == T_PORTS:
            return [(addr, port_info_packet(self.server_id, self._connected(self.imu.read())))]
        if typ == T_PAD:
            if addr in self.subs or len(self.subscribers(now)) < MAX_SUBSCRIBERS:
                self.subs[addr] = now
        return []

    def _convert(self, matrix):
        """The accel/gyro converter for this mount matrix and the rotation (rebuilt only when the matrix changes: once per device)."""
        c = self._conv
        if c is None or c[0] != matrix:
            c = self._conv = (matrix, dsu_converter(matrix, self.rotate))
        return c[1]

    def tick(self, now):
        """Packets for every current subscriber (one sensor read). Nobody subscribed: the sensor is not touched."""
        subs = self.subscribers(now)
        if not subs:
            return []
        on = bool(self.enabled())
        r = self.imu.read() if on else None
        if on and r is None:
            return []
        self.counter = (self.counter + 1) & 0xFFFFFFFF
        accel, gyro = (self._convert(r["matrix"])(r["accel"], r["gyro"]) if r else ((0.0,) * 3, (0.0,) * 3))
        pkt = pad_packet(self.server_id, self.counter, now * 1e6, accel, gyro, r is not None)
        return [(a, pkt) for a in subs]


IDLE_WAIT_S = 1.0   # no subscriber: was 0.25 (docs/performance.md 5.5)


class MotionService:
    """DsuServer on a UDP socket, loopback only, one daemon thread."""

    def __init__(self, imu, enabled=lambda: True, rotate=0, port=DSU_PORT, host="127.0.0.1"):
        self.server = DsuServer(imu, enabled=enabled, rotate=rotate)
        self.host, self.want_port, self.port, self.sock, self.thread = host, port, None, None, None
        self.stop_flag = threading.Event()

    def start(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((self.host, self.want_port))
        self.port = self.sock.getsockname()[1]
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_flag.set()
        if self.thread:
            self.thread.join(2)
        if self.sock:
            self.sock.close()

    def _loop(self):
        nxt = time.monotonic()
        while not self.stop_flag.is_set():
            idle = not self.server.subs
            wait = IDLE_WAIT_S if idle else max(0.0, nxt - time.monotonic())  # idle: a DSU packet wakes the select at once, the timer only serves stop()
            try:
                if select.select([self.sock], [], [], wait)[0]:
                    data, addr = self.sock.recvfrom(256)
                    for a, p in self.server.handle(data, addr, time.time()):
                        self.sock.sendto(p, a)
            except OSError:
                if self.stop_flag.is_set():
                    return
                time.sleep(0.1)
                continue
            now = time.monotonic()
            if now >= nxt:
                nxt = now + TICK_S
                try:
                    for a, p in self.server.tick(time.time()):
                        self.sock.sendto(p, a)
                except OSError:
                    pass


def from_profile(profile):
    """The device profile's `motion` block: {"iio": "<device name>" | null (no IMU), "rotate": 0|90|180|270, "mount_matrix": [[..],[..],[..]]}.
    -> {name, rotate, matrix} or None when the device has no IMU."""
    m = (profile or {}).get("motion")
    if not isinstance(m, dict) or not m.get("iio"):
        return None
    mm = m.get("mount_matrix")
    matrix = tuple(tuple(r) for r in mm) if isinstance(mm, list) and len(mm) == 3 and all(isinstance(r, list) and len(r) == 3 for r in mm) else None
    return {"name": m["iio"], "rotate": m.get("rotate") if m.get("rotate") in (0, 90, 180, 270) else 0, "matrix": matrix}
