"""Rescue access over USB (sysbridge/rescue.py): verb parsing, forced-command key rewrite, status/logs rendering, scrubbing, reboot plan."""
import io
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
import rescue as R  # noqa: E402

ED = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl kyle@box"
RSA = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABgQC7 other"


class Parse(unittest.TestCase):
    def test_plain_verbs(self):
        for v in ("status", "reboot", "reboot-rocknix"):
            self.assertEqual(R.parse_command(v), (v, []))
            self.assertEqual(R.parse_command("  %s  " % v), (v, []))

    def test_logs_defaults_and_args(self):
        v, a = R.parse_command("logs")
        self.assertEqual((v, a[0], a[1:]), ("logs", R.LOG_DEFAULT, list(R.DEFAULT_UNITS)))
        self.assertEqual(R.parse_command("logs 50 kiosk sysbridge.service"), ("logs", [50, "kiosk", "sysbridge"]))
        self.assertEqual(R.parse_command("logs kiosk"), ("logs", [R.LOG_DEFAULT, "kiosk"]))
        self.assertEqual(R.parse_command("logs 2000")[1][0], 2000)

    def test_refused(self):
        for bad in ("", "   ", "sh", "id", "reboot now", "status; id", "logs 0", "logs 2001", "logs -1", "logs 5 ../etc/passwd",
                    "logs 5 -f", "logs 5 a;b", "logs 5 $(id)", "logs 5 `id`", "logs 5 a|b", "logs " + " ".join("u%d" % i for i in range(9)),
                    "logs ٣", "REBOOT", "cat /etc/shadow", "logs 5 " + "x" * 65, "logs 5 a..b"):
            with self.assertRaises(R.Refused, msg=bad):
                R.parse_command(bad)


class Keys(unittest.TestCase):
    @staticmethod
    def slurp(p):
        with open(p) as f:
            return f.read()

    def test_every_plain_key_gets_the_forced_command(self):
        out = R.forced_keys([ED + "\n", RSA + "\n"], command="/x/rescue.py").splitlines()
        self.assertEqual(len(out), 2)
        for ln in out:
            self.assertTrue(ln.startswith('command="/usr/bin/python3 /x/rescue.py cmd",no-pty,no-port-forwarding,no-agent-forwarding,no-X11-forwarding ssh-'))
        self.assertTrue(out[0].endswith(ED))

    def test_optioned_keys_comments_and_junk_are_dropped(self):
        sneaky = 'command="sh",no-pty ' + ED
        out = R.forced_keys(["# c\n\n%s\nnot a key\n%s\nfrom=\"1.2.3.4\" %s\n" % (sneaky, RSA, ED)], command="/x")
        self.assertEqual(out.count("\n"), 1)
        self.assertIn(RSA, out)
        self.assertNotIn('command="sh"', out)

    def test_duplicates_across_sources_once(self):
        out = R.forced_keys([ED + "\n", ED.replace("kyle@box", "again") + "\n"], command="/x")
        self.assertEqual(out.count("\n"), 1)

    def test_no_keys_no_access(self):
        self.assertEqual(R.forced_keys([]), "")
        self.assertEqual(R.forced_keys([None, "", "garbage"]), "")

    def test_write_keys_file_is_private(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "ak")
            with open(src, "w") as f:
                f.write(ED + "\n")
            self.assertTrue(R.write_keys(os.path.join(d, "run"), [src, os.path.join(d, "missing")]))
            p = os.path.join(d, "run", "authorized_keys")
            self.assertEqual(oct(os.stat(p).st_mode & 0o777), "0o600")
            self.assertIn("command=", self.slurp(p))
            os.unlink(src)
            self.assertFalse(R.write_keys(os.path.join(d, "run"), [src]))
            self.assertEqual(self.slurp(p), "")


FILES = {"/proc/uptime": "123.45 200.0\n", "/proc/sys/kernel/random/boot_id": "0a1b2c3d-1111-2222-3333-444455556666\n",
         "/etc/eternalos/device": "rgds\n", "/proc/sys/kernel/osrelease": "7.3.5\n",
         "/proc/cmdline": "console=tty0 eternalos.selftest=wdt-hang systemd.mask=kiosk.service\n",
         "/run/eternalos/storage/eternalos/boot_ok": "boot_ok 2026-12-16T01:02:03Z uptime 9s kernel 7.3.5\n"}


def fake_run(argv, timeout=8):
    if argv[:2] == ["systemctl", "is-active"]:
        return {"eternalos-ssh.service": "inactive\n", "sysbridge.service": "failed\n", "kiosk.service": "active\n"}.get(argv[2], "active\n")
    if argv[:2] == ["systemctl", "--failed"]:
        return "sysbridge.service loaded failed failed eternalos sysbridge\n"
    if argv[0] == "journalctl":
        return "".join("line %d %s\n" % (i, argv[argv.index("-u") + 1]) for i in range(int(argv[argv.index("-n") + 1]) + 5))
    if argv[0] == "dmesg":
        return "[ 1.0] kernel up\n[ 2.0] net usb0 192.168.1.23 and Example Game.3ds\n"
    return ""


class Status(unittest.TestCase):
    def test_facts_and_render(self):
        f = R.collect_status(fake_run, FILES.get)
        self.assertEqual((f["uptime"], f["device"], f["mode"]), ("123.45s", "rgds", "wdt-hang"))
        self.assertEqual((f["unit:eternalos-ssh"], f["unit:sysbridge"], f["unit:kiosk"]), ("inactive", "failed", "active"))
        self.assertEqual(f["failed"], ["sysbridge.service"])
        t = R.render_status(f)
        self.assertIn("boot_id 0a1b2c3d-1111-2222-3333-444455556666\n", t)
        self.assertIn("unit:sysbridge failed\n", t)
        self.assertIn("failed 1\n  sysbridge.service\n", t)

    def test_everything_missing_still_answers(self):
        t = R.render_status(R.collect_status(lambda a, timeout=8: "", lambda p: None))
        self.assertIn("uptime ?", t)
        self.assertIn("failed 0", t)

    def test_cmdline_mode(self):
        self.assertEqual(R.cmdline_mode("a eternalos.mode=real b"), "real")
        self.assertEqual(R.cmdline_mode("quiet"), "-")

    def test_parse_failed(self):
        self.assertEqual(R.parse_failed("a.service loaded failed failed A\n\n b.mount x y z\n"), ["a.service", "b.mount"])
        self.assertEqual(R.parse_failed(""), [])


class Logs(unittest.TestCase):
    def test_collect_tails_and_sections(self):
        t = R.collect_logs(3, ["kiosk", "sysbridge"], fake_run, lambda p: "a\nb\nc\nd\n" if p == "/flash/eternalos/last-boot.log" else None)
        self.assertIn("==== journal kiosk (last 3)\nline 5 kiosk.service\nline 6 kiosk.service\nline 7 kiosk.service\n", t)
        self.assertIn("==== journal sysbridge", t)
        self.assertIn("==== dmesg", t)
        self.assertIn("==== last-boot.log\nb\nc\nd\n", t)

    def test_cap_keeps_the_end(self):
        t = R.cap("x" * 100 + "END", limit=10)
        self.assertTrue(t.startswith("[cut]") and t.endswith("END"))
        self.assertEqual(R.cap("short"), "short")


class Execute(unittest.TestCase):
    def run_verb(self, text, scrub=lambda t: t, popen=None):
        out = io.StringIO()
        rc = R.execute(text, out, fake_run, FILES.get, popen or (lambda *a, **k: None), scrub)
        return rc, out.getvalue()

    def test_status(self):
        rc, o = self.run_verb("status")
        self.assertEqual(rc, 0)
        self.assertIn("unit:kiosk active", o)

    def test_logs_go_through_the_scrubber(self):
        rc, o = self.run_verb("logs 5 kiosk", scrub=lambda t: t.replace("192.168.1.23", "[ip]").replace("Example Game.3ds", "[file]"))
        self.assertEqual(rc, 0)
        self.assertIn("net usb0 [ip] and [file]", o)
        self.assertNotIn("192.168", o)

    def test_real_scrubber_removes_ips_and_game_files(self):
        import report
        rc, o = self.run_verb("logs 5 kiosk", scrub=lambda t: report.scrub(t, ["Example Game"]))
        self.assertEqual(rc, 0)
        for s in ("192.168.1.23", "Example Game"):
            self.assertNotIn(s, o)

    def test_no_scrubber_no_logs(self):
        def boom(*a, **k):
            raise R.Refused("logs unavailable: scrubber missing")
        out = io.StringIO()
        saved = R.scrubber
        R.scrubber = boom
        try:
            rc = R.execute("logs 5 kiosk", out, fake_run, FILES.get, lambda *a, **k: None)
        finally:
            R.scrubber = saved
        self.assertEqual(rc, 2)
        self.assertIn("refused", out.getvalue())
        self.assertNotIn("line 1 kiosk", out.getvalue())

    def test_refused_verb_runs_nothing(self):
        calls = []
        rc, o = self.run_verb("sh -c id", popen=lambda *a, **k: calls.append(a))
        self.assertEqual(rc, 2)
        self.assertTrue(o.startswith("refused"))
        self.assertEqual(calls, [])

    def test_reboot_spawns_a_detached_forced_reboot_once(self):
        calls = []
        for v in ("reboot", "reboot-rocknix"):
            rc, o = self.run_verb(v, popen=lambda argv, **k: calls.append((argv, k)))
            self.assertEqual(rc, 0)
            self.assertIn("rebooting", o)
        self.assertEqual(len(calls), 2)
        argv, kw = calls[0]
        self.assertEqual(argv[:2], ["/bin/sh", "-c"])
        self.assertTrue(kw["start_new_session"])
        self.assertIn("ROCKNIX", self.run_verb("reboot-rocknix", popen=lambda *a, **k: None)[1])

    def test_failsafe_verbs_parse(self):
        self.assertEqual(R.parse_command("disarm"), ("disarm", []))
        self.assertEqual(R.parse_command("extend 30"), ("extend", [30]))
        for bad in ("disarm now", "extend", "extend 0", "extend 9", "extend 3601", "extend -5", "extend 5 6", "extend x", "extend 1e3"):
            with self.assertRaises(R.Refused, msg=bad):
                R.parse_command(bad)

    def test_failsafe_disarm_and_extend(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            flag, dis = os.path.join(d, "bench-failsafe"), os.path.join(d, "run", "failsafe-disarm")
            self.assertIn("no failsafe armed", R.failsafe_verb("disarm", [], flag, dis))   # no bench flag: nothing is created
            self.assertFalse(os.path.exists(dis))
            open(flag, "w").write("120\n")
            self.assertIn("disarmed", R.failsafe_verb("disarm", [], flag, dis))
            self.assertTrue(os.path.exists(dis))
            self.assertIn("armed", R.failsafe_verb("extend", [250], flag, dis))
            self.assertEqual(open(flag).read().strip(), "250")
            self.assertFalse(os.path.exists(dis))   # extend re-arms

    def test_status_failsafe_line(self):
        out = R.render_status({"uptime": "1s", "failsafe": "armed 120 s", "failed": []})
        self.assertIn("failsafe armed 120 s", out)

    def test_reboot_script_order(self):
        s = R.reboot_script(20, 5)
        self.assertLess(s.index("systemctl reboot"), s.index("sleep 20"))
        self.assertLess(s.index("sleep 20"), s.index("reboot -f"))
        self.assertLess(s.index("reboot -f"), s.index("sysrq-trigger"))


if __name__ == "__main__":
    unittest.main()
