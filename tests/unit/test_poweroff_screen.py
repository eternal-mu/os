"""Power-off screen (2026-12-17): the panels show the logo fading to black on poweroff/reboot/halt and no console text draws after sway exits.
Parses the shipped unit, script, kernel command lines and the transition client source, not a running systemd."""
import importlib.machinery
import importlib.util
import json
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
UNIT = os.path.join(ROOT, "stage/overlay/etc/systemd/system/eternalos-poweroff.service")
SCRIPT = os.path.join(ROOT, "stage/overlay/usr/local/bin/eternalos-poweroff")
BOOT = os.path.join(ROOT, "devices/rgds/boot")
WATCH = os.path.join(ROOT, "stage/overlay/usr/local/bin/eternalos-poweroff-watch")
WATCH_UNIT = os.path.join(ROOT, "stage/overlay/etc/systemd/system/eternalos-poweroff-watch.service")
LOGIND = os.path.join(ROOT, "image/build-system.sh")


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

    def test_poweroff_surface_is_opaque_black_from_the_first_frame(self):
        # Only the logo's colour weight fades in; the layer itself never lets HOME show through (no stale HOME pieces).
        import re
        m = re.search(r"static void render\(.*?\n}\n", self.c, re.S)
        self.assertIsNotNone(m)
        body = m.group(0)
        self.assertRegex(body, r"ca = poweroff_mode \? 256 : a")
        self.assertNotIn("if (a == 0) { memset", body)                   # a transparent clear at alpha 0 would show HOME
        self.assertIn("if (a == 0 && !poweroff_mode)", body)
        self.assertNotRegex(body, r"\(a \* 255 >> 8\) << 24")             # every pixel alpha comes from ca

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


def load_watch():
    loader = importlib.machinery.SourceFileLoader("eternalos_poweroff_watch", WATCH)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def signal(member="PrepareForShutdown", value=True, iface="org.freedesktop.login1.Manager"):
    """One line of `busctl monitor --json=short` for a signal with a single boolean."""
    return json.dumps({"type": "signal", "path": "/org/freedesktop/login1", "interface": iface, "member": member,
                       "payload": {"type": "b", "data": [value]}})


class InhibitorWatch(unittest.TestCase):
    """2026-12-17 VM sweep: in a real poweroff the stop job ran while sway was already going down (exit 3/4, no layer-shell / no output), so
    the fade never showed. logind sends PrepareForShutdown(true) BEFORE it starts poweroff.target and waits for delay inhibitors (up to
    InhibitDelayMaxSec): a delay lock held by the session runs the fade while sway is still whole."""

    def test_true_starts_the_fade_and_the_lock_is_released_after_it(self):
        w = load_watch()
        calls = []
        rc = w.watch(iter([signal(value=False), "", "not json", signal("PrepareForSleep"), signal(), signal()]), lambda: calls.append("fade"))
        self.assertEqual(calls, ["fade"])                      # once: the lines after the first start are never read
        self.assertEqual(rc, 0)

    def test_other_signals_and_false_never_fade(self):
        w = load_watch()
        calls = []
        rc = w.watch(iter([signal(value=False), signal("PrepareForSleep"), signal(iface="org.example.Other"), "{}", "[]"]), lambda: calls.append(1))
        self.assertEqual(calls, [])
        self.assertNotEqual(rc, 0)                              # the monitor ended without a shutdown: exit non-zero so the unit restarts and re-takes the lock

    def test_a_failing_fade_still_releases_the_lock(self):
        w = load_watch()

        def boom():
            raise OSError("no fade")
        self.assertEqual(w.watch(iter([signal()]), boom), 0)

    def test_fade_runs_the_poweroff_script(self):
        self.assertIn("/usr/local/bin/eternalos-poweroff", read(WATCH))

    def test_monitors_only_the_logind_signal(self):
        s = read(WATCH)
        self.assertIn("login1", s)
        self.assertIn("PrepareForShutdown", s)

    def test_unit_holds_a_delay_inhibitor_while_the_session_runs(self):
        t = read(WATCH_UNIT)
        u = unit_keys(WATCH_UNIT)
        self.assertRegex(t, r"ExecStart=.*systemd-inhibit.*--what=shutdown.*--mode=delay.*eternalos-poweroff-watch")
        self.assertIn("kiosk.service", u["After"])
        self.assertIn("graphical.target", u["WantedBy"])
        self.assertEqual(u["Restart"], ["on-failure"])          # taken again if the monitor dies; a finished fade is exit 0: no restart
        self.assertEqual(u["KillMode"], ["none"])               # the black overlay client outlives this unit
        self.assertNotIn("Conflicts", u)                        # it must keep the lock until shutdown starts; systemd stops it later with the rest

    def test_unit_enabled_in_the_image(self):
        self.assertIn("eternalos-poweroff-watch.service", read(f"{ROOT}/stage/customize.sh"))

    def test_logind_waits_long_enough_for_the_fade(self):
        m = re.search(r"InhibitDelayMaxSec=(\d+)", read(LOGIND))
        self.assertIsNotNone(m)
        self.assertGreaterEqual(int(m.group(1)), 5)             # fade 0.2 + hold 0.15 + dim 0.6 s, plus the script's silencing and a slow panel

    def test_the_stop_job_is_only_a_fallback_and_skips_a_fade_already_shown(self):
        s = read(SCRIPT)
        self.assertIn("/run/eternalos-poweroff-shown", s)
        code = [l for l in s.splitlines() if not l.lstrip().startswith("#")]
        self.assertLess(next(i for i, l in enumerate(code) if "-e /run/eternalos-poweroff-shown" in l),
                        next(i for i, l in enumerate(code) if "eternalos-transition --poweroff" in l))
        # the stamp is written only after the client succeeded: a failed first try (exit 3/4) lets the stop job try again
        self.assertLess(next(i for i, l in enumerate(code) if "eternalos-transition --poweroff" in l),
                        next(i for i, l in enumerate(code) if "touch /run/eternalos-poweroff-shown" in l))


if __name__ == "__main__":
    unittest.main()
