"""Headless run of the patched Other for tests: an Xvfb display, Other started as the Other home starts it (otherhome.argv and write_settings, the user's own
firmware in STORE), the control line (otherhome.ctl) and screenshots. Used by tests/other/headless_launch_proof.py; nothing here prints or keeps the firmware.
  OTHER_BIN=<patched Other> STORE=<dir whose eternalos/system/other/mlc01 is the user's firmware>
Vulkan: the host's own driver; VK_ICD_FILENAMES (set it to the lavapipe ICD) when the display cannot present it."""
import os, shutil, signal, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "modes", "common"))
import otherhome, homes  # noqa: E402


def two_windows(cfg):
    """settings callback: the TV (1280x720) and the GamePad (854x480) as two windows side by side on a 2200x800 display, not fullscreen, so each can be captured."""
    import xml.etree.ElementTree as ET
    t = ET.parse(cfg); root = t.getroot()
    def put(tag, text):
        e = root.find(tag)
        if e is None: e = ET.SubElement(root, tag)
        e.text = text
    def xy(tag, x, y):
        e = root.find(tag)
        if e is None: e = ET.SubElement(root, tag)
        for k, v in (("x", x), ("y", y)):
            c = e.find(k)
            if c is None: c = ET.SubElement(e, k)
            c.text = str(v)
    put("fullscreen", "false"); put("open_pad", "true"); put("window_maximized", "false")
    xy("window_position", 0, 0); xy("window_size", 1280, 720); xy("pad_position", 1290, 0); xy("pad_size", 854, 480)
    ET.indent(root); t.write(cfg, encoding="UTF-8", xml_declaration=True)


class Home:
    """One Other run on its own Xvfb display. `state` keeps Other's config and data between runs (a menu restart, a new run); `run` is the control dir."""
    def __init__(self, binary, store, work, display=None, size="2200x800x24", extra_env=None, settings=None, region="US"):
        self.bin, self.store, self.work, self.size = binary, store, work, size
        display = display or ":%d" % (100 + os.getpid() % 100)
        self.display = display
        self.run = os.path.join(work, "run"); os.makedirs(self.run, exist_ok=True)
        self.sock = os.path.join(self.run, "other.sock")
        self.env = dict(os.environ, DISPLAY=display, **otherhome.env(store, self.run), **(extra_env or {}))
        self.settings = settings; self.region = region
        self.xvfb = self.other = self.log = None

    def start_display(self):
        if os.environ.get("OTHER_EXISTING_DISPLAY"):           # a machine with a running X display (the Deck's Xwayland) and no Xvfb: use it as it is
            self.display = self.env["DISPLAY"] = os.environ["OTHER_EXISTING_DISPLAY"]; return
        if self.xvfb and self.xvfb.poll() is None: return
        self.xvfb = subprocess.Popen(["Xvfb", self.display, "-screen", "0", self.size, "-nolisten", "tcp"], stderr=subprocess.DEVNULL)
        end = time.time() + 15
        while time.time() < end:
            if subprocess.run(["xdpyinfo", "-display", self.display], capture_output=True).returncode == 0: return
            time.sleep(0.2)
        raise RuntimeError("Xvfb did not start")

    def start(self, wait_status=90):
        """Start Other on the menu of the region; returns once the control line answers."""
        self.start_display()
        mlc = otherhome.mlc_path(self.store, {"mlc": "other/mlc01"})
        cfg = otherhome.write_settings(self.env["XDG_CONFIG_HOME"], mlc)
        if self.settings: self.settings(cfg)
        found = homes.other_menu(mlc, self.region)[0]
        if not found: raise RuntimeError("no Other Menu in the store")
        argv = otherhome.argv({"other": {"binary": self.bin}}, mlc, found)
        self.log = open(os.path.join(self.work, "other.log"), "ab")
        self.other = subprocess.Popen(argv, env=self.env, stdout=self.log, stderr=self.log, start_new_session=True)
        end = time.time() + wait_status
        while time.time() < end:
            if self.other.poll() is not None: raise RuntimeError("Other exited %s" % self.other.returncode)
            if self.ctl("ping"): return
            time.sleep(0.5)
        raise RuntimeError("no control line")

    def ctl(self, line): return otherhome.ctl(self.sock, line)
    def status(self): return self.ctl("status")

    def wait_for(self, f, t=90, step=0.5):
        end = time.time() + t
        while time.time() < end:
            v = f()
            if v: return v
            time.sleep(step)
        return None

    def shot(self, path, window=None):
        """Screenshot the root window, or the window with that xdotool name search, to path."""
        env = dict(self.env)
        wid = "root"
        try:
            if window:
                r = subprocess.run(["xdotool", "search", "--name", window], env=env, capture_output=True, text=True)
                ids = r.stdout.split()
                if not ids: return False
                wid = ids[-1]
            return subprocess.run(["import", "-window", wid, path], env=env, capture_output=True).returncode == 0
        except OSError:
            return False                                       # no xdotool or ImageMagick here: a missing screenshot never fails a proof

    def stop(self, quit_first=True):
        if self.other and self.other.poll() is None:
            if quit_first: self.ctl("quit")
            try: self.other.wait(15)
            except subprocess.TimeoutExpired:
                os.killpg(self.other.pid, signal.SIGKILL); self.other.wait()
        if self.log: self.log.close(); self.log = None

    def close(self):
        self.stop()
        if self.xvfb and self.xvfb.poll() is None: self.xvfb.terminate(); self.xvfb.wait()
