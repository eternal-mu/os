"""ota.* through the real sysbridge socket, and tools/ota-make-release."""
import errno, json, os, socket, subprocess, sys, tempfile, threading, time, unittest
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
from otahelp import Env  # noqa: E402
from backends import FakeWifi  # noqa: E402
from ota.api import OtaApi  # noqa: E402
from ota.errors import OtaError  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from test_sysbridge import Client  # noqa: E402

REPO = os.path.join(os.path.dirname(__file__), "..", "..")
TOOL = os.path.join(REPO, "tools", "ota-make-release")


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.env = Env(); self.addCleanup(self.env.close)
        self.env.publish("0.2.0", 20, notes="Faster HOME launch."); self.env.serve()
        self.start()

    def start(self):
        d = tempfile.mkdtemp(); self.path = os.path.join(d, "s.sock")
        self.srv = make_server(self.path, Bridge(FakeWifi({}), ota=OtaApi(self.env.boot())))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.c = Client(self.path)
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close()))

    def wait_state(self, want, secs=120):
        end = time.time() + secs
        while time.time() < end:
            r = self.c.call(id=9, cmd="ota.status")["result"]
            if r["state"] == want and not r["busy"]:
                return r
            time.sleep(0.05)
        self.fail(f"never reached {want}: {r}")

    def test_hello_and_status(self):
        self.assertTrue(self.c.call(id=1, cmd="hello")["result"]["ota"])
        r = self.c.call(id=2, cmd="ota.status")["result"]
        self.assertEqual((r["ota"], r["state"], r["version"], r["channel"], r["auto"], r["can_rollback"]), (1, "idle", "0.1.0", "stable", False, False))

    def test_check_apply_reboot_confirm_rollback_over_the_socket(self):
        r = self.c.call(id=1, cmd="ota.check")["result"]
        self.assertEqual((r["available"], r["version"], r["notes"]), (True, "0.2.0", "Faster HOME launch."))
        self.assertEqual(self.c.call(id=2, cmd="ota.apply", switch=False)["result"], {"started": True})
        self.assertEqual(self.wait_state("ready")["update"]["version"], "0.2.0")
        self.assertEqual(self.env.bc.active(), "a")
        self.c.call(id=3, cmd="ota.apply")
        self.wait_state("reboot_required")
        self.env.bc.reboot(); self.srv.shutdown(); self.srv.server_close(); self.env.boot(); self.start()  # reboot: new sysbridge
        self.assertEqual(self.c.call(id=4, cmd="ota.status")["result"]["state"], "unconfirmed")
        self.assertEqual(self.c.call(id=5, cmd="ota.mark_good")["result"]["slot"], "b")
        s = self.c.call(id=6, cmd="ota.status")["result"]
        self.assertEqual((s["version"], s["can_rollback"], s["previous"]["version"]), ("0.2.0", True, "0.1.0"))
        self.assertEqual(self.c.call(id=7, cmd="ota.rollback")["result"], {"reboot_required": True, "slot": "a", "version": "0.1.0"})

    def test_channel_auto_and_errors(self):
        self.assertEqual(self.c.call(id=1, cmd="ota.channel", channel="beta")["result"], {"channel": "beta"})
        self.assertEqual(self.c.call(id=2, cmd="ota.channel")["result"], {"channel": "beta"})
        self.assertEqual(self.c.call(id=3, cmd="ota.channel", channel="x")["error"], "bad_value")
        self.assertEqual(self.c.call(id=4, cmd="ota.auto", enabled=True)["result"], {"enabled": True})
        self.assertEqual(self.c.call(id=5, cmd="ota.auto", enabled="yes")["error"], "bad_value")
        self.assertEqual(self.c.call(id=6, cmd="ota.rollback")["error"], "no_previous")
        self.assertEqual(self.c.call(id=7, cmd="ota.nope")["error"], "unknown_cmd")
        r = self.c.call(id=8, cmd="ota.check")["result"]  # beta has no manifest on this host (not published yet): no update right now, no error
        self.assertFalse(r["available"]); self.assertNotIn("unreachable", r)
        self.assertIsNone(self.c.call(id=9, cmd="ota.status")["result"]["last_error"])

    def test_no_ota_configured(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "x.sock")
        srv = make_server(p, Bridge(FakeWifi({})))
        threading.Thread(target=srv.serve_forever, daemon=True).start(); self.addCleanup(srv.shutdown)
        c = Client(p)
        self.assertFalse(c.call(id=1, cmd="hello")["result"]["ota"])
        self.assertEqual(c.call(id=2, cmd="ota.status")["error"], "ota_unavailable")

    def test_apply_of_a_half_published_release_is_no_update_right_now_not_an_error(self):
        os.unlink(os.path.join(self.env.host, "stable", "manifest.json.sig"))   # 404 on the signature: not (fully) published yet
        self.c.call(id=1, cmd="ota.apply")
        end = time.time() + 30
        while time.time() < end and self.c.call(id=2, cmd="update.status")["result"]["phase"] not in ("up_to_date", "error"):
            time.sleep(0.05)
        s = self.c.call(id=3, cmd="update.status")["result"]
        self.assertEqual((s["phase"], s["error"]), ("up_to_date", None))
        self.assertIsNone(self.c.call(id=4, cmd="ota.status")["result"]["last_error"])

    def test_second_apply_while_running_is_busy(self):
        gate = threading.Event()
        api = OtaApi(self.env.engine)
        api.worker = threading.Thread(target=gate.wait); api.worker.start()
        try:
            for cmd, req in (("ota.apply", {}), ("ota.check", {}), ("ota.rollback", {}),
                             ("ota.mark_good", {}), ("ota.channel", {"channel": "beta"}),
                             ("ota.auto", {"enabled": True})):
                with self.subTest(cmd=cmd):
                    with self.assertRaises(OtaError) as c:
                        api.handle(cmd, req)
                    self.assertEqual(c.exception.code, "busy")
        finally:
            gate.set()
            api.worker.join(5)

    def test_check_excludes_apply_until_the_manifest_is_cached(self):
        reached, release = threading.Event(), threading.Event()
        api = OtaApi(self.env.engine)
        check = api.e.check

        def delayed_check():
            reached.set()
            release.wait(5)
            return check()

        api.e.check = delayed_check
        checking = threading.Thread(target=api.handle, args=("ota.check", {}))
        checking.start()
        try:
            self.assertTrue(reached.wait(5))
            with self.assertRaises(OtaError) as c:
                api.handle("ota.apply", {})
            self.assertEqual(c.exception.code, "busy")
        finally:
            release.set()
            checking.join(5)
            if api.worker is not None:
                api.worker.join(5)

    def test_disk_full_during_apply_is_reported_as_no_space(self):
        api = OtaApi(self.env.engine)

        def disk_full():
            raise OSError(errno.ENOSPC, "disk full")

        api.e.apply = disk_full
        api.handle("ota.apply", {})
        api.worker.join(5)
        self.assertEqual(api.handle("ota.status", {})["last_error"], "no_space")


class ToolTest(unittest.TestCase):
    def run_tool(self, *a):
        return subprocess.run([sys.executable, "-I", TOOL, *a], capture_output=True, text=True)

    def test_build_signs_and_engine_accepts_it(self):
        d = tempfile.mkdtemp()
        for n, b in (("sys.img", b"S" * 5000), ("boot.img", b"B" * 700)):
            open(os.path.join(d, n), "wb").write(b)
        r = self.run_tool("build", "--out", d + "/out", "--version", "1.2.3", "--build", "7", "--system", d + "/sys.img",
                          "--boot", f"rpduo={d}/boot.img", "--boot", f"rgds={d}/boot.img:raw:3", "--test-key", "--notes", "hi")
        self.assertEqual(r.returncode, 0, r.stderr)
        from ota import manifest as mf
        from ota.testkey import TEST_PUBLIC
        raw = open(d + "/out/stable/manifest.json", "rb").read(); sig = open(d + "/out/stable/manifest.json.sig").read()
        m = mf.parse(raw, sig, [TEST_PUBLIC], "stable", "rgds")
        self.assertEqual((m["version"], m["build"], m["boot"]["rev"], m["notes"]), ("1.2.3", 7, 3, "hi"))
        self.assertTrue(os.path.exists(f"{d}/out/stable/blobs/{m['system']['sha256']}.img"))

    def test_refuses_empty_image_and_missing_key_and_key_in_repo(self):
        d = tempfile.mkdtemp(); open(d + "/e", "wb").close(); open(d + "/s", "wb").write(b"x")
        base = ["build", "--out", d + "/o", "--version", "1", "--build", "1"]
        self.assertNotEqual(self.run_tool(*base, "--system", d + "/e", "--boot", f"d={d}/s", "--test-key").returncode, 0)
        self.assertNotEqual(self.run_tool(*base, "--system", d + "/s", "--boot", f"d={d}/e", "--test-key").returncode, 0)
        self.assertNotEqual(self.run_tool(*base, "--system", d + "/s", "--boot", f"d={d}/s").returncode, 0)  # no key option
        r = self.run_tool(*base, "--system", d + "/s", "--boot", f"d={d}/s", "--key", os.path.join(REPO, "README.md"))
        self.assertIn("inside the repo", r.stderr)
        r = self.run_tool("keygen", "--out", os.path.join(REPO, "k.key"))
        self.assertIn("inside the repo", r.stderr); self.assertFalse(os.path.exists(os.path.join(REPO, "k.key")))

    def test_keygen_outside_repo_and_real_key_signs(self):
        d = tempfile.mkdtemp()
        r = self.run_tool("keygen", "--out", d + "/k"); self.assertEqual(r.returncode, 0, r.stderr)
        pub = bytes.fromhex(r.stdout.split()[-1]); self.assertEqual(oct(os.stat(d + "/k").st_mode & 0o777), "0o600")
        open(d + "/s", "wb").write(b"x")
        self.assertEqual(self.run_tool("build", "--out", d + "/o", "--version", "1", "--build", "1", "--system", d + "/s", "--boot", f"d={d}/s", "--key", d + "/k").returncode, 0)
        from ota import manifest as mf
        mf.parse(open(d + "/o/stable/manifest.json", "rb").read(), open(d + "/o/stable/manifest.json.sig").read(), [pub], "stable", "d")
        from ota.testkey import TEST_PUBLIC
        with self.assertRaises(Exception):  # the test key does not verify a real-key release
            mf.parse(open(d + "/o/stable/manifest.json", "rb").read(), open(d + "/o/stable/manifest.json.sig").read(), [TEST_PUBLIC], "stable", "d")


if __name__ == "__main__":
    unittest.main()
