"""Power-off screen (2026-12-17): the panels show the logo fading to black on poweroff/reboot/halt and no console text draws after sway exits.
Parses the shipped unit, script, kernel command lines and the transition client source, not a running systemd."""
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
UNIT = os.path.join(ROOT, "stage/overlay/etc/systemd/system/eternalos-poweroff.service")
SCRIPT = os.path.join(ROOT, "stage/overlay/usr/local/bin/eternalos-poweroff")
BOOT = os.path.join(ROOT, "devices/rgds/boot")


def read(p):
    return open(p).read()


def unit_keys(path):
    out = {}
    for line in read(path).splitlines():
        line = line.strip()
        if line and line[0] not in "#;[" and "=" in line:
            k, _, v = line.partition("=")
            out.setdefault(k.strip(), []).extend(v.split())
    return out


def cmdlines():
    ext = re.search(r"^\s*APPEND (.*)", read(f"{BOOT}/extlinux.conf"), re.M).group(1)
    return {"extlinux.conf": ext.split(),
            "boot.cmd": re.search(r"setenv bootargs (.*?)(?:;|'|$)", read(f"{BOOT}/boot.cmd"), re.M).group(1).split(),
            "boot-rocknix.cmd": re.search(r"setenv bootargs (.*)", read(f"{BOOT}/boot-rocknix.cmd")).group(1).split()}


class UnitOrdering(unittest.TestCase):
    def test_draws_before_the_compositor_stops(self):
        """A stop job runs in reverse start order: After=kiosk.service means our ExecStop (the animation) runs while sway still holds the panels."""
        u = unit_keys(UNIT)
        self.assertIn("kiosk.service", u["After"])
        self.assertNotIn("kiosk.service", u.get("Before", []))
        self.assertTrue(any(l.startswith("ExecStop=") and "eternalos-poweroff" in l for l in read(UNIT).splitlines()))

    def test_stopped_by_every_way_down(self):
        u = unit_keys(UNIT)
        self.assertEqual(u["DefaultDependencies"], ["no"])
        self.assertIn("shutdown.target", u["Conflicts"])      # poweroff, reboot, halt and kexec all pull shutdown.target in
        self.assertIn("shutdown.target", u["Before"])
        self.assertEqual(u["Type"], ["oneshot"])
        self.assertEqual(u["RemainAfterExit"], ["yes"])

    def test_the_hold_process_outlives_the_stop_job(self):
        """The client holds black until sway's display dies; the unit's cgroup kill would drop the overlay and show HOME for a frame."""
        self.assertEqual(unit_keys(UNIT)["KillMode"], ["none"])

    def test_stop_is_bounded_and_never_fails_the_shutdown(self):
        u = unit_keys(UNIT)
        self.assertLessEqual(int(u["TimeoutStopSec"][0]), 5)
        self.assertTrue(all("-" == l.split("=", 1)[1][0] for l in read(UNIT).splitlines() if l.startswith("ExecStop=")))

    def test_enabled_in_the_image(self):
        self.assertIn("eternalos-poweroff.service", read(f"{ROOT}/stage/customize.sh"))
        self.assertIn("WantedBy", read(UNIT))


class Script(unittest.TestCase):
    s = read(SCRIPT)

    def test_status_text_and_printk_are_silenced_first(self):
        self.assertIn("kill -RTMIN+21 1", self.s)             # PID 1: SIGRTMIN+21 = systemd.show_status=no
        self.assertRegex(self.s, r"printk")
        self.assertLess(self.s.index("RTMIN+21"), self.s.index("eternalos-transition"))

    def test_fbcon_is_unbound_and_the_fbdev_buffer_blanked_before_sway_exits(self):
        self.assertRegex(self.s, r"/sys/class/vtconsole/vtcon\*")
        self.assertIn("frame buffer", self.s)
        self.assertRegex(self.s, r"echo 0 > .*bind")
        self.assertRegex(self.s, r"/dev/zero.*(/dev/fb0|\$fb)|(/dev/fb0|\$fb).*/dev/zero")
        self.assertLess(self.s.index("bind"), self.s.index("eternalos-transition"))

    def test_serial_console_is_left_alone(self):
        code = "\n".join(l for l in self.s.splitlines() if not l.lstrip().startswith("#"))
        self.assertNotIn("ttyS2", code)
        self.assertNotRegex(code, r"vtcon0")

    def test_runs_the_existing_client_as_the_kiosk_user_on_the_session_display(self):
        self.assertIn("eternalos-transition --poweroff", self.s)
        self.assertIn("runuser -u kiosk", self.s)
        self.assertIn("WAYLAND_DISPLAY", self.s)

    def test_reduced_motion_is_a_still_frame(self):
        self.assertRegex(self.s, r"reduce-motion.*\n?.*still|still.*reduce-motion")

    def test_always_exits_zero(self):
        self.assertRegex(self.s.rstrip().splitlines()[-1], r"exit 0")


class Client(unittest.TestCase):
    c = read(f"{ROOT}/stage/splash/transition.c")

    def test_poweroff_mode_fades_the_logo_to_black_in_600ms_and_holds(self):
        self.assertIn('"--poweroff"', self.c)
        self.assertIn("POWEROFF_FADE_MS 600", self.c)
        self.assertIn("fork()", self.c)                         # the parent returns once black is up; the child holds it

    def test_poweroff_mode_never_fades_back_to_the_desktop(self):
        self.assertIn("poweroff_mode", self.c)
        self.assertRegex(self.c, r"!poweroff_mode && now - last_cmd > IDLE_LIMIT_US|if \(!quitting && !poweroff_mode")


class KernelArgs(unittest.TestCase):
    def test_no_cursor_or_console_text_on_the_panels_from_any_card_cmdline(self):
        for name, args in cmdlines().items():
            with self.subTest(name):
                self.assertIn("vt.global_cursor_default=0", args)
                self.assertIn("quiet", args)

    def test_serial_console_unchanged(self):
        for name, args in cmdlines().items():
            with self.subTest(name):
                self.assertIn("console=ttyS2,1500000", args)
                self.assertLess(args.index("console=ttyS2,1500000"), args.index("console=tty0"))


if __name__ == "__main__":
    unittest.main()
