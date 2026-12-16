"""sysbridge `mode.switch {mode, game, origin}`: a forwarder tile on 3DS HOME names the game by its index id; sysbridge resolves it to the file on the card
(never a path from the caller) and starts `eternalos-mode <mode> --game FILE --origin 3ds`. Synthetic index only."""
import json, os, shutil, sys, tempfile, threading, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge")); sys.path.insert(0, os.path.join(HERE, "..", "..", "tools")); sys.path.insert(0, HERE)
from backends import FakeWifi  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from store import Store  # noqa: E402
from test_sysbridge import Client  # noqa: E402

DS, DSI, HB, INST, GONE = "a" * 16, "b" * 16, "c" * 16, "d" * 16, "e" * 16


class Switch(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp())   # /var -> /private/var on macOS: the code under test canonicalises
        self.storage = self.d + "/eternalos"
        for rel in ("games/ds/x.nds", "games/dsi/y.dsi", "games/3ds/h.3dsx", "games/ds/../ds/z.nds"):
            os.makedirs(os.path.dirname(os.path.normpath(self.storage + "/" + rel)), exist_ok=True)
        for rel in ("games/ds/x.nds", "games/dsi/y.dsi", "games/3ds/h.3dsx"):
            open(self.storage + "/" + rel, "wb").close()
        self.write_index({
            DS: {"id": DS, "system": "ds", "path": "ds/x.nds"}, DSI: {"id": DSI, "system": "dsi", "path": "dsi/y.dsi"},
            HB: {"id": HB, "system": "3ds", "path": "3ds/h.3dsx"}, INST: {"id": INST, "system": "3ds", "path": None, "install": {"state": "installed"}},
            GONE: {"id": GONE, "system": "ds", "path": "ds/missing.nds"},
            "f" * 16: {"id": "f" * 16, "system": "ds", "path": "../outside.nds"},
        })
        open(self.d + "/outside.nds", "wb").close()
        self.ran = []
        self.store = Store(self.d + "/st.json")
        self.srv = make_server(self.d + "/s", Bridge(FakeWifi({}), store=self.store, mode_file=self.d + "/mode", profile={"name": "t", "games": {"storage": self.storage, "azahar": self.d + "/azahar"}},
                                                      mode_runner=lambda m, game=None, origin=None: self.ran.append((m, game, origin))))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.c = Client(self.d + "/s")

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); shutil.rmtree(self.d)

    def write_index(self, games):
        os.makedirs(self.storage + "/state", exist_ok=True)
        json.dump({"schema": 1, "games": games}, open(self.storage + "/state/games.json", "w"))

    def call(self, **kw):
        return self.c.call(id=1, cmd="mode.switch", **kw)

    def test_a_game_id_starts_the_mode_with_that_file_and_the_origin(self):
        self.assertTrue(self.call(mode="ds", game=DS, origin="3ds")["ok"])
        self.assertEqual(self.ran, [("ds", self.storage + "/games/ds/x.nds", "3ds")])
        self.assertEqual(self.store.get("session.mode"), "ds")

    def test_dsi_mode_runs_ds_and_dsi_files_and_3ds_mode_runs_3dsx(self):
        self.assertTrue(self.call(mode="dsi", game=DSI, origin="3ds")["ok"])
        self.assertTrue(self.call(mode="dsi", game=DS, origin="3ds")["ok"])
        self.assertTrue(self.call(mode="3ds", game=HB, origin="3ds")["ok"])
        self.assertEqual([r[1] for r in self.ran], [self.storage + "/games/dsi/y.dsi", self.storage + "/games/ds/x.nds", self.storage + "/games/3ds/h.3dsx"])

    def test_refusals_start_nothing_and_change_no_mode(self):
        for kw in ({"mode": "ds", "game": "nothex" + "0" * 10}, {"mode": "ds", "game": "9" * 16}, {"mode": "ds", "game": INST}, {"mode": "ds", "game": GONE},
                   {"mode": "ds", "game": "f" * 16}, {"mode": "ds", "game": DSI}, {"mode": "ds", "game": HB}, {"mode": "3ds", "game": DS}, {"mode": "dsi", "game": HB},
                   {"mode": "ds", "game": "../../etc/passwd"}, {"mode": "ds", "game": 5}):
            r = self.call(origin="3ds", **kw)
            self.assertFalse(r["ok"], kw); self.assertEqual(r["error"], "bad_value", kw)
        self.assertEqual(self.ran, [])
        self.assertEqual(self.store.get("session.mode"), "3ds")   # the default: untouched

    def test_no_index_or_a_corrupt_one_refuses(self):
        os.unlink(self.storage + "/state/games.json")
        self.assertFalse(self.call(mode="ds", game=DS)["ok"])
        open(self.storage + "/state/games.json", "w").write("{")
        self.assertFalse(self.call(mode="ds", game=DS)["ok"])
        self.assertEqual(self.ran, [])

    def test_without_a_game_nothing_changes(self):
        self.assertTrue(self.call(mode="ds")["ok"])
        self.assertEqual(self.ran, [("ds", None, None)])


if __name__ == "__main__":
    unittest.main()
