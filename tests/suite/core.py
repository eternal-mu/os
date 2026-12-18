"""Core of the DS OS integration suite: the Target interface, the test registry, image helpers, the scoreboard.
One test = one function written against Target; the backend (vm | device | host) decides how things are done."""
import json, os, signal, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
HOOK_PATH = "/run/eternalos/state.json"          # Azahar test hook (not built yet): see docs/integration-suite.md
SCREENS = {"top": (400, 240), "bottom": (320, 240)}   # native 3DS pixels; every coordinate in the suite is native
BUTTONS = ("a", "b", "x", "y", "l", "r", "up", "down", "left", "right", "start", "select", "home", "power")


class NotRun(Exception):
    """The backend cannot run this test at all (no camera scene, no second device...). Reported as `not run: <why>`, never pass."""


class Unsupported(NotRun):
    pass


def expect(cond, msg):
    if not cond:
        raise AssertionError(msg)


# ---- registry ---------------------------------------------------------------------------------------------------
TESTS = []


def test(area, id_, title, needs=(), opt_in=None, timeout=300):
    """needs: capability names the backend must have (else `not run` with the backend's own reason).
    opt_in: flag name (e.g. "soak") that must be passed on the command line; otherwise `not run: opt-in`."""
    def deco(fn):
        TESTS.append(dict(area=area, id=id_, title=title, needs=tuple(needs), opt_in=opt_in, timeout=timeout, fn=fn))
        return fn
    return deco


# ---- images -------------------------------------------------------------------------------------------------------
def load_png(data_or_path):
    from PIL import Image
    import io
    if isinstance(data_or_path, (bytes, bytearray)):
        return Image.open(io.BytesIO(data_or_path)).convert("RGB")
    return Image.open(data_or_path).convert("RGB")


def px(img, screen, x, y):
    """Colour at native (x, y) of a screen image (the image is the whole screen, any scale)."""
    w, h = SCREENS[screen]
    return img.getpixel((min(img.width - 1, int(x * img.width / w)), min(img.height - 1, int(y * img.height / h))))


def hue(rgb):
    r, g, b = rgb
    return "blue" if b > 200 and r < 120 else "orange" if r > 200 and 80 < g < 170 and b < 100 else "other"


def diff_px(a, b, fuzz=8):
    """Number of pixels that differ by more than `fuzz` per channel (images resized to the smaller one)."""
    from PIL import ImageChops
    if a.size != b.size:
        b = b.resize(a.size)
    d = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > fuzz else 0)
    return sum(1 for v in d.getdata() if v)


def blank(img):
    """True when the screen is (almost) one flat colour: a dead panel or a black frame."""
    lo, hi = img.convert("L").getextrema()
    return hi - lo < 12


# ---- Target ---------------------------------------------------------------------------------------------------------
class Target:
    name = "?"
    caps = set()          # capability names this backend has
    why = {}              # capability -> why the backend lacks it (shown in `not run: ...`)
    up = False
    sdmc = "/home/kiosk/.local/share/azahar-emu/sdmc"      # where the 3DS SD data lives on this backend
    leds_root = "/sys/class/leds"
    fps_min = 55          # mean presented FPS the HOME/game must reach on this backend (device: speed is not the goal)
    boot_s = None
    boot_max_s = 30       # cold boot to HOME on both panels, seconds

    def __init__(self):
        self.metrics = {}

    # --- the interface the suite fixes
    def boot(self): raise NotImplementedError
    def shell(self, cmd, timeout=60): raise NotImplementedError          # -> (rc, text)
    def press(self, button, ms=150): raise NotImplementedError
    def tap(self, screen, x, y): raise NotImplementedError               # native pixels of that screen
    def shot(self, screen): raise NotImplementedError                    # -> PIL image cropped to that 3DS screen
    def reboot(self): raise NotImplementedError
    def power_off(self): raise NotImplementedError
    def set_usb_power(self, on): raise Unsupported(self.why.get("usb_power", "no switchable USB power"))
    def suspend_for(self, secs): raise Unsupported("no suspend/resume on this backend")
    def shutdown(self): pass                                             # leave the backend quiet and asleep

    def need(self, cap):
        if cap not in self.caps:
            raise NotRun(self.why.get(cap, "backend lacks %s" % cap))

    def wait_for(self, pred, timeout=30, interval=0.5, what="condition"):
        end = time.time() + timeout; last = None
        while time.time() < end:
            try:
                last = pred()
                if last:
                    return last
            except (OSError, ValueError, KeyError, TypeError, AssertionError):
                pass
            time.sleep(interval)
        raise AssertionError("timed out after %ss waiting for %s" % (timeout, what))

    def outputs(self):
        """Connected display outputs (what the OS drives), e.g. ['DSI-1','DSI-2']."""
        rc, out = self.shell("swaymsg -t get_outputs -r 2>/dev/null | grep -o '\"name\": *\"[^\"]*\"' | cut -d'\"' -f4; "
                             "for f in /sys/class/drm/card*-*/status; do grep -q '^connected' $f && basename $(dirname $f) | sed 's/^card[0-9]*-//'; done", timeout=20)
        return sorted(set(l.strip() for l in out.splitlines() if l.strip() and not l.startswith("{")))

    def metric(self, k, v):
        self.metrics[k] = v

    # --- sysbridge and the Azahar hook
    def bridge(self, cmd, **args):
        """One sysbridge request; returns the whole reply dict ({"ok":..,"result":..} or {"ok":false,"error":..})."""
        req = json.dumps(dict(id=1, cmd=cmd, **args))
        py = ("import socket,sys;s=socket.socket(socket.AF_UNIX);s.settimeout(40);s.connect('/run/sysbridge.sock');"
              "s.send(sys.stdin.read().encode());print(s.makefile().readline().strip())")
        rc, out = self.shell("printf '%%s\\n' '%s' | python3 -c \"%s\"" % (req.replace("'", "'\\''"), py))
        lines = [l for l in out.strip().splitlines() if l.startswith("{")]
        if rc != 0 or not lines:
            raise AssertionError("sysbridge unreachable: %s" % out.strip()[-120:])
        return json.loads(lines[-1])

    def call(self, cmd, **args):
        """Bridge call that must succeed; returns the result dict. A missing command fails the test with the reason."""
        r = self.bridge(cmd, **args)
        expect(r.get("ok"), "sysbridge %s -> error %r (not built yet?)" % (cmd, r.get("error")))
        return r["result"]

    def emu(self):
        """Azahar test-hook state, or None when the hook is not built / not running."""
        rc, out = self.shell("cat %s 2>/dev/null" % HOOK_PATH, timeout=15)
        try:
            d = json.loads(out.strip().splitlines()[-1]) if rc == 0 and out.strip() else None
            return d if isinstance(d, dict) else None
        except ValueError:
            return None

    def state(self):
        """Facts, not pixels: sysbridge (hello, power, wifi, time, settings) plus the Azahar hook (applet/title, frame, fps)."""
        st = {"backend": self.name, "up": self.up, "emu": None, "bridge": None}
        try:
            st["emu"] = self.emu()
        except Exception as e:
            st["emu_error"] = str(e)
        if "sysbridge" in self.caps:
            try:
                st["bridge"] = {"hello": self.call("hello"), "power": self.call("power.status"), "wifi": self.call("wifi.status"),
                                "time": self.call("time.get"), "settings": self.call("settings.all")["values"]}
            except Exception as e:
                st["bridge_error"] = str(e)
        return st

    def hook(self):
        """The hook state, or fail with the one reason that matters."""
        e = self.emu()
        expect(e is not None, "Azahar test hook missing: %s not written (hook not built, see docs/integration-suite.md)" % HOOK_PATH)
        return e

    def at_home(self):
        e = self.emu()
        if e is not None:
            return e.get("applet") == "home"
        return not blank(self.shot("bottom")) and not blank(self.shot("top"))

    def ensure_home(self, timeout=60):
        if not self.at_home():
            self.press("home", 200)
        self.wait_for(self.at_home, timeout, 1, "HOME on both panels")

    def launch_game(self):
        """From HOME: A opens the (pre-selected) test game icon, A confirms 'Start software?'. Waits for the game to run."""
        self.ensure_home()
        self.press("a"); time.sleep(4); self.press("a")
        def running():
            e = self.emu()
            return e["applet"] == "game" if e else None
        if self.emu() is not None:
            self.wait_for(running, 90, 2, "the test game to start (hook applet == game)")
        else:
            time.sleep(25)

    def frames(self):
        """Presented-frame counter: the hook's, else None."""
        e = self.emu()
        return e.get("frame") if e else None


def get_target(name):
    if name == "vm":
        from .vm import VMTarget; return VMTarget()
    if name == "device":
        from .device import DeviceTarget; return DeviceTarget()
    if name == "host":
        from .host import HostTarget; return HostTarget()
    raise SystemExit("unknown backend %r (vm | device | host)" % name)


# ---- scoreboard -----------------------------------------------------------------------------------------------------
def _alarm(*_):
    raise AssertionError("test timed out")


def run_all(t, areas=None, ids=None, flags=(), log=print):
    from . import cases  # noqa: F401  (imports every area, filling TESTS)
    rows = []
    sel = [c for c in TESTS if (not areas or c["area"] in areas) and (not ids or any(c["id"].startswith(i) for i in ids))]
    for c in sel:
        row = dict(id=c["id"], area=c["area"], title=c["title"], status="fail", seconds=0.0, reason="", metrics={})
        t.metrics = {}; t0 = time.time()
        try:
            if c["opt_in"] and c["opt_in"] not in flags:
                raise NotRun("opt-in: pass --%s" % c["opt_in"])
            if not t.up:
                t.boot()                       # first: capabilities such as sysbridge are detected at boot
            for cap in c["needs"]:
                t.need(cap)
            signal.signal(signal.SIGALRM, _alarm); signal.alarm(c["timeout"])
            try:
                c["fn"](t)
            finally:
                signal.alarm(0)
            row["status"] = "pass"
        except NotRun as e:
            row["status"], row["reason"] = "not run", str(e)
        except AssertionError as e:
            row["reason"] = str(e) or "assertion failed"
        except Exception as e:  # a crash in the harness or backend is a failure with its reason, never a skip
            row["reason"] = "error: %s: %s" % (type(e).__name__, str(e)[:300])
        row["seconds"] = round(time.time() - t0, 1); row["metrics"] = dict(t.metrics)
        log("%-9s %-34s %.0fs  %s" % (row["status"].upper(), c["id"], row["seconds"], row["reason"][:110]))
        rows.append(row)
    return rows


def total(rows):
    n = lambda s: sum(1 for r in rows if r["status"] == s)
    return "%d pass, %d fail, %d not run of %d" % (n("pass"), n("fail"), n("not run"), len(rows))


def write_results(backend, rows, wall_s, outdir=None, extra=None):
    outdir = outdir or os.path.join(ROOT, "results"); os.makedirs(outdir, exist_ok=True)
    day = time.strftime("%Y-%m-%d"); base = os.path.join(outdir, "%s-%s" % (backend, day))
    doc = dict(backend=backend, date=day, total=total(rows), wall_seconds=round(wall_s), tests=rows, **(extra or {}))
    with open(base + ".json", "w") as f:
        json.dump(doc, f, indent=1); f.write("\n")
    md = ["# %s %s: %s (%ds)" % (backend, day, total(rows), wall_s), "", "| test | area | result | s | reason |", "|---|---|---|---|---|"]
    for r in rows:
        md.append("| %s | %s | %s | %s | %s |" % (r["id"], r["area"], r["status"], r["seconds"], r["reason"].replace("|", "/").replace("\n", " ")[:160]))
    with open(base + ".md", "w") as f:
        f.write("\n".join(md) + "\n")
    return base


def _unsupported(self, *a, **k):
    raise Unsupported("backend has no such fixture")


Target.wifi_fixture_up = lambda self: self.need("wifi_fixture")
Target.set_battery = lambda self, percent, charging: self.need("fake_battery")
