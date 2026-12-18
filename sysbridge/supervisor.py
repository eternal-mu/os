"""Hang watchdog for the frontend (the emulator). The frontend sends `app.beat` regularly from its main loop; when the beats
stop for `timeout` seconds after the first one, the supervisor restarts the frontend service (systemd then brings HOME back).
A crash needs no help from here: systemd's Restart=always handles it. Why not sd_notify: the emulator lives in the login
session scope, outside the service cgroup, so systemd drops its notifications."""
import subprocess
import threading
import time
from hw import host_run  # noqa: E402  (refuses host-changing commands off an EternalOS image)


class Supervisor:
    def __init__(self, unit="kiosk.service", timeout=30, runner=None, clock=None):
        self.unit, self.timeout = unit, timeout
        self.run, self.now = runner or host_run, clock or time.monotonic
        self.last = None
        self.restarts = 0
        self.on_restart = None  # callable(): a hang was found and the frontend restarted (crash reports)
        self.lock = threading.Lock()

    def beat(self):
        with self.lock:
            self.last = self.now()

    def disarm(self):
        """A mode switch stopped the emulator: the next one is unwatched until its own first beat (Azahar beats only once HOME runs)."""
        with self.lock:
            self.last = None

    def check(self):
        """Restart the unit if beats stopped. Returns True when it did."""
        with self.lock:
            if self.last is None or self.now() - self.last <= self.timeout:
                return False
            self.last = None  # disarm until the new instance beats
            self.restarts += 1
        self.run(["systemctl", "restart", "--no-block", self.unit], capture_output=True)
        if self.on_restart:
            try:
                self.on_restart()
            except Exception:  # noqa: BLE001
                pass
        return True

    def loop(self, every=3):
        while True:
            time.sleep(every)
            try:
                self.check()
            except Exception:
                pass
