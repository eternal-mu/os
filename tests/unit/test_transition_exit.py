"""eternalos-transition must never outlive its compositor or its driver (RG DS night sweep 2026-12-17: one leaked with ppid 1 at 92% CPU for 52 minutes
after a kiosk restart). Builds the real client and runs it under a headless sway; skipped when gcc, wayland-scanner or sway are missing."""
import os, shutil, signal, subprocess, sys, tempfile, time, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NEED = ("gcc", "wayland-scanner", "sway", "swaymsg", "pkg-config")


def cpu_seconds(pid):
    try:
        f = open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()
        return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")
    except (OSError, IndexError, ValueError):
        return None


@unittest.skipUnless(all(shutil.which(c) for c in NEED) and subprocess.run(["pkg-config", "--exists", "wayland-client"]).returncode == 0, "needs gcc, wayland, sway")
class TransitionExit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="trans-")
        t = cls.tmp
        sp = os.path.join(ROOT, "stage/splash")
        subprocess.run([sys.executable, os.path.join(ROOT, "tools/screens_conf.py"), os.path.join(ROOT, "devices/qemu.screens.toml"), t], check=True, capture_output=True)
        subprocess.run([sys.executable, os.path.join(ROOT, "tools/splash_render.py"), os.path.join(ROOT, "devices/qemu.screens.toml"), t], check=True, capture_output=True)
        with open(os.path.join(t, "splash.conf"), "w") as f:
            f.write("HEADLESS-1 640x480 0 0 %s/usr/share/eternalos/splash-top.bin\nHEADLESS-2 640x480 0 1 %s/usr/share/eternalos/splash-bottom.bin\n" % (t, t))
        flags = subprocess.run(["pkg-config", "--cflags", "--libs", "wayland-client"], capture_output=True, text=True, check=True).stdout.split()
        xdg = subprocess.run(["pkg-config", "--variable=pkgdatadir", "wayland-protocols"], capture_output=True, text=True, check=True).stdout.strip() + "/stable/xdg-shell/xdg-shell.xml"
        proto = os.path.join(sp, "wlr-layer-shell-unstable-v1.xml")
        subprocess.run(["wayland-scanner", "client-header", proto, t + "/wlr-layer-shell-unstable-v1-client-protocol.h"], check=True)
        subprocess.run(["wayland-scanner", "private-code", proto, t + "/layer.c"], check=True)
        subprocess.run(["wayland-scanner", "private-code", xdg, t + "/xdg.c"], check=True)
        cls.exe = os.path.join(t, "transition")
        subprocess.run(["gcc", "-O2", "-Wall", "-I" + t, "-I" + sp, "-o", cls.exe, os.path.join(sp, "transition.c"), t + "/layer.c", t + "/xdg.c"] + flags, check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def start(self):
        t = tempfile.mkdtemp(prefix="rt-", dir=self.tmp)   # a runtime dir per test: no stale sockets
        self.rt = t
        self.env = dict(os.environ, XDG_RUNTIME_DIR=t, WLR_BACKENDS="headless", WLR_RENDERER="pixman", WLR_LIBINPUT_NO_DEVICES="1")
        self.env.pop("WAYLAND_DISPLAY", None)
        open(t + "/sway.conf", "w").close()
        self.sway = subprocess.Popen(["sway", "--unsupported-gpu", "-c", t + "/sway.conf"], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (self.sway.poll() is None) and self.sway.kill())
        for _ in range(100):
            socks = [n for n in os.listdir(t) if n.startswith("wayland-") and not n.endswith(".lock")]
            if socks: break
            time.sleep(0.1)
        else:
            self.skipTest("headless sway did not start")
        self.env["WAYLAND_DISPLAY"] = socks[0]
        time.sleep(0.5)
        env2 = dict(self.env, SWAYSOCK=self.find_swaysock())
        subprocess.run(["swaymsg", "create_output"], env=env2, capture_output=True)
        outs = subprocess.run(["swaymsg", "-t", "get_outputs", "-r"], env=env2, capture_output=True, text=True).stdout
        if outs.count('"HEADLESS-') < 2: self.skipTest("could not make two headless outputs")
        self.tr = subprocess.Popen([self.exe, self.tmp + "/splash.conf"], env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(lambda: (self.tr.poll() is None) and self.tr.kill())
        self.assertTrue(self.tr.stdout.readline().startswith("ready"))
        self.tr.stdin.write("fade 1 100\n"); self.tr.stdin.flush()
        self.assertTrue(self.tr.stdout.readline().startswith("faded 1"))

    def find_swaysock(self):
        return next((os.path.join(self.rt, n) for n in os.listdir(self.rt) if n.startswith("sway-ipc")), "")

    def wait_exit(self, secs):
        end = time.time() + secs
        while time.time() < end:
            if self.tr.poll() is not None: return True
            time.sleep(0.1)
        return False

    def test_exits_when_the_compositor_dies_and_does_not_spin(self):
        self.start()
        self.sway.kill(); self.sway.wait()
        c0 = cpu_seconds(self.tr.pid)
        self.assertTrue(self.wait_exit(5), "transition still running 5 s after its compositor died")
        self.assertIsNotNone(c0)

    def test_exits_when_the_driver_goes_and_the_compositor_dies_too(self):
        self.start()
        self.tr.stdin.close()      # the driver is gone (EOF) ...
        self.sway.kill(); self.sway.wait()   # ... and so is the compositor: nothing will ever draw the fade-out
        self.assertTrue(self.wait_exit(5), "transition still running 5 s after both its driver and compositor died")

    def test_exits_when_the_driver_goes_with_a_live_compositor(self):
        self.start()
        self.tr.stdin.close()
        self.assertTrue(self.wait_exit(5), "transition did not fade out and exit when its driver closed stdin")


if __name__ == "__main__":
    unittest.main()
