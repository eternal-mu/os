"""USB debugging (adb) for sysbridge: `dev.adb.usb` (default off) adds a FunctionFS adb function to the running composite gadget
and starts eternalos-adb.service (ewdbd, third_party/ewdb), so stock platform-tools `adb` can drive the device.

Why a hot-plug: configfs only changes a gadget's function list while its UDC is unbound, so turning it on or off unbinds, edits,
and rebinds once. NCM (SSH) and the bridge function stay linked; the host sees one re-enumeration, not a different device.
Order on enable: unbind, create + link ffs.adb, mount functionfs "adb", start ewdbd (writes the descriptors), wait for ep1, rebind
(a bind before the descriptors exist fails). On disable: unbind, stop ewdbd, unlink, rmdir, umount, rebind.

Auth: ewdbd does NOT implement the adb AUTH exchange (docs/dev.md): anyone with the cable and the toggle on gets a root shell. So the
toggle is off by default and the page says so. `status()["auth"]` is "none".

Profile (profiles/*.json), all optional: "dev": {"adb": {"dir": "/var/lib/eternalos/adb", "ffs_dir": "/dev/usb-ffs/adb"}}; the gadget to
extend is profile usb_bridge.gadget (name, or adopt). Config for ewdbd is generated into /run/eternalos-adb/ewdbd.conf from the profile
(name/device) and from devices/<id>/buttons.toml when it exists (`[keys]`)."""
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from usbbridge import gadget as G  # noqa: E402

AUTH_NOTE = "none: anyone with the cable gets a root shell"
EWDBD = "/usr/local/bin/ewdbd"


def conf_text(profile, state_dir, serial_file, buttons=None):
    """ewdbd.conf: product name eternalos, model and device id from the device profile, commands mapped to EternalOS's own."""
    model = str(profile.get("name") or "EternalOS")
    dev = str(profile.get("device") or profile.get("id") or profile.get("name") or "eternalos").lower().replace(" ", "-")
    lines = ["[device]", "name = eternalos", "model = %s" % model, "device = %s" % dev, "state = %s" % state_dir,
             "serial_file = %s" % serial_file, "shell = /bin/sh", "usb = ffs:/dev/usb-ffs/adb", "",
             "[props]", "ro.product.manufacturer = EternalOS", "ro.build.version.release = 1.0", "ro.build.version.sdk = 0", "",
             "[commands]"]
    lines += ["%s = ewdbd %s" % (t, t) for t in ("getprop", "logcat", "input", "screencap", "bugreportz")]
    lines += ["reboot = systemctl reboot", "reboot.bootloader = systemctl reboot", "reboot.recovery = systemctl reboot",
              "root = echo adbd is already running as root"]
    keys = key_lines(buttons)
    if keys:
        lines += ["", "[keys]"] + keys
    return "\n".join(lines) + "\n"


KEYNAMES = {"home": "HOME", "power": "POWER", "volume_up": "VOLUME_UP", "volume_down": "VOLUME_DOWN"}


def key_lines(buttons):
    """`input keyevent` targets from a devices/<id>/buttons.toml dict ([[input]] names + [keys] name = "EVENT_CODE"): BTN_* codes go to
    the first input group (the pad), KEY_* to the first group that is not grabbed (side keys), else the first group."""
    if not buttons:
        return []
    groups = [g for g in buttons.get("input") or [] if g.get("names")]
    if not groups:
        return []
    pad = groups[0]["names"][0]
    side = next((g["names"][0] for g in groups if not g.get("grab")), pad)
    out = []
    for k, code in (buttons.get("keys") or {}).items():
        name = KEYNAMES.get(k)
        if name and isinstance(code, str) and code.isidentifier():
            out.append("%s = %s %s" % (name, pad if code.startswith("BTN_") else side, code))
    return out


def load_buttons(path):
    try:
        import tomllib
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, ImportError, ValueError):
        return None


class Adb:
    """`state_dir=None` is the in-memory mode (unit tests, hosts without the gadget): nothing touches the disk, configfs or systemd."""

    def __init__(self, store, profile=None, state_dir=None, run_dir="/run/eternalos-adb", cfs=None, runner=None, devices_dir=None,
                 mount=None, sleep=time.sleep, ready_timeout=10.0):
        self.store, self.profile = store, profile or {}
        p = (self.profile.get("dev") or {}).get("adb") or {}
        self.dir = state_dir if state_dir is not None else p.get("dir")
        self.run_dir, self.ffs_dir = run_dir, p.get("ffs_dir", "/dev/usb-ffs/adb")
        gcfg = (self.profile.get("usb_bridge") or {}).get("gadget") or {}
        self.gadget = gcfg.get("adopt") or gcfg.get("name", "eternalos")
        self.cfs = cfs or (G.Configfs() if self.dir else None)
        self.run = runner or self._run
        self.mount, self.sleep, self.ready_timeout = mount or self._mount, sleep, ready_timeout
        self.devices_dir = devices_dir
        self.lock = threading.RLock()
        self.on, self.ok, self.note = False, False, "off"

    @staticmethod
    def _run(argv):
        return subprocess.run(argv, capture_output=True, text=True, timeout=30).returncode

    def _mount(self, up):
        if up:
            os.makedirs(self.ffs_dir, exist_ok=True)
            return self.run(["mount", "-t", "functionfs", "adb", self.ffs_dir]) == 0
        return self.run(["umount", self.ffs_dir]) == 0

    def _real(self):
        return bool(self.dir)

    def wanted(self):
        return bool(self.store.get("dev.adb.usb"))

    def _gadget_up(self):
        return os.path.isdir(self.cfs.p(self.gadget))

    def _write_config(self):
        os.makedirs(self.run_dir, mode=0o755, exist_ok=True)
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        serial = os.path.join(self.dir, "serial")
        if not os.path.exists(serial):
            with open(serial, "w") as f:
                f.write(((self.profile.get("usb_bridge") or {}).get("gadget") or {}).get("serial", "eternalos") + "\n")
        buttons = None
        if self.devices_dir and self.profile.get("device"):
            buttons = load_buttons(os.path.join(self.devices_dir, str(self.profile["device"]), "buttons.toml"))
        with open(os.path.join(self.run_dir, "ewdbd.conf"), "w") as f:
            f.write(conf_text(self.profile, self.dir, serial, buttons))

    def _wait_ep(self):
        end = time.monotonic() + self.ready_timeout
        while time.monotonic() < end:
            if os.path.exists(os.path.join(self.ffs_dir, "ep1")):
                return True
            self.sleep(0.1)
        return False

    def _enable(self):
        self._write_config()

        def change():
            G.add_function(self.cfs, self.gadget)
            if not self.mount(True):
                raise RuntimeError("mount functionfs")
            if self.run(["systemctl", "start", "eternalos-adb.service"]) != 0 or not self._wait_ep():
                raise RuntimeError("ewdbd did not come up")
        try:
            G.rebound(self.cfs, self.gadget, change)
        except (RuntimeError, OSError) as e:
            self._disable()
            self.note = "failed: %s" % e
            return False
        return True

    def _disable(self):
        def change():
            self.run(["systemctl", "stop", "eternalos-adb.service"])
            G.remove_function(self.cfs, self.gadget)
            self.mount(False)
        try:
            G.rebound(self.cfs, self.gadget, change)
        except OSError:
            pass

    def reconcile(self):
        """Make the gadget match `dev.adb.usb`. True when something changed."""
        with self.lock:
            want = self.wanted()
            if not self._real():
                changed = want != self.on
                self.on = self.ok = want
                self.note = "on, no sign-in" if want else "off"
                return changed
            linked = self._gadget_up() and G.function_linked(self.cfs, self.gadget)
            if want and not self._gadget_up():
                self.on, self.ok, self.note = True, False, "waiting for the USB gadget"
                return False
            if want and not linked:
                self.on = True
                self.ok = self._enable()
                if self.ok:
                    self.note = "on, no sign-in"
                return True
            if want:
                self.on = True
                if self.run(["systemctl", "is-active", "--quiet", "eternalos-adb.service"]) != 0:
                    self.run(["systemctl", "restart", "eternalos-adb.service"])  # keep ewdbd alive across crashes
                self.ok, self.note = True, "on, no sign-in"
                return False
            if linked or self.on:
                if self._gadget_up():
                    self._disable()
                else:
                    self.run(["systemctl", "stop", "eternalos-adb.service"])
                self.on = self.ok = False
                self.note = "off"
                return True
            self.on = self.ok = False
            self.note = "off"
            return False

    def loop(self, every=5):
        """Follows usbd restarts (a rebuilt gadget has no adb function) and a crashed ewdbd."""
        while True:
            try:
                self.reconcile()
            except Exception:
                pass
            time.sleep(every)

    def status(self):
        with self.lock:
            return {"enabled": self.wanted(), "running": self.ok, "state": self.note, "auth": AUTH_NOTE, "gadget": self.gadget,
                    "warning": "No sign-in: anyone with the cable gets root"}
