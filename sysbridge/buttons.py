#!/usr/bin/env python3
"""eternalos system-key daemon. Reads evdev, maps keys to 3DS system actions with a per-device profile (devices/<id>/buttons.toml),
and performs them: HOME and power-long as a key tap on a virtual keyboard (Azahar's own Home=B / Power=V bindings), power-short,
screenshot, overlay and volume through the sysbridge socket. On devices whose profile says grab = true the physical device is
grabbed and everything except the system keys is re-emitted through a uinput clone, so a held system key never reaches the game.
Pure stdlib (no python-evdev). Docs: docs/buttons.md."""
import argparse
import fcntl
import json
import os
import select
import socket
import struct
import sys
import threading
import time
import tomllib

ACTIONS = ("home", "power", "screenshot", "overlay", "volume_up", "volume_down", "mute")
CHORD_ACTIONS = ("home", "power_short", "power_long", "screenshot", "overlay", "volume_up", "volume_down", "mute")
DEFAULT_TIMING = {"power_long_ms": 1000, "chord_ms": 1000, "volume_step": 5}
FALLBACK = "qemu"

CODES = {"KEY_ESC": 1, "KEY_MUTE": 113, "KEY_VOLUMEDOWN": 114, "KEY_VOLUMEUP": 115, "KEY_POWER": 116, "KEY_HOME": 102,
         "KEY_HOMEPAGE": 172, "KEY_SYSRQ": 99, "KEY_MENU": 139, "KEY_BACK": 158, "KEY_CAMERA": 212, "KEY_PROG1": 148,
         "KEY_SCREENLOCK": 152, "KEY_SLEEP": 142, "KEY_PRINT": 210,
         "BTN_SOUTH": 304, "BTN_EAST": 305, "BTN_NORTH": 307, "BTN_WEST": 308, "BTN_TL": 310, "BTN_TR": 311, "BTN_TL2": 312,
         "BTN_TR2": 313, "BTN_SELECT": 314, "BTN_START": 315, "BTN_MODE": 316, "BTN_THUMBL": 317, "BTN_THUMBR": 318,
         "BTN_DPAD_UP": 544, "BTN_DPAD_DOWN": 545, "BTN_DPAD_LEFT": 546, "BTN_DPAD_RIGHT": 547}
for _i in range(1, 11):
    CODES["KEY_F%d" % _i] = 58 + _i
CODES.update({"KEY_F11": 87, "KEY_F12": 88})
for _i in range(1, 17):
    CODES["BTN_TRIGGER_HAPPY%d" % _i] = 703 + _i
KEY_B, KEY_V = 48, 47  # Azahar's default keyboard bindings: Home = B, Power = V


def keycode(k):
    if isinstance(k, int):
        return k
    if k in CODES:
        return CODES[k]
    raise ValueError("unknown key name %r" % k)


# ---- profiles -------------------------------------------------------------------------------------------------------

def parse_profile(doc, pid):
    """Validate a parsed TOML document into {id, name, verified, inputs:[{names, grab}], keys:{code: action}, chords, timing}."""
    p = {"id": pid, "name": doc.get("name", pid), "verified": bool(doc.get("verified", False)),
         "inherit": doc.get("inherit"), "inputs": [], "keys": {}, "chords": [], "timing": dict(DEFAULT_TIMING)}
    p["timing"].update(doc.get("timing", {}))
    for inp in doc.get("input", []):
        p["inputs"].append({"names": [n.lower() for n in inp["names"]], "grab": bool(inp.get("grab", False))})
    for action, keys in doc.get("keys", {}).items():
        if action not in ACTIONS:
            raise ValueError("%s: unknown action %r" % (pid, action))
        for k in ([keys] if isinstance(keys, (str, int)) else keys):
            c = keycode(k)
            if c in p["keys"]:
                raise ValueError("%s: key %r mapped twice" % (pid, k))
            p["keys"][c] = action
    for ch in doc.get("chord", []):
        if ch["action"] not in CHORD_ACTIONS:
            raise ValueError("%s: unknown chord action %r" % (pid, ch["action"]))
        codes = tuple(sorted(keycode(k) for k in ch["keys"]))
        if len(codes) < 2:
            raise ValueError("%s: a chord needs 2+ keys" % pid)
        if any(c in p["keys"] for c in codes):
            raise ValueError("%s: chord key is also a single system key" % pid)
        p["chords"].append({"keys": codes, "action": ch["action"], "hold_ms": int(ch.get("hold_ms", p["timing"]["chord_ms"]))})
    return p


def load_profiles(root):
    """Every <root>/<id>/buttons.toml -> {id: profile}. `inherit = "<id>"` copies inputs/keys/chords/timing the child leaves unset."""
    raw = {}
    for d in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        f = os.path.join(root, d, "buttons.toml")
        if os.path.isfile(f):
            with open(f, "rb") as fh:
                raw[d] = tomllib.load(fh)
    out = {}
    for pid, doc in raw.items():
        base = raw.get(doc.get("inherit")) if doc.get("inherit") else None
        if base:
            doc = {**base, **{k: v for k, v in doc.items() if k != "inherit"}}
        out[pid] = parse_profile(doc, pid)
    return out


def choose(profiles, present, device_id=None, log=print):
    """Pick the profile: an explicit id, else the first whose input names match an evdev device that is present, else the VM
    profile (with a log line). `present` = lowercase evdev device names."""
    if device_id and device_id in profiles:
        return profiles[device_id]
    if device_id:
        log("buttons: no profile %r, trying to match the input devices" % device_id)
    for pid, p in sorted(profiles.items()):
        if pid == FALLBACK or pid == "qemu-arm64":
            continue
        if any(n in name for i in p["inputs"] for n in i["names"] for name in present):
            return p
    q = profiles[FALLBACK]
    if any(n in name for i in q["inputs"] for n in i["names"] for name in present):
        return q
    log("buttons: unknown device (inputs %s): falling back to the %r profile" % (sorted(present), FALLBACK))
    return profiles[FALLBACK]


# ---- mapper (pure: no I/O, time is passed in) -----------------------------------------------------------------------------

class Mapper:
    """feed(code, value, t) -> (actions, forward); tick(t) -> actions. actions are ("action", name) or ("release", code)
    (release = tell the game the key went up: a chord member that was already forwarded). forward=False swallows the event."""

    def __init__(self, profile):
        self.p, self.t = profile, profile["timing"]
        self.down = set()
        self.power_t = None       # time power went down while still undecided
        self.swallow = set()      # codes whose remaining events (until key-up) are swallowed
        self.chord_t = {}         # chord keys tuple -> time it became fully held

    def feed(self, code, value, t):
        acts = []
        if value == 1:
            self.down.add(code)
        elif value == 0:
            self.down.discard(code)
        act = self.p["keys"].get(code)
        if act is None:
            return self._chords(code, value, t)
        if act == "power":
            if value == 1:
                self.power_t = t
            elif value == 0 and self.power_t is not None:
                self.power_t = None
                acts.append(("action", "power_short"))
        elif value == 1 or (value == 2 and act in ("volume_up", "volume_down")):
            acts.append(("action", act))
        return acts, False

    def _chords(self, code, value, t):
        acts = []
        if code in self.swallow:
            if value == 0:
                self.swallow.discard(code)
            return acts, False
        for ch in self.p["chords"]:
            if code in ch["keys"]:
                if all(k in self.down for k in ch["keys"]):
                    self.chord_t.setdefault(ch["keys"], t)
                else:
                    self.chord_t.pop(ch["keys"], None)
        return acts, True

    def deadline(self):
        ds = []
        if self.power_t is not None:
            ds.append(self.power_t + self.t["power_long_ms"] / 1000)
        for ch in self.p["chords"]:
            if ch["keys"] in self.chord_t:
                ds.append(self.chord_t[ch["keys"]] + ch["hold_ms"] / 1000)
        return min(ds) if ds else None

    def tick(self, t):
        acts = []
        if self.power_t is not None and t >= self.power_t + self.t["power_long_ms"] / 1000:
            self.power_t = None
            acts.append(("action", "power_long"))
        for ch in self.p["chords"]:
            t0 = self.chord_t.get(ch["keys"])
            if t0 is not None and t >= t0 + ch["hold_ms"] / 1000:
                del self.chord_t[ch["keys"]]
                for k in ch["keys"]:
                    acts.append(("release", k))
                    self.swallow.add(k)
                acts.append(("action", ch["action"]))
        return acts


# ---- evdev / uinput -------------------------------------------------------------------------------------------------------

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
EVFMT = "llHHi"
EVSZ = struct.calcsize(EVFMT)
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_ABSBIT, UI_DEV_CREATE, UI_DEV_DESTROY = 0x40045564, 0x40045565, 0x40045567, 0x5501, 0x5502
EVIOCGRAB = 0x40044590


def _ioc_r(typ, nr, size):
    return (2 << 30) | (size << 16) | (ord(typ) << 8) | nr


def dev_name(fd):
    return fcntl.ioctl(fd, _ioc_r("E", 0x06, 256), b"\0" * 256).split(b"\0")[0].decode("utf-8", "replace")


def dev_bits(fd, ev, nbytes=96):
    buf = fcntl.ioctl(fd, _ioc_r("E", 0x20 + ev, nbytes), b"\0" * nbytes)
    return [i * 8 + b for i, byte in enumerate(buf) for b in range(8) if byte >> b & 1]


class Uinput:
    def __init__(self, name, keys, absinfo=None, ident=(3, 0x1209, 0xd350, 1)):
        self.fd = os.open("/dev/uinput", os.O_WRONLY)
        fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_KEY)
        for k in keys:
            fcntl.ioctl(self.fd, UI_SET_KEYBIT, k)
        mx, mn, fz, fl = [0] * 64, [0] * 64, [0] * 64, [0] * 64
        if absinfo:
            fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_ABS)
            for a, (_, lo, hi, fuzz, flat, _res) in absinfo.items():
                fcntl.ioctl(self.fd, UI_SET_ABSBIT, a)
                mn[a], mx[a], fz[a], fl[a] = lo, hi, fuzz, flat
        os.write(self.fd, struct.pack("80sHHHHI", name.encode()[:79], *ident, 0) + struct.pack("64i64i64i64i", *mx, *mn, *fz, *fl))
        fcntl.ioctl(self.fd, UI_DEV_CREATE)

    def emit(self, typ, code, value):
        os.write(self.fd, struct.pack(EVFMT, 0, 0, typ, code, value))

    def tap(self, code, hold=0.1):
        self.emit(EV_KEY, code, 1); self.emit(EV_SYN, 0, 0)
        time.sleep(hold)
        self.emit(EV_KEY, code, 0); self.emit(EV_SYN, 0, 0)


def clone_of(fd, name):
    """A uinput device with the same keys and axes as the grabbed device `fd`."""
    keys = dev_bits(fd, EV_KEY)
    absinfo = {}
    for a in dev_bits(fd, EV_ABS):
        absinfo[a] = struct.unpack("6i", fcntl.ioctl(fd, _ioc_r("E", 0x40 + a, 24), b"\0" * 24))
    ident = struct.unpack("4H", fcntl.ioctl(fd, _ioc_r("E", 0x02, 8), b"\0" * 8))
    return Uinput(name, keys, absinfo, ident)


# ---- actions ------------------------------------------------------------------------------------------------------------------

def bridge_call(sock_path, req, timeout=10):
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(timeout)
    try:
        s.connect(sock_path)
        s.sendall((json.dumps(req) + "\n").encode())
        return json.loads(s.makefile().readline())
    finally:
        s.close()


class Actions:
    """Performs mapper actions. `call(req)` talks to sysbridge; `tap(code, hold)` injects a key for Azahar."""

    def __init__(self, call, tap, step=5, log=print):
        self.call, self.tap, self.step, self.log = call, tap, step, log

    def run(self, name):
        self.log("buttons: action %s" % name)
        try:
            if name == "home":
                self.tap(KEY_B, 0.1)
            elif name == "power_long":
                self.tap(KEY_V, 0.3)
            elif name == "power_short":
                self.call({"cmd": "power.sleep"})
            elif name == "screenshot":
                self.call({"cmd": "screenshot.take"})
            elif name == "overlay":
                self.call({"cmd": "overlay.toggle"})
            elif name in ("volume_up", "volume_down"):
                v = self.call({"cmd": "settings.get", "key": "audio.volume"})["result"]["value"]
                v = max(0, min(100, v + (self.step if name == "volume_up" else -self.step)))
                self.call({"cmd": "settings.set", "key": "audio.volume", "value": v})
                if name == "volume_up":
                    self.call({"cmd": "settings.set", "key": "audio.mute", "value": False})
            elif name == "mute":
                m = self.call({"cmd": "settings.get", "key": "audio.mute"})["result"]["value"]
                self.call({"cmd": "settings.set", "key": "audio.mute", "value": not m})
        except Exception as e:  # a failed action must never kill the daemon
            self.log("buttons: action %s failed: %s" % (name, e))


# ---- daemon -----------------------------------------------------------------------------------------------------------------------

def scan_inputs():
    """{path: name} for /dev/input/event*."""
    out = {}
    for f in sorted(os.listdir("/dev/input")) if os.path.isdir("/dev/input") else []:
        if f.startswith("event"):
            p = "/dev/input/" + f
            try:
                fd = os.open(p, os.O_RDONLY)
                try:
                    out[p] = dev_name(fd)
                finally:
                    os.close(fd)
            except OSError:
                pass
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--devices", default="/opt/eternalos/devices", help="dir of <id>/buttons.toml profiles")
    ap.add_argument("--device", help="profile id (default: `buttons` in /etc/eternalos/device.json, else matched by input names)")
    ap.add_argument("--socket", default="/run/sysbridge.sock")
    ap.add_argument("--device-json", default="/etc/eternalos/device.json")
    a = ap.parse_args()
    log = lambda m: print(m, flush=True)
    profiles = load_profiles(a.devices)
    if FALLBACK not in profiles:
        sys.exit("no %r profile in %s" % (FALLBACK, a.devices))
    did = a.device
    if not did:
        try:
            did = json.load(open(a.device_json)).get("buttons")
        except (OSError, ValueError):
            pass
    present = {n.lower() for n in scan_inputs().values()}
    prof = choose(profiles, present, did, log)
    log("buttons: profile %s (%s)%s" % (prof["id"], prof["name"], "" if prof["verified"] else " [unverified]"))
    mapper = Mapper(prof)
    kb = Uinput("eternalos-system", [KEY_B, KEY_V])
    actions = Actions(lambda r: bridge_call(a.socket, r), kb.tap, prof["timing"]["volume_step"], log)
    open_devs = {}  # path -> (fd, clone or None)
    last_scan = 0
    while True:
        now = time.monotonic()
        if now - last_scan > 3:
            last_scan = now
            for path, name in scan_inputs().items():
                if path in open_devs or name == "eternalos-system" or name.startswith("eternalos-clone"):
                    continue
                for inp in prof["inputs"]:
                    if any(n in name.lower() for n in inp["names"]):
                        try:
                            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                            clone = None
                            if inp["grab"]:
                                clone = clone_of(fd, "eternalos-clone " + name)
                                fcntl.ioctl(fd, EVIOCGRAB, 1)
                            open_devs[path] = (fd, clone)
                            log("buttons: reading %s (%s)%s" % (path, name, " grabbed" if clone else ""))
                        except OSError as e:
                            log("buttons: cannot open %s: %s" % (path, e))
                        break
        dl = mapper.deadline()
        timeout = 1.0 if dl is None else max(0.0, min(1.0, dl - time.monotonic()))
        fds = {fd: (p, clone) for p, (fd, clone) in open_devs.items()}
        r = select.select(list(fds), [], [], timeout)[0] if fds else (time.sleep(timeout) or [])
        for fd in r:
            path, clone = fds[fd]
            try:
                data = os.read(fd, EVSZ * 64)
            except BlockingIOError:
                continue
            except OSError:
                log("buttons: lost %s" % path)
                os.close(fd)
                del open_devs[path]
                continue
            for i in range(0, len(data) - EVSZ + 1, EVSZ):
                _s, _u, typ, code, val = struct.unpack(EVFMT, data[i:i + EVSZ])
                fwd = True
                if typ == EV_KEY:
                    acts, fwd = mapper.feed(code, val, time.monotonic())
                    for k, n in acts:
                        if k == "action":
                            threading.Thread(target=actions.run, args=(n,), daemon=True).start()
                if clone and fwd:
                    clone.emit(typ, code, val)
        for k, n in mapper.tick(time.monotonic()):
            if k == "action":
                threading.Thread(target=actions.run, args=(n,), daemon=True).start()
            elif k == "release":
                for _p, (_fd, clone) in open_devs.items():
                    if clone:
                        clone.emit(EV_KEY, n, 0); clone.emit(EV_SYN, 0, 0)


if __name__ == "__main__":
    main()
