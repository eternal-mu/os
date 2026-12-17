"""The sysbridge half of the older consoles (docs/classic-consoles.md): the four basic settings, classic.status / classic.bios, and mode.switch {mode:"retro", game}.
Dummy index entries and files only; no game names, no BIOS bytes beyond a patched table row."""
import hashlib, os, shutil, sys, tempfile, threading, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
for p in ("..", "../../sysbridge", "../guest", "."):
    sys.path.insert(0, os.path.join(HERE, p))
from backends import FakeWifi  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from store import Store  # noqa: E402
from test_sysbridge import Client  # noqa: E402
from games import consoles as C, index as X  # noqa: E402
import schema  # noqa: E402


def gid(n):
    return "%016x" % n


class Classic(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.storage = self.d + "/eternalos"
        os.makedirs(self.storage + "/games/classic")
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
        self.saved = {s: dict(v) for s, v in C.BIOS.items()}

    def tearDown(self):
        for s, v in self.saved.items():
            C.BIOS[s].clear(); C.BIOS[s].update(v)
        self.srv.shutdown(); self.srv.server_close(); shutil.rmtree(self.d)

    def call(self, cmd, **kw):
        return self.c.call(id=1, cmd=cmd, **kw)

    def add(self, n, system, title="G", ext="nes"):
        e = {"id": gid(n), "system": system, "path": "classic/g%d.%s" % (n, ext), "size": 10, "mtime_ns": 1, "title": title, "icon": None,
             "homebrew": False, "added": 100 + n, "played": 0, "needs_bios": C.needs_bios(system)}
        with open(os.path.join(self.storage, "games", e["path"]), "wb") as f:
            f.write(b"x")
        self.games[gid(n)] = e
        X.save(os.path.join(self.storage, "state", "games.json"), self.games)

    def real_bios(self, system="ps1"):
        data = bytes(range(256)) * 2048
        name = C.BIOS[system]["any"][0][0]
        C.BIOS[system]["any"] = [(name, len(data), hashlib.md5(data).hexdigest())]
        p = os.path.join(C.bios_dir(self.storage, system), name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").write(data)

    # ---- settings
    def test_the_four_settings_exist_with_their_defaults_and_ranges(self):
        r = self.call("settings.get", key="classic.screen.mode")["result"]
        self.assertEqual(r["value"], "fit")
        self.assertTrue(self.call("settings.set", key="classic.screen.mode", value="fill")["ok"])
        for bad in ("integer", "original"):
            self.assertFalse(self.call("settings.set", key="classic.screen.mode", value=bad)["ok"], bad)
        self.assertFalse(self.call("settings.get", key="classic.screen")["ok"])   # the old key is gone
        for k, default in (("classic.screen.integer", True), ("classic.smooth", False), ("classic.lcd", False), ("classic.resume", True)):
            self.assertEqual(self.call("settings.get", key=k)["result"]["value"], default, k)
            self.assertFalse(self.call("settings.set", key=k, value="x")["ok"], k)

    def test_the_page_is_a_sub_page_under_the_existing_tiles(self):
        for pages, host in ((schema.PAGES, "overlay"), (schema.DS_PAGES, "controls")):
            ids = [p["id"] for p in pages]
            self.assertIn("classic", ids)
            h = pages[ids.index(host)]
            self.assertEqual([r["arg"] for r in h["rows"] if r.get("cmd") == "@page"], ["classic"])
            cl = pages[ids.index("classic")]
            self.assertEqual([r.get("key") for r in cl["rows"] if r["kind"] == "setting"], ["classic.screen.mode", "classic.screen.integer", "classic.smooth", "classic.lcd", "classic.resume"])
            self.assertEqual(len(cl["rows"]), 7)
            labels = {r["key"]: schema.META[r["key"]]["label"] for r in cl["rows"] if r["kind"] == "setting"}
            self.assertEqual((labels["classic.screen.mode"], labels["classic.screen.integer"]), ("Screen", "Integer scale"))
            self.assertEqual([schema.CHOICE_LABELS[c] for c in schema.META["classic.screen.mode"]["choices"]], ["Fit", "Fill"])

    # ---- status
    def test_status_counts_games_per_console_and_names_consoles_missing_a_bios(self):
        self.add(1, "nes"); self.add(2, "nes", ext="nes"); self.add(3, "gba", ext="gba"); self.add(4, "ps1", ext="iso"); self.add(5, "ds")
        r = self.call("classic.status")["result"]
        self.assertEqual(r["found"], "NES 2, GBA 1, PlayStation 1")
        self.assertEqual(r["bios"], "PlayStation")
        self.assertEqual({c["system"]: c["games"] for c in r["consoles"] if c["games"]}, {"nes": 2, "gba": 1, "ps1": 1})
        self.assertEqual([c["system"] for c in r["consoles"]], list(C.SHOWN))
        self.assertNotIn("n64", [c["system"] for c in r["consoles"]])

    def test_status_with_no_games_or_all_bios_present(self):
        r = self.call("classic.status")["result"]
        self.assertEqual((r["found"], r["bios"]), ("No games yet", "None"))
        self.add(4, "ps1", ext="iso"); self.real_bios("ps1")
        self.assertEqual(self.call("classic.status")["result"]["bios"], "None")

    # ---- bios verb
    def test_classic_bios_lists_each_console_that_needs_one(self):
        self.add(1, "ps1", ext="iso"); self.add(2, "ps1", ext="iso"); self.add(3, "nes")
        r = self.call("classic.bios")["result"]
        by = {c["system"]: c for c in r["consoles"]}
        self.assertEqual(set(by), {"ps1", "saturn", "dc", "gba", "a78", "pokemini"})
        self.assertEqual({s: c["optional"] for s, c in by.items()}, {"ps1": False, "saturn": False, "dc": True, "gba": True, "a78": True, "pokemini": True})
        self.assertEqual((by["ps1"]["games"], by["ps1"]["present"], by["ps1"]["dir"]), (2, False, "system/bios/ps1"))
        self.assertEqual(by["dc"]["files"], ["dc_boot.bin", "dc_flash.bin"])
        self.assertEqual(r["missing"], ["ps1"])                      # only consoles that have games waiting
        self.real_bios("ps1")
        r = self.call("classic.bios")["result"]
        self.assertEqual((r["missing"], {c["system"]: c["present"] for c in r["consoles"]}["ps1"]), ([], True))

    def test_classic_bios_never_reveals_a_digest(self):
        self.real_bios("ps1")
        raw = str(self.call("classic.bios"))
        for spec in C.BIOS.values():
            for _, _, md5 in spec.get("any") or spec["all"]:
                if md5: self.assertNotIn(md5, raw)

    # ---- mode.switch retro
    def test_retro_game_switches_with_its_path_and_origin(self):
        self.add(1, "nes")
        r = self.call("mode.switch", mode="retro", game=gid(1), origin="3ds")
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.ran, [("retro", os.path.join(os.path.realpath(self.storage), "games/classic/g1.nes"), "3ds")])
        self.assertTrue(self.games and X.load(os.path.join(self.storage, "state", "games.json"))[gid(1)]["played"])

    def test_retro_never_becomes_the_stored_last_system(self):
        self.add(1, "nes")
        self.call("mode.switch", mode="retro", game=gid(1), origin="3ds")
        self.assertNotEqual(self.call("settings.get", key="session.mode")["result"]["value"], "retro")

    def test_retro_needs_a_game_and_it_must_be_a_classic_one(self):
        self.assertFalse(self.call("mode.switch", mode="retro")["ok"])
        self.add(1, "ds")
        self.assertFalse(self.call("mode.switch", mode="retro", game=gid(1))["ok"])
        for bad in ("zz", "../../etc", gid(99), 5):
            self.assertFalse(self.call("mode.switch", mode="retro", game=bad)["ok"], bad)
        self.assertEqual(self.ran, [])

    def test_a_classic_game_does_not_start_in_a_home_and_the_homes_do_not_start_it(self):
        self.add(1, "nes")
        self.assertFalse(self.call("mode.switch", mode="ds", game=gid(1))["ok"])
        self.assertFalse(self.call("mode.switch", mode="3ds", game=gid(1))["ok"])

    def test_missing_bios_refuses_with_a_plain_message_and_starts_nothing(self):
        self.add(1, "ps1", ext="iso")
        r = self.call("mode.switch", mode="retro", game=gid(1), origin="3ds")
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "bios_missing")
        self.assertEqual(r["message"], "This console needs its BIOS file. Add it with EternalOS Connect.")
        self.assertEqual(self.ran, [])
        self.real_bios("ps1")
        self.assertTrue(self.call("mode.switch", mode="retro", game=gid(1), origin="3ds")["ok"])

    def test_modes_list_still_has_only_the_homes(self):
        self.assertEqual(self.call("mode.current")["result"]["modes"], ["3ds", "ds", "dsi", "hb", "twilight"])


if __name__ == "__main__":
    unittest.main()


class OverlayHardcore(unittest.TestCase):
    """RetroArch's hardcore rules (libretro/RetroArch at the pinned commit: command.c load-state paths, runloop.c rewind / slow motion / frame advance,
    cheat_manager.c; fast forward stays allowed, saving a state stays allowed): the overlay shows what hardcore forbids as unavailable, "Off in hardcore"."""
    def rows(self, hardcore):
        import overlay
        b = Bridge(FakeWifi({}), store=Store(tempfile.mkdtemp() + "/s.json"), profile={"reserved_keys": ["f1", "f2", "f3"]})
        return {r["id"]: r for r in overlay.rows(b.schema(), hardcore=hardcore)}

    def test_nothing_is_blocked_when_hardcore_is_off(self):
        for r in self.rows(False).values():
            self.assertFalse(r.get("disabled"), r["id"])

    def test_load_state_and_cheats_are_unavailable_in_hardcore(self):
        rows = self.rows(True)
        for rid in ("state.load", "cheats"):
            self.assertEqual(rows[rid]["disabled"], "Off in hardcore", rid)

    def test_every_forbidden_action_is_listed_and_blocked_by_the_one_function(self):
        import overlay
        self.assertEqual(overlay.HARDCORE_BLOCKED, {"state.load", "cheats", "rewind", "slow.motion", "frame.advance"})
        for rid in overlay.HARDCORE_BLOCKED:
            self.assertEqual(overlay.blocked(rid, True), "Off in hardcore", rid)
            self.assertIsNone(overlay.blocked(rid, False), rid)

    def test_what_hardcore_allows_stays_available(self):
        rows = self.rows(True)
        for rid in ("resume", "state.save", "state.delete", "fast.forward", "screenshot", "home.return"):
            self.assertFalse(rows[rid].get("disabled"), rid)

    def test_the_rows_command_takes_the_hardcore_state_for_retro_only_when_signed_in_and_on(self):
        self.d = tempfile.mkdtemp()
        import ra as RA
        os.makedirs(self.d + "/ra")
        b = Bridge(FakeWifi({}), store=Store(self.d + "/st.json"), profile={"reserved_keys": ["f1", "f2"]}, ra=RA.Ra(directory=self.d + "/ra"))
        srv = make_server(self.d + "/s", b)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = Client(self.d + "/s")
            rows = lambda **kw: {r["id"]: r for r in c.call(id=1, cmd="overlay.rows", **kw)["result"]["rows"]}
            c.call(id=1, cmd="settings.set", key="ra.classic.hardcore", value=True)
            self.assertFalse(rows()["state.load"].get("disabled"))                          # the melonDS and Azahar overlays are not changed here
            self.assertFalse(rows(system="retro")["state.load"].get("disabled"))            # signed out: not hardcore
            open(self.d + "/ra/token.json", "w").write('{"user":"u","token":"t"}')
            self.assertEqual(rows(system="retro")["state.load"]["disabled"], "Off in hardcore")
            self.assertFalse(rows(system="ds")["state.load"].get("disabled"))
        finally:
            srv.shutdown(); srv.server_close(); shutil.rmtree(self.d)
