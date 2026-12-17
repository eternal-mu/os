"""sysbridge/hw.py host_run: a host-changing command (time, zone, NTP, power, mixer, rfkill, systemctl) runs only on an EternalOS image
(/etc/eternalos-release). Anywhere else (a dev machine, CI, a test that forgot its fake) it is refused and nothing is executed."""
import os, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
import hw  # noqa: E402

HOST_CHANGING = [["timedatectl", "set-timezone", "UTC"], ["timedatectl", "set-ntp", "false"], ["timedatectl", "set-time", "@1"],
                 ["systemctl", "reboot", "--no-block"], ["systemctl", "poweroff"], ["systemctl", "suspend"], ["systemctl", "restart", "x.service"],
                 ["reboot"], ["poweroff"], ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%"], ["amixer", "-q", "sset", "Master", "5%"],
                 ["rfkill", "block", "wifi"]]
READ_ONLY = [["timedatectl", "show"], ["systemctl", "is-active", "x"], ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], ["amixer", "sget", "Master"]]


class Guard(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.marker = self.d + "/eternalos-release"; self.ran = []
        self.real = lambda cmd, **kw: (self.ran.append(cmd), subprocess.CompletedProcess(cmd, 0, "", ""))[1]

    def run_(self, cmd):
        return hw.host_run(cmd, marker=self.marker, runner=self.real, capture_output=True)

    def test_every_host_changing_call_is_refused_off_the_image(self):
        for cmd in HOST_CHANGING:
            r = self.run_(cmd)
            self.assertEqual(r.returncode, 126, cmd)
        self.assertEqual(self.ran, [])

    def test_on_the_image_they_run(self):
        open(self.marker, "w").write("EternalOS\n")
        for cmd in HOST_CHANGING:
            self.assertEqual(self.run_(cmd).returncode, 0)
        self.assertEqual(self.ran, HOST_CHANGING)

    def test_read_only_calls_always_run(self):
        for cmd in READ_ONLY:
            self.assertEqual(self.run_(cmd).returncode, 0)
        self.assertEqual(self.ran, READ_ONLY)

    def test_the_default_marker_is_etc_eternalos_release(self):
        self.assertEqual(hw.RELEASE_MARKER, "/etc/eternalos-release")

    def test_the_default_runners_are_guarded(self):
        # a Clock/PowerCtl/Mixer built without a runner must not reach the host off the image (this machine has no marker)
        if os.path.exists(hw.RELEASE_MARKER):
            self.skipTest("running on an EternalOS image")
        self.assertIs(hw.Clock().run, hw.host_run); self.assertIs(hw.PowerCtl().run, hw.host_run)
        self.assertIs(hw.Mixer("alsa").run, hw.host_run)
        hw.Clock(reset_tz=lambda: None).set_zone("UTC"); hw.PowerCtl().act("reboot"); hw.Mixer("alsa").set(5)   # refused, never executed

    def test_kernel_tz_reset_is_refused_off_the_image(self):
        if os.path.exists(hw.RELEASE_MARKER):
            self.skipTest("running on an EternalOS image")
        self.assertFalse(hw.Clock._reset_kernel_tz())


if __name__ == "__main__":
    unittest.main()
