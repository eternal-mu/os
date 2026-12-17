"""The lower screen while the PSP home runs on a two-screen handheld (the RG DS): the XMB is on the main screen, the lower one is a panel of touch zones
(the classic consoles' bottom panel, now with buttons). The XMB needs a PSP's buttons and a DS has them all; what it lacks is the PS button, so HOME is a
zone too (it opens the same quick overlay as holding HOME). A tap in a zone is one control line to the patched PPSSPP (ppsspp/eternalos: `key cross`,
`overlay toggle`), so it works the same under any compositor and with the overlay open.

Pure functions and a small reader: the layout and the hit test, the panel picture, the touch device's events -> zones, and a thread that reads the touch device.
Nothing here logs where a finger was."""
import fcntl, os, select, struct, sys, threading

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", ".."), "/opt/eternalos"):
    if os.path.isdir(os.path.join(_p, "games")) and _p not in sys.path: sys.path.append(_p)
from games import fmt as _fmt, pixfont


class Zone:
    def __init__(self, id, label, action, x0, y0, x1, y1): self.id, self.label, self.action, self.x0, self.y0, self.x1, self.y1 = id, label, action, x0, y0, x1, y1
    def __repr__(self): return f"Zone({self.id})"


def _row(y0, y1, items, left=0.04, right=0.96, gap=0.03):
    n = len(items); w = (right - left - gap * (n - 1)) / n
    return [Zone(i, lab, act, round(left + k * (w + gap), 4), y0, round(left + k * (w + gap) + w, 4), y1) for k, (i, lab, act) in enumerate(items)]


# top: the shoulders and HOME; middle: the four face buttons (the XMB's menu is the triangle, back is the circle); bottom: select and start
ZONES = tuple(
    _row(0.06, 0.30, [("l", "L", "key l"), ("home", "HOME", "overlay"), ("r", "R", "key r")]) +
    _row(0.38, 0.62, [("square", "SQUARE", "key square"), ("menu", "MENU", "key triangle"), ("back", "BACK", "key circle"), ("ok", "OK", "key cross")], gap=0.02) +
    _row(0.70, 0.94, [("select", "SELECT", "key select"), ("start", "START", "key start")]))

BG, EDGE, FILL, HOME_FILL, INK = (0x1E, 0x1B, 0x2E), (0x6B, 0x5B, 0xA8), (0x2C, 0x28, 0x45), (0x5B, 0x3F, 0xB5), (0xF5, 0xE2, 0xFF)


def zone_at(fx, fy):
    """The zone under a point given as fractions of the screen, or None (a gap or outside)."""
    for z in ZONES:
        if z.x0 <= fx <= z.x1 and z.y0 <= fy <= z.y1: return z
    return None


def line_for(zone):
    """The control line a tap in the zone sends to the patched PPSSPP."""
    return "overlay toggle" if zone.action == "overlay" else zone.action


def label_layout(w, h):
    """[(zone, (x0, y0, x1, y1), scale, text x, text y)] in pixels: each label centered at the largest scale (up to 6) that fits inside its zone."""
    out = []
    for z in ZONES:
        x0, y0, x1, y1 = int(z.x0 * w), int(z.y0 * h), int(z.x1 * w), int(z.y1 * h)
        s = 6
        while s > 1 and (pixfont.text_width(z.label, s) > (x1 - x0) * 0.88 or 5 * s > (y1 - y0) * 0.6): s -= 1
        out.append((z, (x0, y0, x1, y1), s, x0 + ((x1 - x0) - pixfont.text_width(z.label, s)) // 2, y0 + ((y1 - y0) - 5 * s) // 2))
    return out


def panel_png(w, h):
    buf = bytearray(w * h * 4)
    for i in range(w * h): buf[i * 4:i * 4 + 4] = bytes(BG) + b"\xff"
    for z, (x0, y0, x1, y1), s, tx, ty in label_layout(w, h):
        fill = HOME_FILL if z.action == "overlay" else FILL
        for y in range(y0, y1):
            row = y * w * 4
            edge_y = y - y0 < 2 or y1 - 1 - y < 2
            for x in range(x0, x1): buf[row + x * 4:row + x * 4 + 4] = bytes(EDGE if edge_y or x - x0 < 2 or x1 - 1 - x < 2 else fill) + b"\xff"
        pixfont.draw(buf, w, z.label, tx, ty, s, INK)
    return _fmt.png(w, h, bytes(buf))


def own_region():
    """The region of a touch controller that belongs to the lower screen alone (the RG DS's two controllers)."""
    return {"fx0": 0.0, "fx1": 1.0, "fy0": 0.0, "fy1": 1.0}


def bottom_region(outputs, name=None):
    """sway's active outputs -> the lower screen as fractions of the whole layout, like the classic consoles' panel picks it (the second output by position):
    {name, w, h, fx0, fx1, fy0, fy1}, or None when there is one screen (nothing to put zones on)."""
    outs = [o for o in outputs if o.get("active") and isinstance(o.get("rect"), dict)]
    if len(outs) < 2: return None
    r = lambda o: o["rect"]
    outs.sort(key=lambda o: (r(o).get("x", 0), r(o).get("y", 0)))
    o = next((p for p in outs if name and p.get("name") == name), outs[1])
    tw = max(r(p).get("x", 0) + r(p).get("width", 0) for p in outs); th = max(r(p).get("y", 0) + r(p).get("height", 0) for p in outs)
    if not tw or not th: return None
    rc = r(o)
    return {"name": o.get("name"), "w": rc.get("width", 0), "h": rc.get("height", 0), "fx0": rc.get("x", 0) / tw, "fx1": (rc.get("x", 0) + rc.get("width", 0)) / tw,
            "fy0": rc.get("y", 0) / th, "fy1": (rc.get("y", 0) + rc.get("height", 0)) / th}


def plan(screens, outputs):
    """/etc/eternalos/screens.json + sway's outputs -> what to read: {name, path, region, output, w, h}, or None (one screen, or no touch name known).
    The RG DS has a controller per screen (told apart by I2C path): the lower one covers its screen alone. A device with one controller spans both."""
    s = screens if isinstance(screens, dict) else {}
    t = s.get("touch") if isinstance(s.get("touch"), dict) else {}
    r = bottom_region(outputs or [], (s.get("bottom") or {}).get("output") if isinstance(s.get("bottom"), dict) else None)
    if not r or not t.get("bottom") or not isinstance(t.get("bottom"), str): return None
    path = t.get("bottom_path") if t.get("top_path") and isinstance(t.get("bottom_path"), str) else None
    return {"name": t["bottom"], "path": path, "region": own_region() if path else r, "output": r["name"], "w": r["w"], "h": r["h"]}


# ---- the touch device
EVSIZE = struct.calcsize("llHHi")
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
BTN_TOUCH, ABS_X, ABS_Y, ABS_MT_SLOT, ABS_MT_X, ABS_MT_Y, ABS_MT_ID = 0x14a, 0, 1, 0x2f, 0x35, 0x36, 0x39


def parse_events(data):
    """Whole input_event records of `data` -> [(time, type, code, value)]; a partial tail is dropped."""
    return [(s, t, c, v) for s, _, t, c, v in struct.iter_unpack("llHHi", data[:len(data) // EVSIZE * EVSIZE])]


def find_device(proc_devices, name, path=None):
    """/dev/input/eventN of the device called `name` in /proc/bus/input/devices text, or None. Several devices with one name (the RG DS's two controllers): `path`
    is the udev ID_PATH prefix of the one wanted ("platform-fe5e0000.i2c"), matched against the device's Sysfs line; a path that matches none gives None."""
    if not name: return None
    stem = path.split("-", 1)[1] if path and "-" in path else path
    for block in proc_devices.split("\n\n"):
        if f'Name="{name}"' in block and (not stem or f"/{stem}/" in block):
            for ln in block.splitlines():
                if ln.startswith("H:"):
                    for h in ln.split():
                        if h.startswith("event") and h[5:].isdigit(): return "/dev/input/" + h
    return None


def abs_range(fd, code):
    """(min, max) of an absolute axis (EVIOCGABS), or None."""
    try: v = fcntl.ioctl(fd, 0x80184540 + code, b"\0" * 24)
    except OSError: return None
    _, lo, hi = struct.unpack("iii", v[:12])
    return (lo, hi) if hi > lo else None


class Touch:
    """Device events -> control lines. `xr`, `yr`: the axis ranges of the whole touch layout; `region`: the lower screen's share of it (bottom_region's fractions).
    One line per finger-down in a zone (the first sync of a contact); a finger that slides on does not fire again; only the first slot counts."""
    def __init__(self, xr, yr, region): self.xr, self.yr, self.rg = xr, yr, region; self.x = self.y = None; self.down = self.fired = False; self.slot = 0

    def _zone(self):
        (x0, x1), (y0, y1), g = self.xr, self.yr, self.rg
        if self.x is None or self.y is None or x1 <= x0 or y1 <= y0: return None
        nx, ny = (self.x - x0) / (x1 - x0), (self.y - y0) / (y1 - y0)
        if not (g["fx0"] <= nx <= g["fx1"] and g["fy0"] <= ny <= g["fy1"]): return None
        return zone_at((nx - g["fx0"]) / (g["fx1"] - g["fx0"]), (ny - g["fy0"]) / (g["fy1"] - g["fy0"]))

    def feed(self, typ, code, val):
        if typ == EV_ABS:
            if code == ABS_MT_SLOT: self.slot = val
            elif self.slot != 0: pass
            elif code in (ABS_X, ABS_MT_X): self.x = val
            elif code in (ABS_Y, ABS_MT_Y): self.y = val
            elif code == ABS_MT_ID:
                if val >= 0: self.down = True
                else: self._up()
        elif typ == EV_KEY and code == BTN_TOUCH:
            if val: self.down = True
            else: self._up()
        elif typ == EV_SYN and code == 0 and self.down and not self.fired:
            z = self._zone()
            if self.x is not None and self.y is not None:
                self.fired = True
                if z: return [line_for(z)]
        return []

    def _up(self): self.down = self.fired = False; self.x = self.y = None


class Bottom:
    """Reads the touch device on a thread and hands each zone line to `send` (never raises out: a missing socket drops the tap)."""
    def __init__(self, fd, touch, send): self.fd, self.touch, self.send, self.stopping, self.thread = fd, touch, send, threading.Event(), None

    def start(self): self.thread = threading.Thread(target=self._run, name="psp-bottom", daemon=True); self.thread.start(); return self

    def _run(self):
        while not self.stopping.is_set():
            try:
                if not select.select([self.fd], [], [], 0.2)[0]: continue
                data = os.read(self.fd, EVSIZE * 64)
            except (OSError, ValueError): return
            if not data: return
            for _, t, c, v in parse_events(data):
                for line in self.touch.feed(t, c, v):
                    try: self.send(line)
                    except Exception: pass   # noqa: BLE001 (a tap with nowhere to go is dropped)

    def stop(self):
        self.stopping.set()
        if self.thread: self.thread.join(2)


def open_touch(name, region, path=None, proc="/proc/bus/input/devices"):
    """(fd, Touch) for the touch device called `name` (and ID_PATH prefix `path`), or None when it is absent, unreadable or has no axis range."""
    try:
        with open(proc) as f: dev = find_device(f.read(), name, path)
        if not dev or not region: return None
        fd = os.open(dev, os.O_RDONLY | os.O_NONBLOCK)
    except OSError: return None
    xr, yr = abs_range(fd, ABS_MT_X) or abs_range(fd, ABS_X), abs_range(fd, ABS_MT_Y) or abs_range(fd, ABS_Y)
    if not xr or not yr: os.close(fd); return None
    return fd, Touch(xr, yr, region)
