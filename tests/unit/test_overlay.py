"""Quick overlay rows from the schema (sysbridge/overlay.py, `overlay.rows`)."""
import os, sys, tempfile, threading, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
sys.path.insert(0, os.path.dirname(__file__))
import overlay  # noqa: E402
from backends import FakeWifi  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from store import Store  # noqa: E402
from test_sysbridge import Client  # noqa: E402


def schema(extra_keys=(), extra_actions=(), quick=("display.brightness", "audio.volume", "screen.swap")):
    keys = [{"key": "display.brightness", "type": "int", "min": 1, "max": 100, "label": "Brightness"},
            {"key": "audio.volume", "type": "int", "min": 0, "max": 100, "label": "Volume"},
            {"key": "screen.swap", "type": "bool", "label": "Swap screens"},
            {"key": "screen.top.mode", "type": "str", "label": "Top", "choices": ["original", "fill"]},
            {"key": "screen.bottom.mode", "type": "str", "label": "Bottom", "choices": ["original", "fill"]},
            {"key": "gfx.resolution", "type": "str", "label": "Res", "choices": ["auto", "1x"]}] + list(extra_keys)
    for k in keys:
        k["quick"] = k["key"] in quick or k.get("quick", False)
    acts = [{"id": "wifi.enable", "label": "Wi-Fi", "kind": "toggle", "quick": True},
            {"id": "power.sleep", "label": "Sleep", "kind": "action", "quick": True},
            {"id": "home.return", "label": "Return to HOME", "kind": "action", "quick": True}] + list(extra_actions)
    return {"keys": keys, "actions": acts, "choice_labels": {"original": "Original", "fill": "Fill", "auto": "Auto", "1x": "1x"}}


class Rows(unittest.TestCase):
    def ids(self, s):
        return [r["id"] for r in overlay.rows(s)]

    def test_approved_order(self):
        self.assertEqual(self.ids(schema()), ["resume", "state.save", "state.load", "state.delete", "cheats", "fast.forward", "screenshot", "display.brightness",
                                              "audio.volume", "screen.mode", "gfx.resolution", "screen.swap", "wifi.enable",
                                              "power.sleep", "home.return"])

    def test_states_and_cheats_rows(self):
        r = {x["id"]: x for x in overlay.rows(schema())}
        self.assertEqual((r["state.delete"]["kind"], r["state.delete"]["src"]), ("slots", "native"))
        self.assertEqual((r["cheats"]["kind"], r["cheats"]["src"]), ("cheats", "native"))
        self.assertNotIn("confirm", r["state.delete"])   # the model asks per slot, the row has no single question

    def test_not_quick_is_not_shown(self):
        ids = self.ids(schema(quick=("display.brightness",)))
        self.assertNotIn("audio.volume", ids)
        self.assertNotIn("screen.swap", ids)
        self.assertIn("screen.mode", ids)  # extra-quick: shown although the schema does not flag it

    def test_new_quick_key_appears_without_code(self):
        s = schema(extra_keys=[{"key": "audio.treble", "type": "int", "min": 0, "max": 10, "label": "Treble", "quick": True}])
        ids = self.ids(s)
        self.assertIn("audio.treble", ids)
        self.assertEqual(ids[-1], "home.return")
        self.assertLess(ids.index("audio.treble"), ids.index("wifi.enable"))

    def test_restart_flag_reaches_the_row(self):
        s = schema(extra_keys=[{"key": "online.ds", "type": "str", "label": "Online", "choices": ["off", "x"], "quick": True, "restart": True}])
        r = {x["id"]: x for x in overlay.rows(s)}
        self.assertTrue(r["online.ds"]["restart"])
        self.assertNotIn("restart", r["audio.volume"])

    def test_only_launch_time_settings_are_flagged(self):
        import schema as sch
        self.assertEqual(sorted(k for k, m in sch.META.items() if m.get("restart")), ["online.ds", "ra.enabled"])
        for k in ("online.ds", "ra.enabled"):
            self.assertIn("when the game starts", sch.META[k]["help"])

    def test_per_screen_brightness_replaces_single(self):
        s = schema(extra_keys=[{"key": "display.brightness.top", "type": "int", "min": 1, "max": 100, "label": "x", "quick": True},
                               {"key": "display.brightness.bottom", "type": "int", "min": 1, "max": 100, "label": "y", "quick": True}])
        r = overlay.rows(s)
        self.assertEqual([x["label"] for x in r if x["id"].startswith("display.brightness")], ["Upper brightness", "Lower brightness"])
        self.assertNotIn("display.brightness", [x["id"] for x in r])

    def test_row_shapes(self):
        r = {x["id"]: x for x in overlay.rows(schema())}
        self.assertEqual((r["display.brightness"]["kind"], r["display.brightness"]["min"], r["display.brightness"]["steps"]), ("slider", 1, 5))
        self.assertEqual(r["screen.mode"]["keys"], ["screen.top.mode", "screen.bottom.mode"])
        self.assertEqual([c["label"] for c in r["screen.mode"]["choices"]], ["Original", "Fill"])
        self.assertEqual(r["wifi.enable"]["read"], ["wifi.status", "enabled"])
        self.assertEqual(r["wifi.enable"]["arg"], "enabled")
        self.assertIn("confirm", r["home.return"])
        self.assertEqual(r["home.return"]["src"], "native")  # the overlay handles it; never a sysbridge command

    def test_volume_step_matches_the_hardware_keys(self):
        from buttons import Actions
        values = {"audio.volume": 52, "audio.mute": False}

        def call(req):
            key = req["key"]
            if req["cmd"] == "settings.get":
                return {"result": {"value": values[key]}}
            values[key] = req["value"]

        Actions(call, None, log=lambda _: None).run("volume_up")
        row = next(r for r in overlay.rows(schema()) if r["id"] == "audio.volume")
        self.assertEqual((row["max"] - row["min"]) // row["steps"], values["audio.volume"] - 52)

    def test_qt_overlays_pass_the_full_wrapped_text_to_the_painter(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[2]
        for frontend in ("melonds/eternalos/overlay_qt.cpp", "azahar/overlay/src/citra_qt/eternalos_overlay.cpp"):
            with self.subTest(frontend=frontend):
                src = (root / frontend).read_text()
                self.assertIn("Qt::AlignCenter | Qt::TextWordWrap", next(line for line in src.splitlines() if "m.ModalText()" in line))
                self.assertRegex(src, r"flags & Qt::TextWordWrap\s*\? t\s*:")

    def test_mute_is_not_a_row(self):
        s = schema(extra_keys=[{"key": "audio.mute", "type": "bool", "label": "Mute", "quick": True}])
        self.assertNotIn("audio.mute", self.ids(s))

    def test_no_full_settings_row(self):
        self.assertFalse([x for x in overlay.rows(schema()) if "settings" in x["id"] or "applet" in x["id"]])


class Wire(unittest.TestCase):
    def test_command_on_the_socket(self):
        d = tempfile.mkdtemp(); path = d + "/s.sock"
        srv = make_server(path, Bridge(FakeWifi({}), store=Store(d + "/st.json"), profile={"name": "t", "reserved_keys": ["f12"]}))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            res = Client(path).call(id=1, cmd="overlay.rows")["result"]
        finally:
            srv.shutdown(); srv.server_close()
        self.assertEqual(res["reserved_keys"], ["f12"])
        self.assertEqual(res["rows"][0]["id"], "resume")
        self.assertIn("audio.volume", [r["id"] for r in res["rows"]])



class Fixture(unittest.TestCase):
    def test_cpp_fixture_matches_sysbridge(self):
        """tests/azahar/overlay_rows.json (read by the C++ model test) is exactly what sysbridge returns; regenerate it if this fails."""
        import json
        b = Bridge(FakeWifi({}), profile={"name": "t", "reserved_keys": ["f12", "pad:guide"]})
        want = {"v": 1, "id": 1, "ok": True, "result": b.handle({"cmd": "overlay.rows"})}
        path = os.path.join(os.path.dirname(__file__), "..", "azahar", "overlay_rows.json")
        self.assertEqual(json.load(open(path)), want)


if __name__ == "__main__":
    unittest.main()
