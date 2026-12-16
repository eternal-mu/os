"""Device backend: the RG DS on ROCKNIX from microSD over the USB link. Env:
  ETERNALOS_DEVICE_CMD   ssh prefix, default `ssh rgds-rocknix`; from another host:
                    `remote ssh rgds-rocknix -- ssh -F "$BENCH_SSH_CONFIG" rgds-rocknix` (the lock /tmp/device.lock is taken by remote ssh)
  ETERNALOS_UHUBCTL      uhubctl selector for the device's USB port, e.g. `uhubctl -l 1-1 -p 2` (enables set_usb_power; battery charge on/off)
  ETERNALOS_BUTTON_PUSHER, ETERNALOS_SECOND_DEVICE, ETERNALOS_CAMERA_SCENE, ETERNALOS_BENCH_AP   set to 1 when that fixture exists (unset = not run)
Never fastboot, never writes to a block device, never plays audio (Master is set to 0 first)."""
import os, shlex, subprocess, time
from .core import Target, Unsupported, NotRun, HERE, load_png, expect

SWAY = ("export XDG_RUNTIME_DIR=/var/run/0-runtime-dir WAYLAND_DISPLAY=wayland-1 "
        "SWAYSOCK=/var/run/0-runtime-dir/sway-ipc.0.sock; ")
OUT = {"top": "DSI-2", "bottom": "DSI-1"}                       # devices/rgds.md "Screens and touch (on hardware)"
CROP = {"top": (0, 48, 640, 432), "bottom": (0, 0, 640, 480)}    # 400x240 letterboxed on 640x480; 320x240 fills it (assumed, confirm on first run)
DEV = os.path.join(HERE, "dev")


class DeviceTarget(Target):
    name = "device"
    sdmc = "/storage/roms/3ds/azahar/sdmc"
    boot_max_s = 45
    fps_min = 30          # speed is not the goal on the RG DS (Kyle 12-15): slow renderers are fine, so the bar is "playable"

    def __init__(self):
        super().__init__()
        self.prefix = shlex.split(os.path.expandvars(os.environ.get("ETERNALOS_DEVICE_CMD", "ssh rgds-rocknix")))
        env = lambda k: os.environ.get(k) == "1"
        self.caps = {"display", "input", "mixer", "backlight", "real_sd", "real_hw", "suspend"}
        if os.environ.get("ETERNALOS_UHUBCTL"): self.caps.add("usb_power")
        for cap, k in (("button_pusher", "ETERNALOS_BUTTON_PUSHER"), ("second_device", "ETERNALOS_SECOND_DEVICE"),
                       ("camera_scene", "ETERNALOS_CAMERA_SCENE"), ("wifi_fixture", "ETERNALOS_BENCH_AP")):
            if env(k): self.caps.add(cap)
        self.why = {"usb_power": "set ETERNALOS_UHUBCTL (uhubctl port of the device) to switch USB power",
                    "button_pusher": "needs the physical button pusher (power/long-hold buttons cannot be injected safely)",
                    "second_device": "needs a second device", "camera_scene": "needs a camera scene (a printed target in front of the lens)",
                    "wifi_fixture": "no bench access point exists yet (set ETERNALOS_BENCH_AP=1 once one does)",
                    "fake_battery": "a real battery cannot be faked: the test uses the real one and uhubctl",
                    "sysbridge": "the device runs ROCKNIX's Azahar, not our image: no sysbridge on it yet",
                    "our_image": "the device runs ROCKNIX's Azahar, not our image yet",
                    "safe_fill": "refuses to fill a real card"}
        self.azpid = None

    def ssh(self, cmd, timeout=60, stdin=None, binary=False):
        r = subprocess.run(self.prefix + [SWAY + cmd], capture_output=True, input=stdin, timeout=timeout)
        return r.returncode, (r.stdout if binary else r.stdout.decode(errors="replace") + r.stderr.decode(errors="replace"))

    shell = lambda self, cmd, timeout=60: self.ssh(cmd, timeout)

    def _py(self, script, args, timeout=40):
        return self.ssh("python3 - %s" % args, timeout, stdin=open(os.path.join(DEV, script), "rb").read())

    def boot(self):
        t0 = time.time()
        self.wait_for(lambda: self.ssh("true", 15)[0] == 0, 180, 5, "ssh to the device")
        self.ssh("amixer sset Master 0 >/dev/null 2>&1; true")                      # silent, always
        if "sysbridge" not in self.caps and self.ssh("test -S /run/sysbridge.sock")[0] == 0:
            self.caps |= {"sysbridge", "our_image"}
        if self.ssh("pidof azahar")[0] != 0:
            self.ssh("setsid nohup sh /storage/azahar-home.sh 7200 >/tmp/eternalos-azahar.log 2>&1 </dev/null &", 20)
        self.wait_for(lambda: self.at_home(), 150, 3, "HOME on both panels (RG DS: Azahar via /storage/azahar-home.sh)")
        self.azpid = self.ssh("pidof azahar")[1].split()[0] if self.ssh("pidof azahar")[0] == 0 else None
        self.up = True; self.boot_s = round(time.time() - t0, 1); self.metric("boot_s", self.boot_s)

    def shutdown(self):
        if self.azpid:
            self.ssh("kill %s 2>/dev/null; true" % self.azpid)           # recorded pid only
        self.ssh("amixer sset Master 0 >/dev/null 2>&1; swaymsg 'output DSI-1 power off' >/dev/null 2>&1; swaymsg 'output DSI-2 power off' >/dev/null 2>&1; true")
        self.up = False

    def press(self, button, ms=150):
        if button == "power":
            raise NotRun(self.why["button_pusher"])
        rc, out = self._py("padtap.py", "1.5 %s:%s" % (button, ms / 1000))
        expect(rc == 0, "virtual pad failed: %s" % out.strip()[-120:])

    def tap(self, screen, x, y):
        if screen == "top":
            raise Unsupported("the top screen has no touch")
        rc, out = self._py("touchtap.py", "1.5 %d %d" % (640 + x * 2, y * 2))      # bottom panel = right half of the 1280x480 layout
        expect(rc == 0, "virtual touch failed: %s" % out.strip()[-120:])

    def shot(self, screen):
        rc, data = self.ssh("grim -o %s -t png -" % OUT[screen], 60, binary=True)
        expect(rc == 0 and data[:4] == b"\x89PNG", "grim capture of %s failed (is Azahar up on both panels?)" % OUT[screen])
        return load_png(data).crop(CROP[screen])

    def reboot(self):
        self.ssh("reboot", 20)
        time.sleep(20)
        self.up = False
        self.boot()

    def power_off(self):
        self.need("button_pusher")      # powering off needs something to press the power button again afterwards
        self.ssh("poweroff", 20); self.up = False

    def set_usb_power(self, on):
        self.need("usb_power")
        r = subprocess.run(shlex.split(os.environ["ETERNALOS_UHUBCTL"]) + ["-a", "on" if on else "off"], capture_output=True, text=True, timeout=30)
        expect(r.returncode == 0, "uhubctl failed: %s" % r.stderr.strip()[-120:])
        if not on:
            self.up = False      # the USB link (ssh) goes with the power; the caller reconnects after switching back on

    def suspend_for(self, secs):
        rc, out = self.ssh("rtcwake -m mem -s %d" % secs, secs + 90)
        expect(rc == 0, "rtcwake -m mem failed (rc %d): %s" % (rc, out.strip()[-150:]))
        self.wait_for(lambda: self.ssh("true", 15)[0] == 0, 90, 3, "ssh after resume")
