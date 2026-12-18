"""sysbridge.py main(): the command line, the failure exits, and the hardcore probe the sleeper reads (the rest of main() is wiring that needs the device)."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import sysbridge  # noqa: E402


def exits(argv):
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        with mock.patch.object(sysbridge, "make_server", side_effect=AssertionError("started the server")):
            try:
                sysbridge.main(argv)
            except SystemExit as e:
                return e.code, err.getvalue()
    raise AssertionError("main() returned")


class Arguments(unittest.TestCase):
    def test_defaults_are_the_devices_paths(self):
        a = sysbridge.parse_args([])
        self.assertEqual((a.socket, a.state, a.ota, a.resume_marker, a.profile, a.fake, a.dev_dir),
                         ("/run/sysbridge.sock", "/var/lib/eternalos/settings.json", "/etc/eternalos/ota.json", "/var/lib/eternalos/resume-pending", None, None, None))
        self.assertEqual((a.watchdog, a.health_timeout), (45, 240))

    def test_every_option_is_read(self):
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, "f.json")
            open(f, "w").write('{"Home": {"security": "wpa", "signal": 80, "psk": "x"}}')
            a = sysbridge.parse_args(["--socket", "/s", "--profile", "/p.json", "--state", "/st.json", "--resume-marker", "/m", "--ota", "/o.json",
                                      "--dev-dir", "/d", "--watchdog", "9", "--health-timeout", "30", "--fake", f])
        self.assertEqual((a.socket, a.profile, a.state, a.resume_marker, a.ota, a.dev_dir, a.watchdog, a.health_timeout, a.fake_networks),
                         ("/s", "/p.json", "/st.json", "/m", "/o.json", "/d", 9, 30, {"Home": {"security": "wpa", "signal": 80, "psk": "x"}}))

    def test_a_bad_option_or_number_exits_2_before_anything_starts(self):
        for argv in (["--nope"], ["--watchdog", "soon"], ["--health-timeout"], ["--socket"]):
            code, err = exits(argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("usage", err)

    def test_help_exits_0(self):
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as e:
                sysbridge.main(["--help"])
        self.assertEqual(e.exception.code, 0)

    def test_a_missing_or_broken_fake_networks_file_is_a_usage_error_not_a_traceback(self):
        with tempfile.TemporaryDirectory() as t:
            bad = os.path.join(t, "bad.json")
            open(bad, "w").write("{not json")
            for path in (os.path.join(t, "none.json"), bad):
                code, err = exits(["--fake", path])
                self.assertEqual(code, 2, path)
                self.assertIn("--fake", err)


class HardcoreProbe(unittest.TestCase):
    def probe(self, content):
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "launch.json")
            if content is not None:
                open(p, "w").write(content if isinstance(content, str) else json.dumps(content))
            return sysbridge.hardcore_now(p)

    def test_only_a_hardcore_retroarch_session_counts(self):
        self.assertTrue(self.probe({"engine": "retroarch", "hardcore": True}))
        self.assertFalse(self.probe({"engine": "retroarch", "hardcore": False}))
        self.assertFalse(self.probe({"engine": "retroarch"}))
        self.assertFalse(self.probe({"engine": "melonds", "hardcore": True}))
        self.assertFalse(self.probe({"engine": "retroarch", "hardcore": "yes"}))   # only the boolean true

    def test_a_missing_empty_or_broken_file_is_not_hardcore(self):
        for content in (None, "", "{broken", "[1, 2]", "null", "\"retroarch\""):
            self.assertFalse(self.probe(content), repr(content))


if __name__ == "__main__":
    unittest.main()
