"""VM backend: QEMU/KVM image from run.sh, input over QMP, guest shell over the serial socket (tools/gx.py), shots via grim."""
import os, subprocess, sys, tempfile, time
from .core import Target, Unsupported, NotRun, ROOT, load_png, expect

sys.path.insert(0, os.path.join(ROOT, "tools"))
KEYS = dict(a="a", b="s", x="z", y="x", l="q", r="w", start="m", select="n", up="t", left="f", down="g", right="h",
            home="home")   # Azahar's default keyboard profile (NOTES.md); the HOME key binding is an assumption until bound
# where the two 3DS screens sit in the 1280x800 window (derived from tests/lib.sh taps: bottom screen below y=400, equal height)
RECT = {"top": (307, 0, 973, 400), "bottom": (373, 400, 907, 800)}
WIN = (1280, 800)


class VMTarget(Target):
    name = "vm"
    caps = {"sysbridge", "display", "input", "our_image", "wifi_fixture", "fake_battery", "suspend", "safe_fill"}
    why = {"real_hw": "the VM has no real hardware (sensors, LEDs, panels, touch controllers)", "usb_power": "the VM has no USB hub to switch", "mixer": "the VM has no sound device",
           "backlight": "the VM has no backlight", "real_sd": "the VM has no SD card (sdmc is a directory on the disk image)",
           "second_device": "needs a second device (one VM only)", "camera_scene": "the VM has no camera",
           "button_pusher": "needs the physical button pusher", "bench_ap": "n/a (VM uses mac80211_hwsim)"}
    fps_min = 55

    def __init__(self):
        super().__init__()
        self.R = os.environ.get("R", "/mnt/build/eternalos")
        self._q = None

    # --- plumbing
    def q(self):
        if self._q is None:
            from qmp import Q
            self._q = Q(self.R + "/qmp.sock")
        return self._q

    def pid(self):
        try:
            return int(open(self.R + "/qemu.pid").read())
        except (OSError, ValueError):
            return None

    def alive(self):
        p = self.pid()
        try:
            return bool(p) and os.kill(p, 0) is None
        except OSError:
            return False

    def boot(self):
        if self.alive():
            self.shutdown()
        t0 = time.time()
        r = subprocess.run([os.path.join(ROOT, "run.sh"), "--headless", "--keep"], capture_output=True, text=True, timeout=240)
        expect(r.returncode == 0, "run.sh failed: %s" % (r.stdout + r.stderr).strip()[-200:])
        self._q = None; self.up = True; self.boot_s = round(time.time() - t0, 1)
        self.metric("boot_s", self.boot_s)
        time.sleep(4)

    def shutdown(self):
        p = self.pid()
        if p and self.alive():
            os.kill(p, 15)                       # recorded pid only
            self.wait_for(lambda: not self.alive(), 20, 0.5, "qemu to exit")
        self.up = False; self._q = None

    def shell(self, cmd, timeout=60):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "gx.py"), "-t", str(timeout), cmd], capture_output=True,
                           text=True, env=dict(os.environ, R=self.R), timeout=timeout + 30)
        return r.returncode, r.stdout

    # --- input / output
    def press(self, button, ms=150):
        if button == "power":                                  # KEY_POWER on the virtio keyboard, held for `ms` (the image must not let logind act on it)
            self.q().key(["power"], ms); return
        self.q().key([KEYS[button]], ms)

    def tap(self, screen, x, y):
        if screen == "top":
            raise Unsupported("the top screen has no touch")
        x0, y0, x1, y1 = RECT["bottom"]
        self.q().tap(x0 + x * (x1 - x0) / 320, y0 + y * (y1 - y0) / 240, *WIN)

    def shot(self, screen):
        from PIL import Image
        for _ in range(3):
            f = tempfile.mktemp(suffix=".png")
            r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "guestshot.py"), self.R + "/ser.sock", f], capture_output=True)
            if r.returncode == 0:
                img = load_png(f); os.unlink(f)
                return img.crop(RECT[screen])
            time.sleep(3)
        raise AssertionError("screenshot over serial failed")

    # --- power
    def _boot_id(self):
        rc, out = self.shell("cat /proc/sys/kernel/random/boot_id", timeout=8)
        return out.strip().splitlines()[-1] if rc == 0 and out.strip() else None

    def reboot(self):
        b0 = self._boot_id()
        self.call("power.reboot")
        self.wait_for(lambda: self._boot_id() not in (None, b0), 150, 3, "a new boot id after power.reboot")
        self._q = None
        self.wait_for(self.at_home, 120, 2, "HOME after reboot")

    def power_off(self):
        self.call("power.off")
        self.wait_for(lambda: not self.alive(), 60, 2, "QEMU to exit after power.off")
        self.up = False

    def suspend_for(self, secs):
        self.call("power.sleep"); time.sleep(4)
        st = self.q().cmd("query-status").get("return", {}).get("status")
        expect(st == "suspended", "guest did not enter S3 (QEMU status %r; run.sh needs -global ICH9-LPC.disable_s3=0 and a suspend-capable guest)" % st)
        time.sleep(secs); self.q().cmd("system_wakeup")
        self.wait_for(lambda: self._boot_id(), 60, 2, "the guest to answer after wake")

    # --- fixtures
    def wifi_fixture_up(self):
        rc, out = self.shell("/opt/eternalos/tests/wifi-fixture.sh up && sleep 8 && echo ready", timeout=90)
        expect(rc == 0 and "ready" in out, "wifi fixture failed: %s" % out.strip()[-150:])
        time.sleep(15)

    def set_battery(self, percent, charging):
        """Fake power_supply directory the profile points at (the guest kernel has no test_power)."""
        self.shell("mkdir -p /run/fakebat; echo %d > /run/fakebat/capacity; echo %s > /run/fakebat/status; "
                   "grep -q fakebat /etc/eternalos/device.json || { sed -i 's#/sys/class/power_supply/test_battery#/run/fakebat#' /etc/eternalos/device.json; "
                   "systemctl restart sysbridge; sleep 2; }" % (percent, "Charging" if charging else "Discharging"))
        time.sleep(6)
