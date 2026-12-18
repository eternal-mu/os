"""The Other home across the rest of the system, on a device that has `other-home` and on one that does not (the RG DS):
the files check Connect shows (`firstboot.files`), the card's Start-in key, and the Games rows (a Other title is a tile in the Other Menu, never a row in
the DS family's Games lists). Synthetic folders only: no console file is read or needed."""
import json, os, sys, tempfile, unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
for p in ("sysbridge", "modes/common"):
    sys.path.insert(0, os.path.join(ROOT, p))
sys.path.insert(0, ROOT)
import firstboot as fb  # noqa: E402
import gameslist  # noqa: E402
import homes  # noqa: E402
from store import Store  # noqa: E402

DECK = os.path.join(ROOT, "devices", "deck", "device.json")
RGDS = os.path.join(ROOT, "devices", "rgds", "device.json")


def menu(mlc, region="US", data=True):
    """A Other Menu the way homes.other_menu looks for it: the title folder with code/app.xml (empty stand-ins), and its version data title."""
    m, v = homes.OTHER_REGIONS[region]
    for tid, xml in (("00050010" + m, True), ("00050010" + v, False)) if data else (("00050010" + m, True),):
        d = os.path.join(mlc, "sys", "title", tid[:8], tid[8:], "code")
        os.makedirs(d, exist_ok=True)
        os.makedirs(os.path.join(d, "..", "content"), exist_ok=True)
        if xml:
            open(os.path.join(d, "app.xml"), "w").write("x")


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="otherint-")
        self.root = self.t + "/system"
        os.makedirs(self.root)
        self.mlc = self.root + "/other/mlc01"

    def on(self, profile):
        p = patch.dict(os.environ, {"ETERNALOS_DEVICE_PROFILE": profile})
        p.start(); self.addCleanup(p.stop)

    def files(self): return fb.scan([self.root])

    def item(self, r): return next((i for i in r["items"] if i["id"] == "other.mlc"), None)


class ConnectFilesStep(Base):
    def test_a_device_with_the_home_asks_for_the_wii_u_system_files(self):
        self.on(DECK)
        i = self.item(self.files())
        self.assertEqual((i["mode"], i["required"], i["found"]), ("other", False, False))

    def test_the_step_turns_found_when_the_menu_and_its_version_data_are_there(self):
        self.on(DECK)
        menu(self.mlc, data=False)
        self.assertFalse(self.item(self.files())["found"])            # the menu without its version data title would stop with 157-9999
        menu(self.mlc)
        r = self.files()
        self.assertTrue(self.item(r)["found"])
        self.assertTrue(next(h for h in r["homes"] if h["id"] == "other")["enabled"])

    def test_the_rg_ds_has_no_such_step_even_with_the_files_on_the_card(self):
        self.on(RGDS)
        menu(self.mlc)
        r = self.files()
        self.assertIsNone(self.item(r))
        self.assertNotIn("other", [h["id"] for h in r["homes"]])
        self.assertNotIn("other", r["modes"])

    def test_the_wii_u_files_alone_never_make_setup_ready(self):
        self.on(DECK)
        menu(self.mlc)
        self.assertFalse(self.files()["ready"])                         # an optional home: setup still asks for a DS family home


class StartIn(Base):
    def make(self):
        self.store = Store(self.t + "/settings.json")
        return fb.FirstBoot(self.t + "/fb.json", self.store, roots=[self.root], nand=self.t + "/nand", on_zone=lambda z: None)

    def key(self, v):
        open(self.root + "/setup.json", "w").write(json.dumps(v))

    def test_start_in_wii_u_applies_once_the_home_is_on(self):
        self.on(DECK)
        self.key({"start_home": "other"})
        f = self.make()
        self.assertEqual(f.seed_start_home(), {"applied": False, "mode": "3ds"})   # the files are not there yet: the key waits
        menu(self.mlc)
        self.assertEqual(f.seed_start_home(), {"applied": True, "mode": "other"})
        self.assertEqual(f.seed_start_home()["applied"], False)                       # never applied twice

    def test_start_in_wii_u_is_ignored_on_the_rg_ds(self):
        self.on(RGDS)
        menu(self.mlc)
        self.key({"start_home": "other"})
        self.assertIsNone(self.make().card_start_home())


class GamesRows(Base):
    def setUp(self):
        super().setUp()
        self.st = self.t + "/storage"
        os.makedirs(self.st + "/games/other"); os.makedirs(self.st + "/games/ds")
        open(self.st + "/games/other/a.rpx", "wb").write(b"\x7fELF\x01\x02\x01\xca\xfe" + bytes(80))
        open(self.st + "/games/ds/b.nds", "wb").write(bytes(1 << 15))
        self.view = gameslist.GamesView(self.st, azahar=self.t + "/azahar")
        self.view.lib.sync(settle=0, install=False)

    def test_the_scan_indexes_a_wii_u_file_as_other(self):
        self.assertIn("other", {e["system"] for e in self.view.lib.games().values()})

    def test_no_games_row_offers_a_wii_u_title_to_a_ds_family_home(self):
        other_ids = [g for g, e in self.view.lib.games().items() if e["system"] == "other"]
        self.assertEqual(len(other_ids), 1)
        for systems in (["3ds", "ds", "dsi"], ["ds"], ["dsi"], ["3ds"]):
            self.assertNotIn("other", {g["system"] for g in self.view.list(systems)["games"]})
        with self.assertRaises(ValueError):
            gameslist.parse_systems(["other"])
        for mode in ("ds", "dsi", "3ds", "retro", "psp", "other"):
            with self.assertRaises(ValueError, msg=mode):
                self.view.launch_path(other_ids[0], mode)


if __name__ == "__main__":
    unittest.main()
