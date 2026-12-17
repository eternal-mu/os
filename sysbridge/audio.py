"""Audio routing and microphone for sysbridge: headphone jack state, per-output volume, mic source, events.

The jack is an input-subsystem switch (SW_HEADPHONE_INSERT) as ALSA jack-detect and ROCKNIX expose it. Routing runs the
profile's mixer commands for the active output ("speaker" / "headphones"). `audio.volume` in the store is always the volume
of the ACTIVE output; each output's own level is kept in audio.volume.<output> and swapped in on a route change.
Profile (profiles/*.json), all optional:
  "audio": {"backend": "wpctl|none",
            "jack":  {"name": "<substring of the input device name>"} | {"path": "/dev/input/eventN"},
            "route": {"speaker": [[argv...], ...], "headphones": [[argv...], ...]},   # mixer commands per output
            "mic":   {"source": "<cubeb/pulse source name>" | "" (default source) | null (device has no mic)}}"""
import fcntl
import glob
import os
import select
import struct
import subprocess
import threading
import time
from hw import host_run  # noqa: E402  (refuses host-changing commands off an EternalOS image)

OUTPUTS = ("speaker", "headphones")
VOLUME_KEYS = {output: "audio.volume." + output for output in OUTPUTS}
AUDIO_SETTINGS = {"audio.volume", "audio.mute", "audio.mic", "audio.mic.input", *VOLUME_KEYS.values()}
SW_HEADPHONE_INSERT = 2
EV_SW = 5
_EV = struct.Struct("llHHi")   # struct input_event on 64-bit Linux: timeval, type, code, value


def _eviocgsw(n):  # _IOR('E', 0x1b, n bytes)
    return (2 << 30) | (n << 16) | (ord("E") << 8) | 0x1B


class FakeJack:
    def __init__(self, plugged=False):
        self.plugged = plugged

    def read(self):
        return self.plugged


class EvdevJack:
    """Reads SW_HEADPHONE_INSERT of an input device (EVIOCGSW). Finds the device by name each poll until it exists."""

    RESCAN_S = 5.0   # a node that is not there yet is looked for this often, not at every poll

    def __init__(self, name=None, path=None, sysfs="/sys/class/input", dev="/dev/input", now=time.monotonic, sleep=time.sleep):
        self.name, self.path, self.sysfs, self.dev, self.now, self.sleep = name, path, sysfs, dev, now, sleep
        self._fd = None   # kept open between polls: opening an evdev node cost ~6 ms of CPU a poll on the RG DS
        self._path, self._miss_at = None, None   # the node found by name (kept: a scan reads every input node's name file), and when a scan last found nothing

    def _find(self):
        if self.path:
            return self.path
        if self._path:
            return self._path
        if self._miss_at is not None and self.now() - self._miss_at < self.RESCAN_S:
            return None
        for n in sorted(glob.glob(os.path.join(self.sysfs, "input*", "name"))):
            try:
                if self.name and self.name in open(n).read():
                    ev = glob.glob(os.path.join(os.path.dirname(n), "event*"))
                    if ev:
                        self._path, self._miss_at = os.path.join(self.dev, os.path.basename(ev[0])), None
                        return self._path
            except OSError:
                pass
        self._miss_at = self.now()
        return None

    def _close(self):
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None

    def read(self):
        if self._fd is None:
            p = self._find()
            if not p:
                return None
            try:
                self._fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                self._path = None   # the node went away (or the number changed): look it up again
                return None
        try:
            buf = bytearray(8)
            fcntl.ioctl(self._fd, _eviocgsw(len(buf)), buf)
            return bool(buf[SW_HEADPHONE_INSERT // 8] >> (SW_HEADPHONE_INSERT % 8) & 1)
        except OSError:
            self._close()   # a dead descriptor (the node was unplugged) is reopened by the next poll
            return None


    def wait(self, poll_s, event_s):
        """Block until the switch reports a change (an EV_SW event on the open node) or `event_s` passes; True on a switch event. With no node open
        (missing, or just died) it sleeps `poll_s` instead, so the caller keeps polling until the node is there (docs/performance.md 5.5)."""
        if self._fd is None:
            self.sleep(poll_s)
            return False
        end = self.now() + event_s
        while True:
            left = end - self.now()
            if left <= 0:
                return False
            try:
                if not select.select([self._fd], [], [], left)[0]:
                    return False
                data = os.read(self._fd, _EV.size * 32)
            except BlockingIOError:
                continue
            except (OSError, ValueError):
                self._close()
                return False
            if not data:                      # EOF: the node went away
                self._close()
                return False
            if any(_EV.unpack_from(data, o)[2] == EV_SW for o in range(0, len(data) - _EV.size + 1, _EV.size)):
                return True


class Audio:
    def __init__(self, store, mixer, profile=None, jack=None, runner=None, now=None):
        self.store, self.mixer = store, mixer
        a = (profile or {}).get("audio") or {}
        self.route_cmds = a.get("route") or {}
        self.run = runner or host_run
        mic = a.get("mic")
        self.mic_present = isinstance(mic, dict) and mic.get("source") is not None
        self.mic_source = (mic or {}).get("source") or ""
        j = a.get("jack") or {}
        self.jack = jack or (EvdevJack(j.get("name"), j.get("path")) if j else FakeJack())
        self.lock = threading.Lock()
        self.plugged, self.output = False, "speaker"
        self.events, self.seq = [], 0
        self.apply_route(bool(self.jack.read()), first=True)

    # --- state ---
    def status(self):
        with self.lock:
            return {"jack": self.plugged, "output": self.output,
                    "volume": {o: self.store.get(key) for o, key in VOLUME_KEYS.items()},
                    "mic": {"present": self.mic_present, "enabled": bool(self.store.get("audio.mic")),
                            "active": self.mic_mode() == "device", "source": self.mic_source,
                            "input": self.store.get("audio.mic.input"), "mode": self.mic_mode()},
                    "seq": self.seq}

    def events_since(self, since=0):
        with self.lock:
            return {"seq": self.seq, "events": [e for e in self.events if e["seq"] > since]}

    def _emit(self, typ, value):
        self.seq += 1
        self.events = (self.events + [{"seq": self.seq, "type": typ, "value": value}])[-64:]

    # --- routing ---
    def poll(self):
        """Read the jack; on a change flip the route. Called by the poll thread (and directly by tests)."""
        st = self.jack.read()
        return False if st is None else self.apply_route(st)

    def apply_route(self, plugged, first=False):
        new = "headphones" if plugged else "speaker"
        with self.lock:
            if not first and new == self.output:
                return False
            self.plugged, self.output = plugged, new
            if first:  # start-up: the stored audio.volume is the user's level; adopt it for this output
                self.store.set(VOLUME_KEYS[new], self.store.get("audio.volume"))
            else:
                self.store.set("audio.volume", self.store.get(VOLUME_KEYS[new]))
            self._emit("jack", self.plugged)
            self._emit("output", new)
            for argv in self.route_cmds.get(new) or []:
                try:  # a missing mixer tool never takes sysbridge down
                    self.run(list(argv), capture_output=True)
                except OSError:
                    pass
            self._apply_volume()
            return True

    def _apply_volume(self):
        self.mixer.set(0 if self.store.get("audio.mute") else self.store.get("audio.volume"))

    def set_setting(self, key, value):
        """Keep the active level, its per-output setting, and the mixer in sync across jack changes."""
        with self.lock:
            active = VOLUME_KEYS[self.output]
            changes = {key: value}
            if key == "audio.volume":
                changes[active] = value
            elif key == active:
                changes["audio.volume"] = value
            self.store.set_many(changes)
            if key in ("audio.volume", active, "audio.mute"):
                self._apply_volume()
            elif key in ("audio.mic", "audio.mic.input"):
                self._emit("mic", self.mic_mode())

    def mic_mode(self):
        """What a game hears: "device" (the capture source), "blow" (steady noise; needs no mic) or "off" (silence). The master switch wins,
        and a device with no mic cannot give "device"."""
        if not self.store.get("audio.mic"):
            return "off"
        inp = self.store.get("audio.mic.input")
        if inp == "blow":
            return "blow"
        return "device" if inp != "off" and self.mic_present else "off"

    def wait_change(self, every, safety):
        """Between polls: block on the jack's own switch events when it has any (re-read at least every `safety` s), else sleep `every`."""
        w = getattr(self.jack, "wait", None)
        if w:
            w(every, safety)
        else:
            time.sleep(every)

    def loop(self, every=0.3, safety=30.0):
        while True:
            try:
                self.poll()
            except Exception:
                pass
            self.wait_change(every, safety)
