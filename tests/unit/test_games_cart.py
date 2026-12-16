"""The sysbridge half of the EternalOS Games cart (gamescart/): games.list, games.icon and mode.switch {game}, over a real Bridge socket.
Synthetic homebrew only (tests/guest/mkcart.py); no game names."""
import os, shutil, sys, tempfile, threading, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
for p in ("..", "../../sysbridge", "../guest", "."):
    sys.path.insert(0, os.path.join(HERE, p))
import mkcart  # noqa: E402
from backends import FakeWifi  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from store import Store  # noqa: E402
from test_sysbridge import Client  # noqa: E402
from games import fmt, index as X  # noqa: E402
import gameslist  # noqa: E402


def gid(n):
    return "%016x" % n


class Cart(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.storage = self.d + "/eternalos"
        for s in ("3ds", "ds", "dsi"):
            os.makedirs("%s/games/%s" % (self.storage, s))
        os.makedirs(self.d + "/reports")
        self.ran = []
        self.games = {}
        self.bridge = Bridge(
            FakeWifi({}), store=Store(self.d + "/st.json"), mode_file=self.d + "/mode", applet_dir=self.d + "/ap",
            mode_runner=lambda m, game=None, origin=None: self.ran.append((m, game, origin)),
            files_probe=lambda: "x", report={"dir": self.d + "/reports", "units": [], "files": []},
            profile={"name": "t", "games": {"storage": self.storage, "azahar": self.d + "/az"}})
        self.srv = make_server(self.d + "/s", self.bridge)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.c = Client(self.d + "/s")

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); shutil.rmtree(self.d)

    def call(self, cmd, **kw):
        return self.c.call(id=1, cmd=cmd, **kw)

    def add(self, n, title, system="ds", homebrew=False, played=0, file=True, png=None):
        e = {"id": gid(n), "system": system, "path": "%s/g%d.nds" % (system, n), "size": 10, "mtime_ns": 1, "title": title, "icon": None,
             "homebrew": homebrew, "added": 100 + n, "played": played, "install": None}
        if png:
            e["icon"] = "games-icons/%s.png" % gid(n)
            X.write_atomic(os.path.join(self.storage, "state", e["icon"]), png)
        if file:
            p = os.path.join(self.storage, "games", e["path"])
            with open(p, "wb") as f: f.write(b"x")
        self.games[gid(n)] = e
        X.save(os.path.join(self.storage, "state", "games.json"), self.games)

    def titles(self, **kw):
        return [g["title"] for g in self.call("games.list", **kw)["result"]["games"]]

    def test_empty_card(self):
        r = self.call("games.list", systems=["ds"])["result"]
        self.assertEqual((r["total"], r["count"], r["games"]), (0, 0, []))

    def test_sort_recent_then_title_then_homebrew_section(self):
        self.add(1, "Zeta"); self.add(2, "alpha"); self.add(3, "Mid", played=50); self.add(4, "Newest", played=90)
        self.add(5, "hb b", homebrew=True); self.add(6, "hb a", homebrew=True, played=10)
        self.assertEqual(self.titles(systems=["ds"]), ["Newest", "Mid", "alpha", "Zeta", "hb a", "hb b"])

    def test_systems_filter_ds_cart_never_lists_dsi_or_3ds(self):
        self.add(1, "A", "ds"); self.add(2, "B", "dsi"); self.add(3, "C", "3ds")
        self.assertEqual(self.titles(systems=["ds"]), ["A"])
        self.assertEqual(sorted(self.titles(systems="ds,dsi")), ["A", "B"])
        for bad in ([], ["wii"], "", 5, ["ds", 3]):
            self.assertFalse(self.call("games.list", systems=bad)["ok"], bad)
        self.assertFalse(self.call("games.list")["ok"])

    def test_paging(self):
        for i in range(10):
            self.add(i + 1, "g%02d" % i)
        r = self.call("games.list", systems=["ds"], offset=0, limit=4)["result"]
        self.assertEqual((r["total"], r["offset"], r["count"]), (10, 0, 4))
        self.assertEqual(self.titles(systems=["ds"], offset=8, limit=4), ["g08", "g09"])
        self.assertEqual(self.titles(systems=["ds"], offset=20, limit=4), [])
        self.assertEqual(len(self.titles(systems=["ds"], limit=999)), 10)
        for bad in (dict(offset=-1), dict(limit=0), dict(limit="3"), dict(offset=True)):
            self.assertFalse(self.call("games.list", systems=["ds"], **bad)["ok"], bad)

    def test_a_reply_stops_short_of_the_mailbox_size(self):
        png = fmt.png(32, 32, bytes(range(256)) * 16)
        for i in range(30):
            self.add(i + 1, ("long title %d " % i) * 6, png=png)
        r = self.call("games.list", systems=["ds"], limit=40, icons=True)
        self.assertTrue(0 < r["result"]["count"] < 30)
        self.assertLess(len(__import__("json").dumps(r)), 8192 - 200)
        self.assertEqual(r["result"]["games"][0]["icon"][:4], "0000")
        self.assertLessEqual(max(len(g["title"]) for g in r["result"]["games"]), gameslist.TITLE_MAX)

    def test_icon_wire_form(self):
        flat = fmt.png(32, 32, bytes((0, 0xFF, 0, 0xFF)) * 1024)        # all green
        self.add(1, "G", png=flat)
        h = self.call("games.icon", game=gid(1))["result"]["icon"]
        self.assertEqual(len(h), 64 + 1024)
        self.assertEqual(h[4:8], "%04x" % (0x1F << 5))                   # palette 1 = green
        self.assertEqual(set(h[64:]), {"1"})
        self.add(2, "N")                                                  # no icon
        self.assertEqual(self.call("games.icon", game=gid(2))["result"]["icon"], "")
        for bad in ("zz", "../../etc", gid(99), 5, None):
            self.assertFalse(self.call("games.icon", game=bad)["ok"], bad)

    def test_icon_scales_3ds_and_quantizes_and_keeps_transparency(self):
        px = bytearray()
        for y in range(48):
            for x in range(48):
                px += bytes((x * 5, y * 5, (x + y) * 2, 0 if x < 12 else 255))     # a gradient, left quarter transparent
        h = gameslist.icon_hex(fmt.png(48, 48, bytes(px)))
        self.assertEqual(len(h), 1088)
        idx = [int(c, 16) for c in h[64:]]
        self.assertEqual(idx[0], 0)                                       # transparent corner
        self.assertTrue(all(i < 16 for i in idx) and idx[31] != 0)
        self.assertLessEqual(len(set(idx)), 16)
        self.assertIsNone(gameslist.icon_hex(b"not a png"))
        self.assertIsNone(gameslist.icon_hex(None))

    def test_mode_switch_with_a_game_id(self):
        self.add(1, "A", "ds", played=0); self.add(2, "B", "dsi")
        r = self.call("mode.switch", mode="ds", game=gid(1), origin="dscart")
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.ran, [("ds", os.path.realpath("%s/games/ds/g1.nds" % self.storage), "dscart")])
        self.assertGreater(X.load(os.path.join(self.storage, "state", "games.json"))[gid(1)]["played"], 0)   # stamped played
        self.assertTrue(self.call("mode.switch", mode="dsi", game=gid(2), origin="dsicart")["ok"])
        self.assertEqual(self.ran[-1][2], "dsicart")

    def test_a_game_for_a_home_that_is_off_is_refused_and_not_stamped(self):
        class Fb:  # homes.status of a card without the DS files
            def homes(self): return {"homes": [{"id": m, "enabled": m != "ds"} for m in ("3ds", "ds", "dsi")]}
        self.bridge.fb = Fb()
        self.add(1, "A", "ds"); self.add(2, "B", "dsi")
        r = self.call("mode.switch", mode="ds", game=gid(1), origin="dscart")
        self.assertEqual((r["ok"], r["error"]), (False, "home_off")); self.assertEqual(self.ran, [])
        self.assertEqual(X.load(os.path.join(self.storage, "state", "games.json"))[gid(1)]["played"], 0)
        self.assertTrue(self.call("mode.switch", mode="dsi", game=gid(2), origin="dsicart")["ok"])   # a home that is on still starts

    def test_mode_switch_refusals_start_nothing(self):
        self.add(1, "A", "ds"); self.add(2, "B", "dsi"); self.add(3, "C", "3ds"); self.add(4, "Gone", file=False)
        for kw in (dict(mode="ds", game=gid(2)),                          # a DSi game in DS mode
                   dict(mode="3ds", game=gid(1)),                         # no game id in 3DS mode
                   dict(mode="ds", game=gid(3)),                          # a 3DS game
                   dict(mode="ds", game=gid(4)),                          # the file is gone
                   dict(mode="ds", game=gid(77)), dict(mode="ds", game="../x"), dict(mode="ds", game=7)):
            self.assertFalse(self.call("mode.switch", **kw)["ok"], kw)
        self.assertEqual(self.ran, [])
        self.assertTrue(self.call("mode.switch", mode="ds")["ok"])        # no game: still the plain switch
        self.assertEqual(self.ran, [("ds", None, None)])

    def test_a_symlinked_path_cannot_leave_the_games_folder(self):
        self.add(1, "A", "ds", file=False)
        os.symlink("/etc/hosts", "%s/games/ds/g1.nds" % self.storage)
        self.assertFalse(self.call("mode.switch", mode="ds", game=gid(1))["ok"])
        self.assertEqual(self.ran, [])

    def test_real_homebrew_banner_end_to_end(self):
        from games.library import Library
        open("%s/games/ds/hello.nds" % self.storage, "wb").write(mkcart.nds("Ds Hello"))
        Library(self.storage, self.d + "/az", settle=0, log=lambda m: None).sync()
        g = self.call("games.list", systems=["ds"], icons=True)["result"]["games"]
        self.assertEqual([(x["title"], x["homebrew"]) for x in g], [("Ds Hello", True)])
        self.assertEqual(len(g[0]["icon"]), 1088)
        self.assertEqual(g[0]["icon"][4:8], "%04x" % 0x7C00)                # the test banner's flat blue, in the DS's own BGR555


class DsiTitle(unittest.TestCase):
    def test_title_id_matches_the_game_code_the_dsi_build_is_made_with(self):
        root = os.path.join(HERE, "..", "..")
        kv = dict(ln.split("#", 1)[0].split("=", 1) for ln in open(os.path.join(root, "settings-app", "titles.conf")) if "=" in ln.split("#", 1)[0])
        tid = kv["dsi_games_cart "].strip()
        self.assertEqual(tid, "00030004" + "DUGC".encode().hex().upper())
        self.assertIn("-g DUGC 00", open(os.path.join(root, "gamescart", "Makefile")).read())
        from ota import applets
        self.assertEqual(applets.load_range()[0], "00040000")            # the 3DS range is untouched by the extra key


if __name__ == "__main__":
    unittest.main()
