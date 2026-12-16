"""Screenshot.take ran grim with WAYLAND_DISPLAY=wayland-0; on the RG DS the kiosk's sway socket is wayland-1 (2026-12-16 device check 2:
HOME + R fired `action screenshot` and sysbridge answered screenshot_failed, grim: "failed to create display")."""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
from hw import Screenshot  # noqa: E402


class FakeRun:
    def __init__(self, png=True):
        self.calls, self.png = [], png

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        if "grim" in argv and self.png:
            open(argv[-1], "wb").write(b"\x89PNG\r\n\x1a\n" + b"\0" * 8 + (640).to_bytes(4, "big") + (480).to_bytes(4, "big"))
        return subprocess.CompletedProcess(argv, 0, stdout="1000\n", stderr="")


class WaylandDisplay(unittest.TestCase):
    def shoot(self, sockets):
        with tempfile.TemporaryDirectory() as t:
            rt = os.path.join(t, "run-user")
            os.makedirs(os.path.join(rt, "1000"))
            for s in sockets:
                open(os.path.join(rt, "1000", s), "w").close()
            run = FakeRun()
            Screenshot(dir=os.path.join(t, "shots"), runner=run, runtime_base=rt + "/", cue_path=os.path.join(t, "cue.wav"), player=["true"]).take()
            return [a for a in run.calls if "grim" in a][0]

    def test_uses_the_socket_that_exists(self):
        argv = self.shoot(["wayland-1", "wayland-1.lock", "sway-ipc.1000.1.sock"])
        self.assertIn("WAYLAND_DISPLAY=wayland-1", argv)

    def test_default_is_wayland_0_when_nothing_is_there(self):
        self.assertIn("WAYLAND_DISPLAY=wayland-0", self.shoot([]))

    def test_lock_files_are_not_sockets(self):
        self.assertIn("WAYLAND_DISPLAY=wayland-0", self.shoot(["wayland-0", "wayland-0.lock"]))


if __name__ == "__main__":
    unittest.main()
