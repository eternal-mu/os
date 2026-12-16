"""Host backend: the real sysbridge in-process on fakes, local shell, no emulator and no display. A dev loop for the suite itself
and for sysbridge-level checks (what a backend with no QEMU or device can still say). Display/input tests report not run."""
import json, os, socket, subprocess, sys, tempfile, threading, time
from .core import Target, NotRun, ROOT

sys.path.insert(0, os.path.join(ROOT, "sysbridge"))


class HostTarget(Target):
    name = "host"
    caps = {"sysbridge", "fake_battery", "wifi_fixture"}
    why = {"real_hw": "no real hardware", "safe_fill": "no card to fill", "display": "the host backend has no display", "input": "the host backend has no emulator to press buttons on",
           "our_image": "the host backend is not an image", "mixer": "no sound device", "backlight": "no backlight",
           "usb_power": "no USB hub", "real_sd": "no SD card", "second_device": "needs a second device", "camera_scene": "no camera",
           "button_pusher": "needs the button pusher", "suspend": "never suspends the dev machine"}

    NETS = {"DUO-HOME": {"security": "wpa2", "signal": 80, "psk": "eternalos-home-pw"}, "DUO-CAFE": {"security": "open", "signal": 55},
            "DUO-LOCKED": {"security": "wpa2", "signal": 60, "psk": "locked-network-1"}, "DUO-SAE": {"security": "wpa3", "signal": 70, "psk": "sae-only-pw-1"}}

    def boot(self):
        from backends import FakeWifi
        from sysbridge import Bridge, make_server
        from hw import FakeBattery, Mixer, SysfsBacklight, Clock, PowerCtl
        from store import Store
        self.d = tempfile.mkdtemp(); self.path = os.path.join(self.d, "s.sock")
        self.bat = FakeBattery(100, False)
        self.log = []
        self.clock_epoch = [int(time.time())]
        class C(Clock):
            def get(s): return self.clock_epoch[0]
            def set(s, e): self.clock_epoch[0] = int(e)
            def set_zone(s, z): self.zone = z
        self.zone = "UTC"
        pw = PowerCtl(runner=lambda cmd, **k: self.log.append(cmd))
        self.srv = make_server(self.path, Bridge(FakeWifi(json.loads(json.dumps(self.NETS))), battery=self.bat, clock=C(),
                                                 store=Store(os.path.join(self.d, "settings.json")), power=pw))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.up = True; self.boot_s = 0

    def shutdown(self):
        if self.up:
            self.srv.shutdown(); self.srv.server_close()
        self.up = False

    def shell(self, cmd, timeout=60):
        r = subprocess.run(["sh", "-c", cmd], capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout + r.stderr

    def bridge(self, cmd, **args):
        s = socket.socket(socket.AF_UNIX); s.settimeout(30); s.connect(self.path)
        s.sendall((json.dumps(dict(id=1, cmd=cmd, **args)) + "\n").encode())
        out = json.loads(s.makefile().readline()); s.close()
        return out

    def emu(self):
        return None

    def press(self, button, ms=150): raise NotRun(self.why["input"])
    tap = lambda self, screen, x, y: (_ for _ in ()).throw(NotRun(Target.why.get("input") or self.why["input"]))
    shot = lambda self, screen: (_ for _ in ()).throw(NotRun(self.why["display"]))
    def reboot(self): raise NotRun("host backend cannot reboot")
    def power_off(self): raise NotRun("host backend cannot power off")

    def wifi_fixture_up(self): pass

    def set_battery(self, percent, charging):
        self.bat.percent, self.bat.charging = percent, charging
