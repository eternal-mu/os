"""STORAGE (0x22): the read-only storage breakdown Connect's Storage page shows. Sizes only; the largest list names games, saves, music,
themes and screenshots (what Connect's own panels already list), never a system file or a crash report. Written before usbbridge/storage.py (TDD)."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from usbbridge.files import FileService  # noqa: E402
from usbbridge.service import Bridge  # noqa: E402
from usbbridge.storage import StorageReport, CATEGORIES  # noqa: E402
from usbbridge.wire import CMD, ERR, ProtocolError  # noqa: E402


def card(total, free):
    """A stand-in for os.statvfs: the card's own count, so the sums do not depend on the test machine's disk."""
    return lambda path: type("V", (), {"f_frsize": 1, "f_blocks": total, "f_bavail": free, "f_bfree": free})()


def mk(base, rel, size):
    p = os.path.join(base, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.truncate(size)


class Storage(unittest.TestCase):
    def setUp(self):
        self.vol = tempfile.mkdtemp(prefix="eternalos-vol-")
        self.addCleanup(shutil.rmtree, self.vol, True)
        v = self.vol
        mk(v, "games/3ds/Big Quest.3ds", 5000)
        mk(v, "games/3ds/Small.3dsx", 100)
        mk(v, "games/ds/Puzzle.nds", 700)
        mk(v, "games/dsi/Ware.dsi", 300)
        mk(v, "games/Loose.nds", 50)            # no system folder: the extension says DS
        mk(v, "games/readme.txt", 9)            # not a game: counts as other, never as a game
        mk(v, "saves/Big Quest/main.sav", 400)
        mk(v, "saves/Puzzle/a.sav", 60)
        mk(v, "states/Puzzle/slot1.state", 2000)
        mk(v, "system/3ds/sysdata/aes_keys.txt", 128)
        mk(v, "system/3ds/firmware/home.cia", 3000)
        mk(v, "system/ds/bios9.bin", 4096)
        mk(v, "system/setup.json", 40)
        mk(v, "music/Tone.mp3", 800)
        mk(v, "themes/sakura-night/body_LZ.bin", 900)
        mk(v, "screenshots/Puzzle - 1.png", 250)
        mk(v, "reports/KR-CWDV-YPTA.json", 30)
        mk(v, "transfer/leftover.bin", 11)       # not a user category: other
        self.roots = {n: os.path.join(v, n) for n in ("games", "saves", "states", "system", "music", "screenshots", "reports")}
        self.themes = os.path.join(v, "themes")

    def report(self, **kw):
        return StorageReport(self.vol, self.roots, themes_dir=self.themes, statvfs=card(1_000_000, 900_000), **kw).report()

    def cat(self, r, id):
        return next(c for c in r["categories"] if c["id"] == id)

    def test_every_category_is_there_in_order_and_sizes_add_up(self):
        r = self.report()
        self.assertEqual([c["id"] for c in r["categories"]], CATEGORIES)
        self.assertEqual(self.cat(r, "games_3ds"), {"id": "games_3ds", "bytes": 5100, "files": 2})
        self.assertEqual(self.cat(r, "games_ds")["bytes"], 750)       # Puzzle.nds + Loose.nds
        self.assertEqual(self.cat(r, "games_dsi")["bytes"], 300)
        self.assertEqual(self.cat(r, "saves")["bytes"], 460)
        self.assertEqual(self.cat(r, "states")["bytes"], 2000)
        self.assertEqual(self.cat(r, "system")["bytes"], 128 + 3000 + 4096 + 40)
        self.assertEqual(self.cat(r, "music")["bytes"], 800)
        self.assertEqual(self.cat(r, "themes")["bytes"], 900)
        self.assertEqual(self.cat(r, "screenshots")["bytes"], 250)
        self.assertEqual(self.cat(r, "reports")["bytes"], 30)
        self.assertEqual(self.cat(r, "other")["bytes"], r["used"] - (sum(c["bytes"] for c in r["categories"]) - self.cat(r, "other")["bytes"]))
        self.assertGreaterEqual(self.cat(r, "other")["bytes"], 9 + 11)  # readme.txt and transfer/ at least; the rest of the card's count is "other" too
        self.assertEqual((r["total"], r["free"], r["used"]), (1_000_000, 900_000, 100_000))
        self.assertEqual(sum(c["bytes"] for c in r["categories"]) + r["free"], r["total"])
        self.assertTrue(r["ready"] and not r["partial"])

    def test_largest_is_sorted_capped_and_names_only_what_connect_already_lists(self):
        r = self.report(top=5)
        self.assertEqual([(i["category"], i["name"], i["bytes"]) for i in r["largest"]],
                         [("games_3ds", "Big Quest.3ds", 5000), ("system", "ds", 4096), ("system", "3ds", 3128),
                          ("states", "Puzzle", 2000), ("themes", "sakura-night", 900)])
        blob = json.dumps(self.report(top=30))
        for private in ("aes_keys", "home.cia", "bios9", "setup.json", "KR-CWDV", "leftover", "readme"):
            self.assertNotIn(private, blob)

    def test_system_files_appear_only_as_their_home_folder_and_reports_not_at_all(self):
        r = self.report(top=20)
        system = [i for i in r["largest"] if i["category"] == "system"]
        self.assertEqual(sorted((i["name"], i["bytes"]) for i in system), [("3ds", 3128), ("ds", 4096)])
        self.assertFalse([i for i in r["largest"] if i["category"] in ("reports", "other")])

    def test_items_for_each_panel(self):
        r = self.report(top=30)
        got = {(i["category"], i["name"]): i["bytes"] for i in r["largest"]}
        self.assertEqual(got[("games_3ds", "Big Quest.3ds")], 5000)
        self.assertEqual(got[("saves", "Big Quest")], 400)             # a save folder is one item, named after the game
        self.assertEqual(got[("states", "Puzzle")], 2000)
        self.assertEqual(got[("music", "Tone.mp3")], 800)
        self.assertEqual(got[("themes", "sakura-night")], 900)
        self.assertEqual(got[("screenshots", "Puzzle - 1.png")], 250)

    def test_a_root_inside_another_is_counted_once(self):
        v = self.vol
        mk(v, "roms/Example.3ds", 1000)
        mk(v, "roms/sdmc/Save/data.bin", 77)
        roots = {"games": os.path.join(v, "roms"), "saves": os.path.join(v, "roms", "sdmc")}
        r = StorageReport(v, roots, statvfs=card(10**6, 5 * 10**5)).report()
        self.assertEqual(self.cat(r, "games_3ds")["bytes"], 1000)
        self.assertEqual(self.cat(r, "saves")["bytes"], 77)

    def test_symlinks_are_not_followed_and_missing_roots_count_zero(self):
        os.symlink("/etc", os.path.join(self.vol, "music", "etc-link"))
        os.symlink(os.path.join(self.vol, "games"), os.path.join(self.vol, "saves", "loop"))
        r = self.report()
        self.assertEqual(self.cat(r, "music")["bytes"], 800)
        self.assertEqual(self.cat(r, "saves")["bytes"], 460)
        r = StorageReport(self.vol, {"games": os.path.join(self.vol, "nope")}, statvfs=card(10**6, 5 * 10**5)).report()
        self.assertEqual(self.cat(r, "games_3ds")["bytes"], 0)

    def test_sizes_above_the_cards_own_count_raise_used_never_go_negative(self):
        r = StorageReport(self.vol, self.roots, themes_dir=self.themes, statvfs=card(1_000_000, 999_990)).report()
        self.assertEqual(self.cat(r, "other")["bytes"], 0)
        self.assertGreater(r["used"], 10)
        self.assertEqual(sum(c["bytes"] for c in r["categories"]), r["used"])

    def test_a_missing_volume_is_not_ready_never_a_crash(self):
        r = StorageReport(os.path.join(self.vol, "gone"), self.roots).report()
        self.assertFalse(r["ready"])
        self.assertEqual(r["reason"], "no_storage")

    def test_a_scan_that_takes_too_long_stops_and_says_partial(self):
        r = StorageReport(self.vol, self.roots, themes_dir=self.themes, statvfs=card(10**6, 10**6 - 10), max_entries=3).report()
        self.assertTrue(r["partial"])
        t = time.monotonic()
        r = StorageReport(self.vol, self.roots, themes_dir=self.themes, statvfs=card(10**6, 10**6 - 10), deadline=-1).report()
        self.assertTrue(r["partial"])
        self.assertLess(time.monotonic() - t, 2)

    def test_the_verb_is_read_only_json_and_checks_its_request(self):
        b = Bridge(FileService({n: {"path": p} for n, p in self.roots.items()}), lambda: {}, storage=StorageReport(self.vol, self.roots, themes_dir=self.themes, statvfs=card(10**6, 5 * 10**5)))
        out = json.loads(b.handle(CMD["STORAGE"], b"{}"))
        self.assertEqual([c["id"] for c in out["categories"]], CATEGORIES)
        self.assertLessEqual(len(json.loads(b.handle(CMD["STORAGE"], b'{"top": 2}'))["largest"]), 2)
        for bad in (b'{"top": 0}', b'{"top": 99}', b'{"top": "x"}', b"[]"):
            with self.assertRaises(ProtocolError) as e:
                b.handle(CMD["STORAGE"], bad)
            self.assertEqual(e.exception.code, ERR["BAD_REQUEST"])
        self.assertTrue(json.loads(b.handle(CMD["INFO"], b""))["storage"])
        none = Bridge(FileService({}), lambda: {})
        with self.assertRaises(ProtocolError) as e:
            none.handle(CMD["STORAGE"], b"{}")
        self.assertEqual(e.exception.code, ERR["UNSUPPORTED"])
        self.assertFalse(json.loads(none.handle(CMD["INFO"], b""))["storage"])


class Wiring(unittest.TestCase):
    def test_the_bridge_profile_gives_the_volume_the_roots_and_the_theme_library(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "usbbridge"))
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
        from usbbridge import usbd  # noqa: E402
        with tempfile.TemporaryDirectory() as v:
            mk(v, "games/3ds/A.3ds", 10)
            mk(v, "themes/t/body_LZ.bin", 5)
            profile = {"usb_bridge": {"roots": {"games": {"path": v + "/games"}, "transfer": {"path": v + "/transfer"}}}, "themes": {"library_dir": v + "/themes"}}
            rep = usbd.storage_from_profile(profile)
            self.assertEqual(rep.volume, os.path.realpath(v))
            self.assertNotIn("transfer", rep.paths)
            self.assertEqual(rep.paths["themes"], os.path.realpath(v + "/themes"))


if __name__ == "__main__":
    unittest.main()
