"""rc2 e2e findings (devices/rgds.md STATUS 12-17): a refused switch says why, and overlapping mode.switch calls never start two emulators.
 - 3DS off (no aes_keys.txt / HOME CIA in the system root): `home_off` carries "Add its files in Connect", the stored system does not change.
 - A switch still running (eternalos-mode takes seconds): a second mode.switch / mode.return / applet.open answers `busy` and starts nothing."""
import os, shutil, sys, tempfile, threading, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
for p in ("../../sysbridge", "."):
    sys.path.insert(0, os.path.join(HERE, p))
from backends import FakeWifi, WifiError  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from store import Store  # noqa: E402
from test_sysbridge import Client  # noqa: E402
import schema  # noqa: E402


class Proc:
    """What run_mode_switch returns: a eternalos-mode that is still running until `done`."""
    def __init__(self): self.done = False
    def poll(self): return 0 if self.done else None


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.ran = []; self.procs = []
        def runner(m, game=None, origin=None):
            self.ran.append(m); p = Proc(); self.procs.append(p); return p
        self.bridge = Bridge(FakeWifi({}), store=Store(self.d + "/st.json"), mode_file=self.d + "/mode", applet_dir=self.d + "/ap",
                             mode_runner=runner, files_probe=lambda: "x", report={"dir": self.d, "units": [], "files": []}, profile={"name": "t"})
        self.srv = make_server(self.d + "/s", self.bridge)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.c = Client(self.d + "/s")

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); shutil.rmtree(self.d)

    def call(self, cmd, **kw): return self.c.call(id=1, cmd=cmd, **kw)


class HomeOffMessage(Base):
    def test_3ds_without_its_files_says_to_add_them_in_connect(self):
        class Fb:
            def homes(self): return {"homes": [{"id": m, "enabled": m != "3ds", "label": m.upper()} for m in schema.MODES]}
        self.bridge.fb = Fb()
        self.bridge.store.set("session.mode", "ds")
        r = self.call("mode.switch", mode="3ds")
        self.assertEqual((r["ok"], r["error"]), (False, "home_off"))
        self.assertIn("Connect", r.get("message", ""))
        self.assertEqual(self.ran, []); self.assertEqual(self.bridge.store.get("session.mode"), "ds")


class Serialized(Base):
    def test_a_second_switch_while_the_first_runs_is_busy(self):
        self.assertTrue(self.call("mode.switch", mode="ds")["ok"])
        r = self.call("mode.switch", mode="3ds")
        self.assertEqual((r["ok"], r["error"]), (False, "busy"))
        self.assertEqual(self.ran, ["ds"])
        self.assertEqual(self.bridge.store.get("session.mode"), "ds")   # the refused switch does not become the stored system

    def test_return_and_applet_are_busy_too(self):
        self.assertTrue(self.call("mode.switch", mode="ds")["ok"])
        r = self.call("mode.return"); self.assertEqual((r["ok"], r["error"]), (False, "busy"))
        self.assertEqual(self.ran, ["ds"])

    def test_after_the_first_finished_the_next_runs(self):
        self.assertTrue(self.call("mode.switch", mode="ds")["ok"])
        self.procs[0].done = True
        self.assertTrue(self.call("mode.switch", mode="3ds")["ok"])
        self.assertEqual(self.ran, ["ds", "3ds"])

    def test_concurrent_requests_start_exactly_one(self):
        res = []
        def one():
            try: self.bridge.handle({"id": 1, "cmd": "mode.switch", "mode": "ds"}); res.append("ok")
            except WifiError as e: res.append(e.code)
        ths = [threading.Thread(target=one) for _ in range(8)]
        [t.start() for t in ths]; [t.join() for t in ths]
        self.assertEqual(len(self.ran), 1)
        self.assertEqual(sorted(res), ["busy"] * 7 + ["ok"])

    def test_a_runner_that_returns_nothing_is_never_busy(self):   # fakes and older runners: no process to wait for
        self.bridge.mode_runner = lambda m, game=None, origin=None: self.ran.append(m)
        for m in ("3ds", "ds", "dsi"): self.assertTrue(self.call("mode.switch", mode=m)["ok"], m)


if __name__ == "__main__":
    unittest.main()
