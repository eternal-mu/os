"""stage/overlay/usr/local/bin/firstframe: the HOME-frame marker is written only for a HOME frame in phase "home", and a setup
screen's frame earlier in the same boot must not end the probe (tests/firstboot.sh walk timed out on exactly that)."""
import os, stat, subprocess, tempfile, threading, time, unittest

SCRIPT = os.environ.get("FF_SCRIPT") or os.path.join(os.path.dirname(__file__), "..", "..", "stage", "overlay", "usr", "local", "bin", "firstframe")
GOOD, BLACK = 3000, 0   # bytes of non-null pixel data grim "returns": inside the HOME band, or a black panel


class FirstFrame(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.run = self.d + "/run"; os.mkdir(self.run)
        os.mkdir(self.d + "/bin"); self.xdg = self.d + "/xdg"; os.mkdir(self.xdg)
        self.sock = self.xdg + "/wayland-0"
        import socket
        self.srv = socket.socket(socket.AF_UNIX); self.srv.bind(self.sock)   # a real socket node: the script tests -S
        open(self.d + "/splash.conf", "w").write("Virtual-1 0 0\n")
        self.set_frame(BLACK)
        open(self.d + "/bin/grim", "w").write('#!/bin/bash\nhead -c "$(cat %s/frame)" /dev/zero | tr "\\0" x\n' % self.d)
        os.chmod(self.d + "/bin/grim", 0o755)
        open(self.run + "/splash-done", "w").close()

    def set_frame(self, n):
        open(self.d + "/frame", "w").write(str(n))

    def phase(self, p):
        open(self.run + "/phase", "w").write(p + "\n")

    def start(self, **env):
        e = dict(os.environ, PATH=self.d + "/bin:" + os.environ["PATH"], XDG_RUNTIME_DIR=self.xdg, FF_RUN=self.run, FF_TTY=self.d + "/tty",
                 FF_CONF=self.d + "/splash.conf", FF_NAP="0.05", FF_SLOW="0.05", FF_HOME_FOR="3", FF_WAIT_FOR="6")
        e.update(env)
        return subprocess.Popen(["bash", SCRIPT], env=e)

    def marker(self):
        return os.path.exists(self.run + "/home-frame")

    def test_home_frame_in_phase_home_writes_the_marker_and_exits(self):
        self.phase("home"); self.set_frame(GOOD)
        p = self.start(); self.assertEqual(p.wait(60), 0); self.assertTrue(self.marker())

    def test_setup_frame_does_not_end_the_probe_or_write_the_marker(self):
        self.phase("wizard"); self.set_frame(GOOD)
        p = self.start(); time.sleep(1.0)
        self.assertIsNone(p.poll(), "probe quit on the setup screen's frame"); self.assertFalse(self.marker())
        self.phase("home")   # the wizard finished, Azahar started, HOME draws
        self.assertEqual(p.wait(60), 0); self.assertTrue(self.marker())

    def test_device_without_a_first_boot_client_has_no_phase_file_and_is_home(self):
        """RG DS 2026-12-16 e2e: /opt/azahar/usr/bin/eternalos-firstboot is absent, eternalos-azahar never writes /run/eternalos/phase, so the probe
        waited for phase=home for an hour (grim every second, ~2% of a core at HOME idle) and never wrote the marker. No phase file
        once Azahar started (azahar-start) means there is no setup client: HOME."""
        self.set_frame(GOOD); open(self.run + "/azahar-start", "w").close()
        p = self.start(); self.assertEqual(p.wait(60), 0); self.assertTrue(self.marker())

    def test_device_without_the_splash_uses_the_fade_marker_as_the_go(self):
        """RG DS: no splash service writes splash-done, so the probe never looked at a frame (live e2e 2026-12-16: no home-frame 115 s after boot).
        The fade marker (HOME's first service call logged) is the same signal."""
        os.unlink(self.run + "/splash-done"); open(self.run + "/azahar-start", "w").close(); open(self.run + "/fade", "w").close()
        self.set_frame(GOOD)
        t0 = time.monotonic(); p = self.start(FF_FADE_GRACE="2", FF_WAIT_FOR="60")
        self.assertEqual(p.wait(60), 0); self.assertTrue(self.marker())
        self.assertGreaterEqual(time.monotonic() - t0, 1.0, "looked before the fade grace")   # SECONDS counts whole seconds: 2 s of grace is at least 1 s of wall time

    def test_no_splash_and_no_fade_yet_does_not_look(self):
        os.unlink(self.run + "/splash-done"); open(self.run + "/azahar-start", "w").close(); self.set_frame(GOOD)
        p = self.start(FF_WAIT_FOR="1", FF_HOME_FOR="1"); self.assertEqual(p.wait(60), 0); self.assertFalse(self.marker())

    def test_no_phase_file_before_azahar_started_is_not_home(self):
        self.set_frame(GOOD)
        p = self.start(FF_WAIT_FOR="1"); self.assertEqual(p.wait(60), 0); self.assertFalse(self.marker())

    def test_black_panel_in_phase_home_gives_up_without_a_marker(self):
        self.phase("home"); self.set_frame(BLACK)
        p = self.start(FF_HOME_FOR="1"); self.assertEqual(p.wait(60), 0); self.assertFalse(self.marker())

    def test_no_home_phase_at_all_gives_up_after_the_wait_limit(self):
        self.phase("wizard"); self.set_frame(GOOD)
        p = self.start(FF_WAIT_FOR="1"); self.assertEqual(p.wait(60), 0); self.assertFalse(self.marker())


if __name__ == "__main__":
    unittest.main()
