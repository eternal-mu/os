"""The suite's own logic, on the host backend and a scripted fake display (no VM, no device)."""
import json, os, sys, tempfile, time, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from tests.suite import core, cases  # noqa: E402,F401
from tests.suite.host import HostTarget  # noqa: E402
from PIL import Image  # noqa: E402


class FakeScreen(HostTarget):
    """Host + a scripted emulator: HOME/game state, a hook, two panels with a Wi-Fi pill and a battery icon, touch, buttons."""
    caps = HostTarget.caps | {"display", "input"}

    def boot(self):
        super().boot(); self.applet, self.frame, self.touch, self.boot_s = "home", 0, None, 12.0

    def emu(self):
        self.frame += 120
        return dict(applet=self.applet, title="home", frame=self.frame, fps=60.0, touch=self.touch,
                    suspended_title=self.applet == "home" and getattr(self, "was_game", False))

    def press(self, b, ms=150):
        if b == "a" and self.applet == "home": self.applet = "game"
        if b == "home": self.was_game = self.applet == "game"; self.applet = "home" if self.applet == "game" else "game"

    def tap(self, screen, x, y): self.touch = {"x": x, "y": y}

    def shot(self, screen):
        im = Image.new("RGB", (320, 240) if screen == "bottom" else (400, 240), (200, 200, 200) if screen == "top" else (90, 140, 90))
        px = im.load()
        for i in range(60): px[i + 10, 100 if screen == "top" else 50] = (i * 4, 10, 90)
        if screen == "top":
            linked = self.call("wifi.status")["linked"]; chg = self.call("power.status")["charging"]
            px[32, 5] = (30, 60, 255) if linked else (150, 150, 150)
            px[384, 8] = (255, 120, 20) if chg else (30, 60, 255)
            for x in range(140, 260): px[x, 3] = (0, 0, 0)               # clock glyphs
        return im

    def outputs(self): return ["DSI-1", "DSI-2"]


class SuiteTest(unittest.TestCase):
    def run_ids(self, tgt, *ids):
        try:
            return {r["id"]: r for r in core.run_all(tgt, ids=list(ids), log=lambda *_: None)}
        finally:
            tgt.shutdown()

    def test_host_sysbridge_tests_pass_and_missing_features_fail(self):
        r = self.run_ids(HostTarget(), "platform.sysbridge", "wifi.scan", "battery", "clock", "sensors", "leds", "boot")
        for ok in ("platform.sysbridge", "wifi.scan", "battery.level", "battery.charging", "clock.set_both_directions", "clock.time_zone"):
            self.assertEqual(r[ok]["status"], "pass", r[ok])
        for red in ("sensors.accelerometer", "sensors.gyroscope", "leds.notification", "leds.charging"):
            self.assertEqual(r[red]["status"], "fail"); self.assertIn("not built yet", r[red]["reason"])
        self.assertEqual(r["boot.home_both_panels"]["status"], "not run"); self.assertIn("no display", r["boot.home_both_panels"]["reason"])

    @mock.patch("time.sleep", lambda s: None)
    def test_nothing_is_skipped_into_a_pass(self):
        r = core.run_all(HostTarget(), log=lambda *_: None)
        self.assertEqual(len(r), len(core.TESTS))
        for row in r:
            self.assertIn(row["status"], ("pass", "fail", "not run"))
            if row["status"] != "pass":
                self.assertTrue(row["reason"], row["id"])
        self.assertEqual({x["id"] for x in r if x["status"] == "not run" and x["reason"].startswith("opt-in")}, {"soak.long"})

    @mock.patch("time.sleep", lambda s: None)
    def test_fake_display_flows(self):
        r = self.run_ids(FakeScreen(), "boot.", "game.launch", "game.frames", "game.fps", "wifi.status", "wifi.toggle", "battery.status",
                         "screens.", "power.home")
        bad = {k: v["reason"] for k, v in r.items() if v["status"] != "pass" and k not in ("game.input_changes_picture",)}
        self.assertEqual(bad, {})

    def test_results_files(self):
        rows = [dict(id="a.b", area="a", title="t", status="pass", seconds=1.0, reason="", metrics={}),
                dict(id="a.c", area="a", title="t", status="fail", seconds=2.0, reason="x | y", metrics={}),
                dict(id="a.d", area="a", title="t", status="not run", seconds=0.0, reason="no cam", metrics={})]
        d = tempfile.mkdtemp(); base = core.write_results("vm", rows, 3.0, d)
        j = json.load(open(base + ".json")); self.assertEqual(j["total"], "1 pass, 1 fail, 1 not run of 3")
        self.assertIn("| a.c | a | fail | 2.0 | x / y |", open(base + ".md").read())


if __name__ == "__main__":
    unittest.main()
