"""Hardware backends driven by the device profile (profiles/*.json). Real* touch the system, Fake* are for tests/host."""
import os
import re
import struct
import subprocess
import time

PROFILE_PATHS = ("/etc/eternalos/device.json",)

# Host-changing commands (time, zone, NTP, power, mixer, radios, services) run only on an EternalOS image, which ships this marker. On a dev machine, in CI or in
# a test that forgot its fake they are refused and never executed (a test once set the Linux workstation's zone for real, 2026-12-16).
RELEASE_MARKER = "/etc/eternalos-release"
_READ_ONLY = {"timedatectl": {"show", "status", "list-timezones"}, "systemctl": {"is-active", "is-enabled", "is-failed", "status", "show", "cat", "list-units"},
              "wpctl": {"get-volume", "status", "inspect"}, "amixer": {"sget", "get", "scontrols", "info"}, "rfkill": {"list"}}
_ALWAYS_CHANGES = {"reboot", "poweroff", "halt", "shutdown", "kexec"}


def on_image(marker=None):
    return os.path.exists(marker or RELEASE_MARKER)


def changes_host(cmd):
    """True for a command that changes the machine it runs on. Unknown tools are not judged (the guard covers the commands hw.py issues)."""
    name = os.path.basename(str(cmd[0])) if cmd else ""
    if name in _ALWAYS_CHANGES:
        return True
    if name not in _READ_ONLY:
        return False
    verbs = [a for a in cmd[1:] if not str(a).startswith("-")]
    return not verbs or verbs[0] not in _READ_ONLY[name]


def host_run(cmd, marker=None, runner=None, **kw):
    """subprocess.run that refuses host-changing commands off an EternalOS image (returncode 126, nothing executed)."""
    if changes_host(cmd) and not on_image(marker):
        return subprocess.CompletedProcess(cmd, 126, "" if kw.get("text") else b"", "refused: not an EternalOS image" if kw.get("text") else b"refused: not an EternalOS image")
    return (runner or subprocess.run)(cmd, **kw)


def load_profile(path=None):
    import json
    for p in ([path] if path else []) + list(PROFILE_PATHS):
        if p and os.path.exists(p):
            return json.load(open(p))
    return {"profile": 1, "name": "none"}


def battery_level(percent):
    """3DS battery_level for the shared page / status bar: 0..5."""
    return 0 if percent <= 0 else 1 if percent <= 5 else 2 if percent <= 10 else 3 if percent <= 30 else 4 if percent <= 60 else 5


class SysfsBattery:
    def __init__(self, path):
        self.path = path

    def _r(self, name, default=None):
        try:
            return open(os.path.join(self.path, name)).read().strip()
        except OSError:
            return default

    def status(self):
        if not self.path or self._r("capacity") is None:
            return {"present": False, "percent": 100, "charging": False, "level": 5}
        pct = max(0, min(100, int(self._r("capacity"))))
        st = (self._r("status", "") or "").lower()
        return {"present": True, "percent": pct, "charging": st in ("charging", "full"), "level": battery_level(pct)}


class FakeBattery:
    def __init__(self, percent=100, charging=False):
        self.percent, self.charging = percent, charging

    def status(self):
        return {"present": True, "percent": self.percent, "charging": self.charging, "level": battery_level(self.percent)}


class SysfsBacklight:
    """percent <-> raw brightness of /sys/class/backlight/<x>. path None (or an empty list): remember only. A list of paths drives several panels
    (the RG DS has one backlight per screen): set and panel power go to every one, get reads the first."""

    def __init__(self, path):
        self.paths = [p for p in ([path] if isinstance(path, str) else (path or [])) if p]
        self.path, self.mem = (self.paths[0] if self.paths else None), 100

    def get(self):
        if not self.path:
            return self.mem
        try:
            mx = int(open(os.path.join(self.path, "max_brightness")).read())
            return round(100 * int(open(os.path.join(self.path, "brightness")).read()) / mx)
        except (OSError, ValueError, ZeroDivisionError):
            return self.mem  # node missing or not probed yet: the remembered level, never a crash

    def set(self, percent):
        percent = max(1, min(100, int(percent)))  # never fully dark: the screen would look dead
        self.mem = percent
        for p in self.paths:
            try:
                mx = int(open(os.path.join(p, "max_brightness")).read())
                open(os.path.join(p, "brightness"), "w").write(str(max(1, round(mx * percent / 100))))
            except (OSError, ValueError):
                pass  # a panel whose node is missing or not probed yet must not take sysbridge down (preflight R1/R2 crash loop)

    def panel(self, on):
        """Panel power through bl_power (FB_BLANK: 0 on, 4 off) so a quiet wake keeps the screen dark. No-op without the file."""
        self.panel_on = bool(on)
        for p in self.paths:
            if os.path.exists(os.path.join(p, "bl_power")):
                try:
                    open(os.path.join(p, "bl_power"), "w").write("0" if on else "4")
                except OSError:
                    pass


class Mixer:
    """Volume 0..100. Backends: 'wpctl' (PipeWire default sink), 'alsa' (amixer: card + control from the profile), 'none' (remember only).
    A missing tool or a failing command never raises: the level is remembered and sysbridge keeps running."""

    def __init__(self, backend="none", runner=None, card="0", control="Master"):
        self.backend, self.run, self.mem, self.card, self.control = backend, runner or host_run, 50, str(card), control

    def get(self):
        try:
            if self.backend == "wpctl":
                out = self.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], capture_output=True, text=True).stdout
                return round(float(out.split()[1]) * 100)
            if self.backend == "alsa":
                out = self.run(["amixer", "-c", self.card, "sget", self.control], capture_output=True, text=True).stdout
                import re
                m = re.search(r"\[(\d+)%\]", out)
                return int(m.group(1)) if m else self.mem
        except (OSError, ValueError, IndexError):
            pass
        return self.mem

    def set(self, percent):
        self.mem = max(0, min(100, int(percent)))
        try:
            if self.backend == "wpctl":
                self.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "%d%%" % self.mem])
            elif self.backend == "alsa":
                self.run(["amixer", "-q", "-c", self.card, "sset", self.control, "%d%%" % self.mem])
        except OSError:
            pass


class Clock:
    """Wall clock and time zone. runner is injectable; set() needs root (sysbridge runs as root in the image)."""

    def __init__(self, runner=None, now=None, reset_tz=None):
        import time
        self.run, self.now = runner or host_run, now or time.time
        self.reset_tz = reset_tz or self._reset_kernel_tz

    @staticmethod
    def _reset_kernel_tz():
        """The kernel warps the wall clock by tz_minuteswest on the first settimeofday(NULL, tz) after boot, which is what
        systemd-timedated issues on the first zone change (the clock jumped by the zone offset). Consume that one-shot
        with a zero offset, which warps by nothing. Harmless if init already did it."""
        if not on_image():
            return False  # settimeofday changes the host's clock: image only
        import ctypes
        class TZ(ctypes.Structure):
            _fields_ = [("tz_minuteswest", ctypes.c_int), ("tz_dsttime", ctypes.c_int)]
        try:
            ctypes.CDLL(None, use_errno=True).settimeofday(None, ctypes.byref(TZ(0, 0)))
        except OSError:
            pass
        return True

    def get(self):
        return int(self.now())

    def set(self, epoch):
        self.run(["timedatectl", "set-ntp", "false"], capture_output=True)
        self.run(["timedatectl", "set-time", "@%d" % int(epoch)], capture_output=True)

    def ntp_on(self):
        """Is automatic network time on? (`time.set` turns it off; a home that sets the clock reports that.)"""
        try:
            r = self.run(["timedatectl", "show", "-p", "NTP", "--value"], capture_output=True, text=True)
            return "yes" in (r.stdout or "")
        except (OSError, AttributeError, TypeError):
            return False

    def set_zone(self, zone):
        self.reset_tz()
        self.run(["timedatectl", "set-timezone", zone], capture_output=True)


class PowerCtl:
    """System power actions through logind (systemctl). The runner is injectable so tests never power anything off."""

    def __init__(self, runner=None):
        self.run = runner or host_run

    def act(self, what):
        if what not in ("poweroff", "reboot", "suspend"):
            raise ValueError("bad_value")
        self.run(["systemctl", what, "--no-block"], capture_output=True)


def shutter_wav(rate=22050):
    """Our own camera-shutter cue (two short filtered noise clicks, 30 ms and 90 ms long): a mono 16-bit WAV as bytes."""
    import io, random, struct, wave
    rnd, pcm = random.Random(7), []
    for gap, n, amp in ((0, 0.030, 0.8), (0.040, 0.090, 0.55)):
        pcm += [0] * int(rate * gap)
        lp = 0.0
        for i in range(int(rate * n)):
            lp += (rnd.uniform(-1, 1) - lp) * (0.55 if amp > 0.6 else 0.25)  # second click is duller
            pcm.append(int(32767 * amp * lp * (1 - i / (rate * n)) ** 2))
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(struct.pack("<%dh" % len(pcm), *pcm))
    return b.getvalue()


SCREENSHOT_DIR = "/storage/eternalos/screenshots"  # the user-visible exFAT games volume, so a PC reader can copy them off


def wayland_display(uid, runtime_base="/run/user/"):
    """The user's compositor socket: the first wayland-N under its runtime dir (the RG DS kiosk's sway is wayland-1, the VM's wayland-0)."""
    try:
        names = sorted(n for n in os.listdir(os.path.join(runtime_base, uid)) if re.fullmatch(r"wayland-\d+", n))
    except OSError:
        names = []
    return names[0] if names else "wayland-0"


def as_kiosk(argv, run=subprocess.run, user="kiosk", runtime_base="/run/user/"):
    """`argv` run as the kiosk user inside its Wayland session (grim talks to sway's socket, which root has no environment for)."""
    uid = run(["id", "-u", user], capture_output=True, text=True).stdout.strip() or "1000"
    return ["runuser", "-u", user, "--", "env", "XDG_RUNTIME_DIR=/run/user/" + uid, "WAYLAND_DISPLAY=" + wayland_display(uid, runtime_base)] + list(argv)


class Screenshot:
    """Both 3DS screens (the whole compositor layout: one window in the VM, two outputs on a dual-screen device) as a PNG in
    `dir` through grim, run as the kiosk user against its Wayland session, plus a shutter cue through the first player found."""

    def __init__(self, dir=SCREENSHOT_DIR, runner=None, user="kiosk", player=None, now=None, cue_path="/run/eternalos/shutter.wav", runtime_base="/run/user/"):
        self.dir, self.run, self.user, self.runtime_base = dir, runner or subprocess.run, user, runtime_base
        self.now, self.cue_path, self.player = now or time.time, cue_path, player

    def _png_size(self, path):
        with open(path, "rb") as f:
            h = f.read(24)
        return struct.unpack(">II", h[16:24]) if h[:8] == b"\x89PNG\r\n\x1a\n" else (0, 0)

    def cue(self):
        import shutil
        try:
            os.makedirs(os.path.dirname(self.cue_path), exist_ok=True)
            if not os.path.exists(self.cue_path):
                with open(self.cue_path, "wb") as f:
                    f.write(shutter_wav())
            for p in ([self.player] if self.player else [["pw-play"], ["paplay"], ["aplay", "-q"]]):
                if shutil.which(p[0]):
                    subprocess.Popen(p + [self.cue_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
        except OSError:
            pass
        return False

    def wayland_display(self, uid): return wayland_display(uid, self.runtime_base)

    def take(self):
        os.makedirs(self.dir, exist_ok=True)
        self.run(["chown", self.user, self.dir], capture_output=True, text=True)  # grim runs as `user`, the dir was made by root
        t = time.localtime(self.now())
        path = os.path.join(self.dir, time.strftime("HNI_%Y%m%d_%H%M%S", t) + ".png")
        n = 1
        while os.path.exists(path):  # two shots in one second
            path = os.path.join(self.dir, time.strftime("HNI_%Y%m%d_%H%M%S", t) + "_%d.png" % n)
            n += 1
        r = self.run(as_kiosk(["grim", "-t", "png", path], self.run, self.user, self.runtime_base), capture_output=True, text=True, timeout=30)
        if r.returncode != 0 or not os.path.exists(path):
            raise RuntimeError("screenshot_failed")
        w, h = self._png_size(path)
        return {"path": path, "width": w, "height": h, "cue": self.cue()}
