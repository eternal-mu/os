"""PSP game tiles in the XMB (modes/common/psptiles.py): the PBP and PARAM.SFO written per PSP title, and the rules for a folder that also holds the
user's own homebrew and saves.   python3 -m unittest modes.tests.test_psptiles"""
import json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "common"))
import psptiles as pt  # noqa: E402

PNG = pt.PNG + b"icon-bytes"


def tree(root):
    out = {}
    for r, ds, fs in os.walk(root):
        for n in ds + fs:
            p = os.path.join(r, n)
            out[os.path.relpath(p, root)] = None if os.path.isdir(p) else open(p, "rb").read()
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.root = os.path.realpath(self.t.name)
        self.storage = os.path.join(self.root, "card")
        self.ms = os.path.join(self.root, "data", "memstick")
        self.gd = os.path.join(self.ms, "PSP", "GAME")
        self.logs = []

    def game_file(self, rel, data=b"x"):
        p = os.path.join(self.storage, "games", *rel.split("/")); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f: f.write(data)

    def entry(self, gid, title="Homebrew One", rel=None, system="psp", icon=None):
        rel = rel or f"PSP/{title}.iso"
        if system == "psp" and rel: self.game_file(rel)
        return {"id": gid, "system": system, "path": rel, "title": title, "icon": icon}

    def index(self, *entries):
        return {e["id"]: e for e in entries}

    def sync(self, games):
        return pt.sync(self.ms, self.storage, games, log=self.logs.append)

    def tile(self, gid): return os.path.join(self.gd, "EOS" + gid)


A, B, C = "0123456789abcdef", "fedcba9876543210", "1111222233334444"


class Formats(unittest.TestCase):
    def test_sfo_has_every_key_the_xmb_wants(self):
        s = pt.parse_sfo(pt.tile_sfo(A, "Cube Demo"))
        self.assertEqual(s["BOOTABLE"], 1); self.assertEqual(s["CATEGORY"], "MG"); self.assertEqual(s["TITLE"], "Cube Demo")
        self.assertEqual(s["DISC_VERSION"], "1.00"); self.assertEqual(s["REGION"], 32768)         # the two the XMB refused a tile without
        self.assertEqual(s["PSP_SYSTEM_VER"], "1.00"); self.assertEqual(s["PARENTAL_LEVEL"], 1)
        self.assertRegex(s["DISC_ID"], r"^EOSG\d{5}$")

    def test_sfo_keys_are_sorted_as_the_format_requires(self):
        b = pt.tile_sfo(A, "x"); ks, ds, n = int.from_bytes(b[8:12], "little"), int.from_bytes(b[12:16], "little"), int.from_bytes(b[16:20], "little")
        names = [k.decode() for k in b[ks:ds].split(b"\0") if k]
        self.assertEqual(names, sorted(names)); self.assertEqual(len(names), n)

    def test_pbp_layout(self):
        s = pt.tile_sfo(A, "Cube"); b = pt.pbp(s, PNG)
        self.assertEqual(b[:4], b"\0PBP")
        sec = pt.pbp_sections(b)
        self.assertEqual(sec["sfo"], s); self.assertEqual(sec["icon"], PNG); self.assertTrue(sec["data"])
        offs = [int.from_bytes(b[8 + 4 * i:12 + 4 * i], "little") for i in range(8)]
        self.assertEqual(offs, sorted(offs)); self.assertLessEqual(offs[-1], len(b))

    def test_pbp_without_icon(self):
        self.assertEqual(pt.pbp_sections(pt.pbp(pt.tile_sfo(A, "x")))["icon"], b"")

    def test_title_is_cleaned_and_bounded(self):
        self.assertEqual(pt.clean_title("  Ok\n\ttitle\x07 ", "f"), "Oktitle")
        self.assertEqual(pt.clean_title("", "fallback"), "fallback"); self.assertEqual(pt.clean_title(None, "fb"), "fb")
        self.assertLessEqual(len(pt.clean_title("é" * 200, "f").encode()), pt.MAX_TITLE)

    def test_disc_ids_differ_between_games(self):
        self.assertNotEqual(pt.disc_id(A), pt.disc_id(B))


class Writing(Base):
    def test_one_directory_per_psp_title_with_pbp_and_marker(self):
        r = self.sync(self.index(self.entry(A, "Cube Demo"), self.entry(B, "Other")))
        self.assertEqual(sorted(r["added"]), sorted([A, B]))
        for gid, title in ((A, "Cube Demo"), (B, "Other")):
            d = self.tile(gid)
            sec = pt.pbp_sections(open(os.path.join(d, "EBOOT.PBP"), "rb").read())
            self.assertEqual(pt.parse_sfo(sec["sfo"])["TITLE"], title)
            self.assertEqual(json.load(open(os.path.join(d, pt.MARKER)))["id"], gid)

    def test_marker_names_the_game_by_its_path_under_games(self):
        self.sync(self.index(self.entry(A, "Cube", rel="PSP/sub/cube.iso")))
        self.assertEqual(json.load(open(os.path.join(self.tile(A), pt.MARKER)))["path"], "PSP/sub/cube.iso")

    def test_other_systems_are_not_tiles(self):
        r = self.sync(self.index(self.entry(A, "Cube"), self.entry(B, "Marble", rel="ds/m.nds", system="ds")))
        self.assertEqual(r["added"], [A]); self.assertFalse(os.path.exists(self.tile(B)))

    def test_entries_without_a_file_or_with_a_bad_id_are_skipped(self):
        e = self.entry(B, "Gone"); os.remove(os.path.join(self.storage, "games", "PSP", "Gone.iso"))
        r = self.sync(self.index(self.entry(A, "Cube"), e, {"id": "zz", "system": "psp", "path": "PSP/a.iso", "title": "x"},
                                 {"id": C, "system": "psp", "path": None, "title": "No file"}))
        self.assertEqual(r["added"], [A])

    def test_paths_that_leave_the_games_folder_are_skipped(self):
        self.game_file("PSP/ok.iso"); open(os.path.join(self.storage, "secret.iso"), "wb").write(b"s")
        for i, rel in enumerate(("../secret.iso", "/etc/passwd", "PSP/../../secret.iso", "PSP//ok.iso", "PSP\\ok.iso", "", 'PSP/a"b.iso', "PSP/a\nb.iso", "PSP/" + "x" * 600)):
            gid = "%016x" % (i + 1)
            self.assertEqual(self.sync({gid: {"id": gid, "system": "psp", "path": rel, "title": "t"}})["added"], [], rel)
        self.assertFalse(os.path.exists(self.gd) and os.listdir(self.gd))

    def test_a_title_with_non_ascii_characters_is_kept_and_the_marker_stays_plain_utf8(self):
        self.sync(self.index(self.entry(A, "Café Ünï", rel="PSP/Café.iso")))
        raw = open(os.path.join(self.tile(A), pt.MARKER), "rb").read()
        self.assertIn("Café.iso".encode(), raw); self.assertNotIn(b"\\u", raw)

    def test_a_symlinked_game_file_is_skipped(self):
        os.makedirs(os.path.join(self.storage, "games", "PSP")); real = os.path.join(self.root, "real.iso"); open(real, "wb").write(b"x")
        os.symlink(real, os.path.join(self.storage, "games", "PSP", "l.iso"))
        self.assertEqual(self.sync({A: {"id": A, "system": "psp", "path": "PSP/l.iso", "title": "t"}})["added"], [])

    def test_the_index_icon_becomes_icon0(self):
        os.makedirs(os.path.join(self.storage, "state", "games-icons")); open(os.path.join(self.storage, "state", "games-icons", A + ".png"), "wb").write(PNG)
        self.sync(self.index(self.entry(A, "Cube", icon=f"games-icons/{A}.png")))
        self.assertEqual(pt.pbp_sections(open(os.path.join(self.tile(A), "EBOOT.PBP"), "rb").read())["icon"], PNG)

    def test_a_missing_or_odd_icon_means_no_icon_not_a_failure(self):
        d = os.path.join(self.storage, "state", "games-icons"); os.makedirs(d)
        open(os.path.join(d, B + ".png"), "wb").write(b"not a png")
        open(os.path.join(d, C + ".png"), "wb").write(pt.PNG + b"x" * (pt.MAX_ICON + 1))
        for gid, ic in ((A, f"games-icons/{A}.png"), (B, f"games-icons/{B}.png"), (C, f"games-icons/{C}.png"), ("0000000000000001", "../x.png")):
            self.sync(self.index(self.entry(gid, "T" + gid[-1], icon=ic)))
            self.assertEqual(pt.pbp_sections(open(os.path.join(self.tile(gid), "EBOOT.PBP"), "rb").read())["icon"], b"", ic)

    def test_a_second_sync_writes_nothing(self):
        g = self.index(self.entry(A, "Cube")); self.sync(g)
        before = {p: os.stat(os.path.join(self.gd, p)).st_mtime_ns for p in tree(self.gd) if os.path.isfile(os.path.join(self.gd, p))}
        r = self.sync(g)
        self.assertEqual((r["added"], r["updated"], r["removed"]), ([], [], []))
        self.assertEqual(before, {p: os.stat(os.path.join(self.gd, p)).st_mtime_ns for p in before})

    def test_a_changed_title_updates_in_place(self):
        self.sync(self.index(self.entry(A, "Old", rel="PSP/g.iso")))
        r = self.sync(self.index(self.entry(A, "New", rel="PSP/g.iso")))
        self.assertEqual(r["updated"], [A])
        self.assertEqual(pt.parse_sfo(pt.pbp_sections(open(os.path.join(self.tile(A), "EBOOT.PBP"), "rb").read())["sfo"])["TITLE"], "New")

    def test_no_temp_files_are_left(self):
        self.sync(self.index(self.entry(A, "Cube")))
        self.assertEqual(sorted(os.listdir(self.tile(A))), sorted(["EBOOT.PBP", pt.MARKER]))


class Pruning(Base):
    def test_a_game_gone_from_the_index_loses_its_tile_and_only_its_tile(self):
        self.sync(self.index(self.entry(A, "One"), self.entry(B, "Two")))
        r = self.sync(self.index(self.entry(A, "One")))
        self.assertEqual(r["removed"], [B]); self.assertFalse(os.path.exists(self.tile(B))); self.assertTrue(os.path.isdir(self.tile(A)))

    def test_the_last_psp_game_going_prunes_when_the_index_has_other_games(self):
        self.sync(self.index(self.entry(A, "One")))
        r = self.sync(self.index(self.entry(B, "Marble", rel="ds/m.nds", system="ds")))
        self.assertEqual(r["removed"], [A]); self.assertEqual(os.listdir(self.gd), [])

    def test_the_users_own_homebrew_and_saves_are_never_touched(self):
        mine = os.path.join(self.gd, "MYHOMEBREW"); os.makedirs(mine); open(os.path.join(mine, "EBOOT.PBP"), "wb").write(b"mine")
        sv = os.path.join(self.ms, "PSP", "SAVEDATA", "ULUS10000DATA00"); os.makedirs(sv); open(os.path.join(sv, "DATA.BIN"), "wb").write(b"save")
        self.sync(self.index(self.entry(A, "One"))); self.sync(self.index(self.entry(B, "Marble", rel="ds/m.nds", system="ds"))); self.sync(self.index(self.entry(A, "One")))
        self.assertEqual(open(os.path.join(mine, "EBOOT.PBP"), "rb").read(), b"mine")
        self.assertEqual(open(os.path.join(sv, "DATA.BIN"), "rb").read(), b"save")

    def test_a_directory_named_like_ours_but_without_the_marker_is_left_alone(self):
        d = self.tile(A); os.makedirs(d); open(os.path.join(d, "EBOOT.PBP"), "wb").write(b"theirs")
        r = self.sync(self.index(self.entry(A, "One")))
        self.assertEqual(r["skipped"], [A]); self.assertEqual(open(os.path.join(d, "EBOOT.PBP"), "rb").read(), b"theirs")
        self.sync(self.index(self.entry(B, "Two")))
        self.assertEqual(open(os.path.join(d, "EBOOT.PBP"), "rb").read(), b"theirs")

    def test_a_marker_in_a_directory_with_another_name_is_not_ours(self):
        d = os.path.join(self.gd, "MYGAME"); os.makedirs(d); open(os.path.join(d, pt.MARKER), "w").write(json.dumps({"id": A})); open(os.path.join(d, "EBOOT.PBP"), "wb").write(b"x")
        d2 = self.tile(A); os.makedirs(d2); open(os.path.join(d2, pt.MARKER), "w").write(json.dumps({"id": B})); open(os.path.join(d2, "EBOOT.PBP"), "wb").write(b"y")
        self.sync(self.index(self.entry(C, "Other")))
        self.assertTrue(os.path.exists(os.path.join(d, "EBOOT.PBP"))); self.assertTrue(os.path.exists(os.path.join(d2, "EBOOT.PBP")))

    def test_pruning_keeps_a_directory_that_holds_other_files(self):
        self.sync(self.index(self.entry(A, "One")))
        open(os.path.join(self.tile(A), "mine.txt"), "w").write("keep")
        self.sync(self.index(self.entry(B, "Two")))
        self.assertEqual(os.listdir(self.tile(A)), ["mine.txt"])

    def test_a_symlinked_tile_directory_is_not_followed(self):
        other = os.path.join(self.root, "elsewhere"); os.makedirs(other); open(os.path.join(other, "keep"), "w").write("k")
        os.makedirs(self.gd); os.symlink(other, self.tile(A))
        self.sync(self.index(self.entry(B, "Two")))
        self.assertTrue(os.path.exists(os.path.join(other, "keep"))); self.assertTrue(os.path.islink(self.tile(A)))

    def test_saves_survive_a_tile_being_pruned_and_written_again(self):
        sv = os.path.join(self.ms, "PSP", "SAVEDATA", "EOSG00001DATA"); os.makedirs(sv); open(os.path.join(sv, "DATA.BIN"), "wb").write(b"save")
        self.sync(self.index(self.entry(A, "One"))); self.sync(self.index(self.entry(B, "Two"))); self.sync(self.index(self.entry(A, "One")))
        self.assertEqual(open(os.path.join(sv, "DATA.BIN"), "rb").read(), b"save")


class LoadIndex(Base):
    def put(self, text):
        os.makedirs(os.path.join(self.storage, "state"), exist_ok=True)
        with open(os.path.join(self.storage, "state", "games.json"), "w") as f: f.write(text)

    def test_reads_the_games_of_a_schema_1_index(self):
        self.put(json.dumps({"schema": 1, "games": {A: {"id": A, "system": "psp"}}}))
        self.assertEqual(list(pt.load_index(self.storage)), [A])

    def test_missing_corrupt_or_foreign_means_empty(self):
        self.assertEqual(pt.load_index(self.storage), {})
        for t in ("", "{", "[]", json.dumps({"schema": 2, "games": {A: {}}}), json.dumps({"schema": 1, "games": []}), json.dumps({"schema": 1}), "\x00\xff"):
            self.put(t); self.assertEqual(pt.load_index(self.storage), {}, t)

    def test_entries_whose_id_does_not_match_their_key_are_dropped(self):
        self.put(json.dumps({"schema": 1, "games": {A: {"id": B, "system": "psp"}, B: {"id": B, "system": "psp"}, C: 5}}))
        self.assertEqual(list(pt.load_index(self.storage)), [B])


class SafeNoOps(Base):
    def setUp(self):
        super().setUp()
        self.sync(self.index(self.entry(A, "One"), self.entry(B, "Two"))); self.before = tree(self.ms)

    def test_an_empty_index_changes_nothing(self):
        self.assertEqual(self.sync({})["noop"], "no index"); self.assertEqual(tree(self.ms), self.before)

    def test_a_malformed_index_changes_nothing(self):
        for bad in (None, [], "x", 5):
            self.assertEqual(self.sync(bad)["noop"], "no index"); self.assertEqual(tree(self.ms), self.before)

    def test_an_index_of_junk_entries_with_no_psp_game_is_not_mistaken_for_a_bad_one(self):
        # a non-empty dict is a real index: no PSP game in it means the tiles go (documented); junk values are skipped, not crashed on
        r = self.sync({"x": 5, "y": None, "z": {"system": "psp"}})
        self.assertEqual(sorted(r["removed"]), sorted([A, B]))

    def test_a_memstick_path_that_is_a_link_is_refused(self):
        link = os.path.join(self.root, "link"); os.symlink(os.path.join(self.root, "data", "memstick"), link)
        r = pt.sync(link, self.storage, self.index(self.entry(C, "Three")), log=self.logs.append)
        self.assertEqual(r["noop"], "unsafe folder"); self.assertFalse(os.path.exists(self.tile(C)))

    def test_psp_game_is_a_plain_file_where_a_directory_should_be(self):
        ms = os.path.join(self.root, "ms2"); os.makedirs(os.path.join(ms, "PSP")); open(os.path.join(ms, "PSP", "GAME"), "w").write("file")
        self.assertEqual(pt.sync(ms, self.storage, self.index(self.entry(C, "Three")))["noop"], "unsafe folder")
        self.assertEqual(open(os.path.join(ms, "PSP", "GAME")).read(), "file")

    def test_logs_carry_no_path_or_title(self):
        self.sync(self.index(self.entry(C, "Secret Title")))
        os.makedirs(self.tile(A), exist_ok=True)
        for m in self.logs: self.assertNotIn(self.root, m); self.assertNotIn("Secret", m)


class IndexState(Base):
    """Item 3: the last game going really empties the tiles, an unreadable index never does (read_index tells the two apart)."""
    def put(self, text):
        os.makedirs(os.path.join(self.storage, "state"), exist_ok=True)
        with open(os.path.join(self.storage, "state", "games.json"), "w") as f: f.write(text)

    def test_read_index_tells_an_empty_index_from_a_bad_one(self):
        self.assertIsNone(pt.read_index(self.storage))
        for t in ("", "{", "[]", json.dumps({"schema": 2, "games": {}}), json.dumps({"schema": 1, "games": []}), json.dumps({"schema": 1})): self.put(t); self.assertIsNone(pt.read_index(self.storage), t)
        self.put(json.dumps({"schema": 1, "games": {}})); self.assertEqual(pt.read_index(self.storage), {})

    def test_removing_the_last_game_removes_its_tile_and_only_its_tile(self):
        self.sync(self.index(self.entry(A, "One")))
        foreign = os.path.join(self.gd, "MYHOMEBREW"); os.makedirs(foreign); open(os.path.join(foreign, "EBOOT.PBP"), "wb").write(b"mine")
        self.put(json.dumps({"schema": 1, "games": {}}))
        r = pt.sync_index(self.ms, self.storage, log=self.logs.append)
        self.assertEqual(r["removed"], [A]); self.assertFalse(os.path.exists(self.tile(A)))
        self.assertEqual(open(os.path.join(foreign, "EBOOT.PBP"), "rb").read(), b"mine")

    def test_a_corrupt_or_missing_index_leaves_every_tile(self):
        self.sync(self.index(self.entry(A, "One"))); before = tree(self.ms)
        for t in (None, "", "{", "[]", json.dumps({"schema": 9, "games": {}})):
            if t is not None: self.put(t)
            self.assertEqual(pt.sync_index(self.ms, self.storage)["noop"], "no index"); self.assertEqual(tree(self.ms), before)


class Watch(Base):
    """Item 3: the keeper re-scans when the Games index changes, and asks the XMB to look again only when a tile changed."""
    def put(self, *entries):
        os.makedirs(os.path.join(self.storage, "state"), exist_ok=True)
        p = os.path.join(self.storage, "state", "games.json")
        with open(p, "w") as f: json.dump({"schema": 1, "games": self.index(*entries)}, f)
        return p

    def setUp(self):
        super().setUp(); self.asked = []; self.w = pt.Watch(self.ms, self.storage, log=self.logs.append); self.rescan = lambda: self.asked.append(1) or True

    def test_a_game_added_gets_its_tile_and_a_rescan(self):
        self.put(self.entry(A, "One")); self.w.tick(self.rescan)
        self.assertTrue(os.path.isdir(self.tile(A))); self.assertEqual(len(self.asked), 1)

    def test_an_unchanged_index_is_not_read_again(self):
        self.put(self.entry(A, "One")); self.w.tick(self.rescan); self.w.tick(self.rescan); self.w.tick(self.rescan)
        self.assertEqual(len(self.asked), 1)

    def test_a_game_removed_loses_its_tile_and_the_xmb_looks_again(self):
        p = self.put(self.entry(A, "One"), self.entry(B, "Two")); self.w.tick(self.rescan)
        st = os.stat(p); self.put(self.entry(A, "One")); os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        self.w.tick(self.rescan)
        self.assertFalse(os.path.exists(self.tile(B))); self.assertTrue(os.path.isdir(self.tile(A))); self.assertEqual(len(self.asked), 2)

    def test_the_last_game_removed_empties_the_tiles(self):
        p = self.put(self.entry(A, "One")); self.w.tick(self.rescan)
        st = os.stat(p); self.put(); os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        self.w.tick(self.rescan)
        self.assertFalse(os.path.exists(self.tile(A))); self.assertEqual(len(self.asked), 2)

    def test_a_half_written_index_changes_nothing_and_is_tried_again(self):
        p = self.put(self.entry(A, "One")); self.w.tick(self.rescan)
        open(p, "w").write('{"schema": 1, "gam'); os.utime(p, ns=(1, 1))
        self.w.tick(self.rescan)
        self.assertTrue(os.path.isdir(self.tile(A))); self.assertEqual(len(self.asked), 1)
        self.put(self.entry(A, "One"), self.entry(B, "Two")); os.utime(p, ns=(2, 2))
        self.w.tick(self.rescan); self.assertTrue(os.path.isdir(self.tile(B))); self.assertEqual(len(self.asked), 2)

    def test_a_new_index_with_the_same_tiles_does_not_restart_the_xmb(self):
        p = self.put(self.entry(A, "One")); self.w.tick(self.rescan)
        self.put(self.entry(A, "One")); os.utime(p, ns=(3, 3)); self.w.tick(self.rescan)
        self.assertEqual(len(self.asked), 1)

    def test_a_rescan_the_emulator_refused_is_asked_again_next_time(self):
        self.put(self.entry(A, "One")); answers = iter([False, True]); n = []
        self.w.tick(lambda: n.append(1) or next(answers)); self.w.tick(lambda: n.append(1) or next(answers)); self.w.tick(lambda: n.append(1) or next(answers))
        self.assertEqual(len(n), 2)

    def test_a_failing_rescan_never_raises(self):
        self.put(self.entry(A, "One"))
        def boom(): raise OSError("gone")
        self.w.tick(boom)


if __name__ == "__main__":
    unittest.main()
