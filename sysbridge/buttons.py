#!/usr/bin/env python3
"""eternalos system-key daemon. Reads evdev, maps keys to 3DS system actions with a per-device profile (devices/<id>/buttons.toml),
and performs them: HOME and power-long as a key tap on a virtual keyboard (Azahar's own Home=B / Power=V bindings), power-short,
screenshot, overlay and volume through the sysbridge socket. On devices whose profile says grab = true the physical device is
grabbed and everything except HOME and the keys that go with it is re-emitted through a uinput clone, so a held system key never reaches the game.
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

from schema import VOLUME_STEP

ACTIONS = ("home", "power", "screenshot", "overlay", "volume_up", "volume_down", "mute", "swap_screens")
HOME_ACTIONS = ("screenshot", "overlay", "swap_screens")  # what a held HOME, or HOME + a key, may trigger
DEFAULT_TIMING = {"power_long_ms": 1000, "home_hold_ms": 1000}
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
KEY_N = 49  # swap_screens: melonDS HK_SwapScreens is bound to N on a one-screen device (modes/common/swapview.py)
KEY_B, KEY_V = 48, 47  # Azahar's default keyboard bindings: Home = B, Power = V


def physical_input(path, sysroot="/sys"):
    """True when evdev node `path` is a real input device. A uinput device sits under /sys/devices/virtual: group `input` (kiosk is in it)
    can make one, so its keys must never count as a person at the device (SR-06). An unknown node is not physical."""
    try:
        real = os.path.realpath(os.path.join(sysroot, "class", "input", os.path.basename(path)))
    except OSError:
        return False
    if not os.path.exists(real):
        return False
    return not (real + "/").startswith(os.path.realpath(os.path.join(sysroot, "devices", "virtual")) + "/")


class ConfirmFeed:
    """Key presses and releases of the physical inputs to sysbridge's root-only input socket (confirm.py: the chord that confirms a
    dangerous setting). Best effort: with no listener the events are dropped, and it tries again every second."""

    def __init__(self, path="/run/sysbridge-input.sock"):
        self.path, self.s, self.retry_at = path, None, 0

    def send(self, code, value):
        if value not in (0, 1):
            return
        if self.s is None:
            if time.monotonic() < self.retry_at:
                return
            self.retry_at = time.monotonic() + 1
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.settimeout(0.2)
                s.connect(self.path)
                self.s = s
            except OSError:
                return
        try:
            self.s.sendall(b"%d %d\n" % (code, value))
        except OSError:
            self.s.close()
            self.s = None


def keycode(k):
    if isinstance(k, int):
        return k
    if k in CODES:
        return CODES[k]
    raise ValueError("unknown key name %r" % k)


# ---- profiles -------------------------------------------------------------------------------------------------------

def parse_profile(doc, pid):
    """Validate a parsed TOML document into {id, name, verified, inputs:[{names, grab}], keys:{code: action}, home:{hold, hold_ms, with:{code: action}}|None, timing}."""
    p = {"id": pid, "name": doc.get("name", pid), "verified": doc.get("verified", False),
         "inherit": doc.get("inherit"), "inputs": [], "keys": {}, "home": None, "timing": dict(DEFAULT_TIMING)}
    p["timing"].update(doc.get("timing", {}))
    for inp in doc.get("input", []):
        p["inputs"].append({"names": [n.lower() for n in inp["names"]], "grab": bool(inp.get("grab", False)),
                            "exclude": [n.lower() for n in inp.get("exclude", [])]})
    for action, keys in doc.get("keys", {}).items():
        if action not in ACTIONS:
            raise ValueError("%s: unknown action %r" % (pid, action))
        for k in ([keys] if isinstance(keys, (str, int)) else keys):
            c = keycode(k)
            if c in p["keys"]:
                raise ValueError("%s: key %r mapped twice" % (pid, k))
            p["keys"][c] = action
    if "chord" in doc:
        raise ValueError("%s: [[chord]] is gone: system actions hang off HOME ([home], see docs/buttons.md)" % pid)
    h = doc.get("home")
    if h is not None:
        if "home" not in p["keys"].values():
            raise ValueError("%s: [home] needs a home key" % pid)
        hold = h.get("hold")
        if hold is not None and hold not in HOME_ACTIONS:
            raise ValueError("%s: unknown home hold action %r" % (pid, hold))
        p["home"] = {"hold": hold, "hold_ms": int(h.get("hold_ms", p["timing"]["home_hold_ms"])), "with": {}}
        for k, act in h.get("with", {}).items():
            if act not in HOME_ACTIONS:
                raise ValueError("%s: unknown home chord action %r" % (pid, act))
            c = keycode(k)
            if c in p["keys"]:
                raise ValueError("%s: HOME + %s: that key is already a system key" % (pid, k))
            p["home"]["with"][c] = act
    return p


def load_profiles(root):
    """Every <root>/<id>/buttons.toml -> {id: profile}. `inherit = "<id>"` copies inputs/keys/home/timing the child leaves unset."""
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


def input_matches(inp, name):
    """Does evdev device `name` belong to profile input `inp` (a name substring, unless it is in `exclude`)?"""
    name = name.lower()
    return any(n in name for n in inp["names"]) and not any(x in name for x in inp["exclude"])


def match_score(profile, present):
    """How specifically the profile's input names fit the present devices: for every present device, the length of the longest
    profile name inside it (so "gpio-keys-control" beats the generic "gpio-keys" of the Android handhelds' profiles)."""
    sc = 0
    for name in present:
        n = name.lower()
        hits = [len(w) for i in profile["inputs"] for w in i["names"] if input_matches(i, n) and w in n]
        sc += max(hits, default=0)
    return sc


def choose(profiles, present, device_id=None, log=print):
    """Pick the profile: an explicit id, else the one whose input names fit the present evdev devices best, else the VM
    profile (with a log line). `present` = lowercase evdev device names."""
    if device_id and device_id in profiles:
        return profiles[device_id]
    if device_id:
        log("buttons: no profile %r, trying to match the input devices" % device_id)
    best, best_score = None, 0
    for pid, p in sorted(profiles.items()):
        if pid == FALLBACK or pid == "qemu-arm64":
            continue
        sc = match_score(p, present)
        if sc > best_score:
            best, best_score = p, sc
    if best:
        return best
    q = profiles[FALLBACK]
    if any(input_matches(i, name) for i in q["inputs"] for name in present):
        return q
    log("buttons: unknown device (inputs %s): falling back to the %r profile" % (sorted(present), FALLBACK))
    return profiles[FALLBACK]


# ---- mapper (pure: no I/O, time is passed in) -----------------------------------------------------------------------------

class Mapper:
    """feed(code, value, t) -> (actions, forward); tick(t) -> actions. actions are ("action", name). forward=False swallows the event.
    With a [home] table HOME fires on release (a tap) so a hold or HOME+key can claim it first; the key that goes with HOME is
    swallowed from its press to its release, so the game never sees it. Without [home] HOME fires on press."""

    def __init__(self, profile):
        self.p, self.t, self.h = profile, profile["timing"], profile["home"]
        self.power_t = None       # time power went down while still undecided
        self.home_t = None        # time HOME went down while still undecided (tap vs hold vs chord)
        self.home_used = False    # HOME did something else (hold fired, or a HOME+key): no tap on release
        self.swallow = set()      # HOME-chord keys swallowed until their key-up

    def feed(self, code, value, t):
        act = self.p["keys"].get(code)
        if act is None:
            return self._other(code, value, t)
        if act == "power":
            if value == 1:
                self.power_t = t
            elif value == 0 and self.power_t is not None:
                # a daemon that was not scheduled for a while sees the release before the deadline tick: held past the limit is long
                held_long = t >= self.power_t + self.t["power_long_ms"] / 1000
                self.power_t = None
                return [("action", "power_long" if held_long else "power_short")], False
        elif act == "home" and self.h:
            if value == 1:
                self.home_t, self.home_used = t, False
            elif value == 0 and self.home_t is not None:
                used, since, self.home_t = self.home_used, self.home_t, None
                if not used and self.h["hold"] and t >= since + self.h["hold_ms"] / 1000:  # release seen before the hold's tick: it was a hold
                    return [("action", self.h["hold"])], False
                if not used:
                    return [("action", "home")], False
        elif value == 1 or (value == 2 and act in ("volume_up", "volume_down")):
            return [("action", act)], False
        return [], False

    def _other(self, code, value, t):
        if code in self.swallow:
            if value == 0:
                self.swallow.discard(code)
            return [], False
        act = self.h["with"].get(code) if self.h else None
        if act and value == 1 and self.home_t is not None:
            self.home_used = True
            self.swallow.add(code)
            return [("action", act)], False
        return [], True

    def deadline(self):
        ds = []
        if self.power_t is not None:
            ds.append(self.power_t + self.t["power_long_ms"] / 1000)
        if self.home_t is not None and not self.home_used and self.h["hold"]:
            ds.append(self.home_t + self.h["hold_ms"] / 1000)
        return min(ds) if ds else None

    def tick(self, t):
        acts = []
        if self.power_t is not None and t >= self.power_t + self.t["power_long_ms"] / 1000:
            self.power_t = None
            acts.append(("action", "power_long"))
        if self.home_t is not None and not self.home_used and self.h["hold"] and t >= self.home_t + self.h["hold_ms"] / 1000:
            self.home_used = True
            acts.append(("action", self.h["hold"]))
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
        try:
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
        except OSError:
            os.close(self.fd)
            raise

    def close(self):
        try:
            fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        except OSError:
            pass  # closing the descriptor also removes the device
        finally:
            os.close(self.fd)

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

    def __init__(self, call, tap, log=print):
        self.call, self.tap, self.log = call, tap, log
        self.volume_lock = threading.Lock()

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
            elif name == "swap_screens":   # one-screen device: flip which DS screen is shown. screen.swap drives Azahar (its poll); melonDS flips on the key tap
                v = self.call({"cmd": "settings.get", "key": "screen.swap"})["result"]["value"]
                self.call({"cmd": "settings.set", "key": "screen.swap", "value": v is not True})
                self.tap(KEY_N, 0.1)
            elif name == "overlay":
                self.call({"cmd": "overlay.toggle"})
            elif name in ("volume_up", "volume_down"):
                with self.volume_lock:
                    v = self.call({"cmd": "settings.get", "key": "audio.volume"})["result"]["value"]
                    v = max(0, min(100, v + (VOLUME_STEP if name == "volume_up" else -VOLUME_STEP)))
                    self.call({"cmd": "settings.set", "key": "audio.volume", "value": v})
                    if name == "volume_up":
                        self.call({"cmd": "settings.set", "key": "audio.mute", "value": False})
            elif name == "mute":
                with self.volume_lock:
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
    log("buttons: profile %s (%s)%s" % (prof["id"], prof["name"], "" if prof["verified"] is True else " [%s]" % (prof["verified"] or "unverified")))
    mapper = Mapper(prof)
    kb = Uinput("eternalos-system", [KEY_B, KEY_V, KEY_N])
    actions = Actions(lambda r: bridge_call(a.socket, r), kb.tap, log)
    open_devs = {}  # path -> (fd, clone or None)
    feed = ConfirmFeed()
    phys = {}       # path -> real device (not uinput): only those feed the confirmation chord
    last_scan = 0
    while True:
        now = time.monotonic()
        if now - last_scan > 3:
            last_scan = now
            for path, name in scan_inputs().items():
                if path in open_devs or name == "eternalos-system" or name.startswith("eternalos-clone"):
                    continue
                for inp in prof["inputs"]:
                    if input_matches(inp, name):
                        fd, clone = None, None
                        try:
                            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                            if inp["grab"]:
                                clone = clone_of(fd, "eternalos-clone " + name)
                                fcntl.ioctl(fd, EVIOCGRAB, 1)
                            open_devs[path] = (fd, clone)
                            phys[path] = physical_input(path)
                            log("buttons: reading %s (%s)%s" % (path, name, " grabbed" if clone else ""))
                        except OSError as e:
                            log("buttons: cannot open %s: %s" % (path, e))
                            if fd is not None:
                                os.close(fd)
                            if clone is not None:
                                clone.close()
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
                data = b""
            if not data:
                log("buttons: lost %s" % path)
                del open_devs[path]
                phys.pop(path, None)
                os.close(fd)
                if clone is not None:
                    clone.close()
                continue
            for i in range(0, len(data) - EVSZ + 1, EVSZ):
                _s, _u, typ, code, val = struct.unpack(EVFMT, data[i:i + EVSZ])
                fwd = True
                if typ == EV_KEY:
                    if phys.get(path):
                        feed.send(code, val)
                    acts, fwd = mapper.feed(code, val, time.monotonic())
                    for k, n in acts:
                        if k == "action":
                            threading.Thread(target=actions.run, args=(n,), daemon=True).start()
                if clone and fwd:
                    clone.emit(typ, code, val)
        for k, n in mapper.tick(time.monotonic()):
            if k == "action":
                threading.Thread(target=actions.run, args=(n,), daemon=True).start()


if __name__ == "__main__":
    main()
