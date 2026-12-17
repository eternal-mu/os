"""tools/home_layout.py: put our own title first in HOME's icon grid. HOME's two layout files each hold 360 title-id slots and, per slot, a grid
position (0xFFFF = none): SaveData.dat (SD extdata, the titles on the card) and Launcher.dat (NAND sysdata, the system apps). The files here are
synthetic (all-0xFF slot tables, our own byte layout), never a captured HOME file."""
import unittest.mock, json, os, shutil, struct, subprocess, sys, tempfile, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "tools"))
import home_layout as hl  # noqa: E402

OURS = 0x0004000000D5B100
GAME = 0x0004000000012300   # an id for a user title, not a real one
SYS = [0x0004001000021300 + 0x100 * i for i in range(5)]


def make(slots, positions, size, pos_off):
    d = bytearray(size)
    for i in range(hl.SLOTS):
        struct.pack_into("<Q", d, hl.SLOT0 + 8 * i, 2 ** 64 - 1)
        struct.pack_into("<H", d, pos_off + 2 * i, 0xFFFF)
    for i, (t, p) in enumerate(zip(slots, positions)):
        struct.pack_into("<Q", d, hl.SLOT0 + 8 * i, t); struct.pack_into("<H", d, pos_off + 2 * i, p)
    return bytes(d)


def save(slots, positions): return make(slots, positions, hl.SAVE_SIZE, hl.SAVE_POS)
def launcher(slots, positions): return make(slots, positions, hl.LAUNCHER_SIZE, hl.LAUNCHER_POS)


def table(d, pos_off):
    out = {}
    for i in range(hl.SLOTS):
        t = struct.unpack_from("<Q", d, hl.SLOT0 + 8 * i)[0]
        if t != 2 ** 64 - 1: out[t] = struct.unpack_from("<H", d, pos_off + 2 * i)[0]
    return out


class Place(unittest.TestCase):
    def setUp(self):
        # system apps at 0, 2, 3, 4, 5 (position 1 is the game card slot HOME draws itself), the user's title and ours after them
        self.l = launcher(SYS, [0, 2, 3, 4, 5]); self.s = save([GAME, OURS], [6, 7])

    def test_ours_first_everything_else_after_it_in_the_same_order(self):
        s, l = hl.place_first(self.s, self.l, OURS)
        st, lt = table(s, hl.SAVE_POS), table(l, hl.LAUNCHER_POS)
        self.assertEqual(st[OURS], 0)
        order = sorted([(p, t) for t, p in {**st, **lt}.items()])
        self.assertEqual([t for _, t in order], [OURS] + SYS + [GAME])
        self.assertEqual(len(set(list(st.values()) + list(lt.values()))), 7)   # no two titles share a position

    def test_already_first_is_unchanged_and_reported(self):
        s, l = hl.place_first(self.s, self.l, OURS)
        self.assertEqual(hl.place_first(s, l, OURS), (s, l))
        self.assertTrue(hl.is_first(s, l, OURS)); self.assertFalse(hl.is_first(self.s, self.l, OURS))

    def test_only_position_bytes_change(self):
        s, l = hl.place_first(self.s, self.l, OURS)
        for old, new, lo, hi in ((self.s, s, hl.SAVE_POS, hl.SAVE_POS + 2 * hl.SLOTS), (self.l, l, hl.LAUNCHER_POS, hl.LAUNCHER_POS + 2 * hl.SLOTS)):
            diff = [i for i in range(len(old)) if old[i] != new[i]]
            self.assertTrue(diff and all(lo <= i < hi for i in diff))
            self.assertEqual(len(old), len(new))

    def test_unused_slots_keep_ffff(self):
        s, _ = hl.place_first(self.s, self.l, OURS)
        self.assertEqual(struct.unpack_from("<H", s, hl.SAVE_POS + 2 * 2)[0], 0xFFFF)

    def test_title_not_listed_yet_is_not_ready(self):
        s = save([GAME], [6])
        with self.assertRaises(hl.NotReady): hl.place_first(s, self.l, OURS)

    def test_wrong_size_is_refused(self):
        with self.assertRaises(hl.Unknown): hl.place_first(self.s[:-1], self.l, OURS)
        with self.assertRaises(hl.Unknown): hl.place_first(self.s, self.l + b"\0", OURS)

    def test_unlisted_position_is_refused(self):
        bad = bytearray(self.s); struct.pack_into("<H", bad, hl.SAVE_POS + 2 * 1, 400)   # a position HOME can't have given a 360-slot table
        with self.assertRaises(hl.Unknown): hl.place_first(bytes(bad), self.l, OURS)


class DiskBase(unittest.TestCase):
    def setUp(self):
        self.u = tempfile.mkdtemp(prefix="homelayout-"); self.addCleanup(shutil.rmtree, self.u, True)
        z = "0" * 32
        self.sp = os.path.join(self.u, "sdmc", "Nintendo 3DS", z, z, "extdata", "00000000", "0000008F", "user")
        self.lp = os.path.join(self.u, "nand", "data", z, "sysdata", "0002008F", "00000000")
        os.makedirs(self.sp); os.makedirs(self.lp)



class OnDisk(DiskBase):
    def write(self):
        open(os.path.join(self.sp, "SaveData.dat"), "wb").write(save([GAME, OURS], [6, 7]))
        open(os.path.join(self.lp, "Launcher.dat"), "wb").write(launcher(SYS, [0, 2, 3, 4, 5]))

    def test_files_found_under_any_home_region_and_ids(self):
        self.assertEqual(hl.find(self.u), (None, None)); self.write()
        s, l = hl.find(self.u)
        self.assertTrue(s.endswith("SaveData.dat") and l.endswith("Launcher.dat"))

    def test_apply_patches_both_files_once(self):
        self.write()
        self.assertEqual(hl.apply(self.u, OURS), "placed")
        self.assertEqual(hl.apply(self.u, OURS), "first")
        s, l = hl.find(self.u)
        self.assertTrue(hl.is_first(open(s, "rb").read(), open(l, "rb").read(), OURS))

    def test_apply_waits_while_home_has_not_written_its_files(self):
        self.assertEqual(hl.apply(self.u, OURS), "waiting")

    def test_apply_leaves_a_file_it_does_not_know_alone(self):
        self.write(); s, l = hl.find(self.u); open(l, "ab").write(b"\0")
        before = open(s, "rb").read(); self.assertEqual(hl.apply(self.u, OURS), "unknown format")
        self.assertEqual(open(s, "rb").read(), before)


# ---- folders (tools/home_layout.py "Folders"): the table lives in Launcher.dat, a title's folder id in both files ----
def lay(size, pos_off, fid_off, slots, positions, folders=(), fids=None):
    """A layout file with folder arrays as HOME writes them: folder ids -1 (0xFF), folder positions -1 (0xFFFF)."""
    d = bytearray(make(slots, positions, size, pos_off))
    for i in range(hl.SLOTS):
        d[fid_off + i] = 0xFF
    for i, f in enumerate(fids or []):
        d[fid_off + i] = f & 0xFF
    if size == hl.LAUNCHER_SIZE:
        for i in range(hl.FOLDERS):
            struct.pack_into("<h", d, hl.L_FOLDER_POS + 2 * i, -1)
        for fid, (name, pos) in enumerate(folders):
            if name is not None:
                struct.pack_into("<h", d, hl.L_FOLDER_POS + 2 * fid, pos)
                d[hl.L_FOLDER_NAME + 0x22 * fid:hl.L_FOLDER_NAME + 0x22 * (fid + 1)] = name.encode("utf-16-le").ljust(0x22, b"\0")
                struct.pack_into("<I", d, hl.L_FOLDER_NUMBER + 4 * fid, fid + 1)
                d[hl.L_FOLDER_ROWS + fid] = 2
        struct.pack_into("<H", d, hl.L_FOLDER_NEXT, len([f for f in folders if f[0] is not None]) + 1)
    return bytes(d)


def fsave(slots, positions, **kw): return lay(hl.SAVE_SIZE, hl.SAVE_POS, hl.SAVE_FOLDER_ID, slots, positions, **kw)
def flauncher(slots, positions, **kw): return lay(hl.LAUNCHER_SIZE, hl.LAUNCHER_POS, hl.L_FOLDER_ID, slots, positions, **kw)


F1, F2, F3, F4 = (0x0004000000D5C000 + i for i in range(4))
OTHER = 0x0004000000D5C0F0


def info(save_b, launcher_b):
    """{title id: (folder id, position)} for the SD titles, and {folder id: (name, position, number)}."""
    t = {}
    for i, tid in enumerate(hl._slots(save_b)):
        if tid != hl.EMPTY:
            t[tid] = (struct.unpack_from("<b", save_b, hl.SAVE_FOLDER_ID + i)[0], struct.unpack_from("<H", save_b, hl.SAVE_POS + 2 * i)[0])
    return t, hl.folders(launcher_b)


class Folders(unittest.TestCase):
    def setUp(self):
        self.l = flauncher(SYS, [0, 2, 3, 4, 5])
        self.s = fsave([GAME, F1, F2, F3], [6, 7, 8, 9])

    def run_fill(self, tiles, placed=(), s=None, l=None):
        return hl.fill_folders(s or self.s, l or self.l, tiles, set(placed))

    def test_creates_the_folder_and_moves_the_tiles_into_it(self):
        s, l, placed, rep = self.run_fill({F1: "DS", F2: "DS"})
        t, f = info(s, l)
        self.assertEqual(len(f), 1)
        fid, (name, pos, num) = next(iter(f.items()))
        self.assertEqual((name, num), ("DS", 1))
        self.assertEqual(pos, 10)                                           # after the highest top-level position (the user's title is 6, F3 is 9)
        self.assertEqual((t[F1][0], t[F2][0]), (fid, fid)); self.assertEqual(sorted((t[F1][1], t[F2][1])), [0, 1])   # positions inside the folder
        self.assertEqual((t[F3][0], t[GAME][0]), (-1, -1))                 # other titles stay out
        self.assertEqual(placed, {F1, F2}); self.assertEqual((rep["created"], rep["moved"]), (["DS"], sorted([F1, F2])))

    def test_the_folders_own_tile_does_not_collide_with_a_top_level_position(self):
        s, l, _, _ = self.run_fill({F1: "DS"})
        t, f = info(s, l)
        top = [p for tid, (fid, p) in t.items() if fid == -1] + [v[1] for v in f.values()]
        self.assertEqual(len(top), len(set(top)))

    def test_two_folders_and_a_reused_one(self):
        s, l, placed, _ = self.run_fill({F1: "DS", F2: "Homebrew"})
        self.assertEqual(sorted(v[0] for v in info(s, l)[1].values()), ["DS", "Homebrew"])
        s2, l2, placed2, rep2 = hl.fill_folders(s, l, {F1: "DS", F2: "Homebrew", F3: "DS"}, placed)
        self.assertEqual(len(info(s2, l2)[1]), 2); self.assertEqual(rep2["created"], [])
        t = info(s2, l2)[0]
        self.assertEqual(t[F3][0], t[F1][0]); self.assertNotEqual(t[F2][0], t[F1][0])
        self.assertEqual(sorted(p for tid, (fid, p) in t.items() if fid == t[F1][0]), [0, 1])

    def test_only_folder_arrays_and_positions_change(self):
        s, l, _, _ = self.run_fill({F1: "DS"})
        for old, new, ok in ((self.s, s, [(hl.SAVE_POS, hl.SAVE_POS + 720), (hl.SAVE_FOLDER_ID, hl.SAVE_FOLDER_ID + 360)]),
                             (self.l, l, [(hl.L_FOLDER_ID - 0, hl.L_FOLDER_ID + 360), (hl.L_FOLDER_NEXT, hl.L_FOLDER_NEXT + 4), (hl.L_FOLDER_POS, hl.L_FOLDER_POS + 120), (hl.L_FOLDER_ROWS, hl.L_FOLDER_ROWS + 60),
                                         (hl.L_FOLDER_NAME, hl.L_FOLDER_NAME + 60 * 0x22), (hl.L_FOLDER_NUMBER, hl.L_FOLDER_NUMBER + 240)])):
            d = [i for i in range(len(old)) if old[i] != new[i]]
            self.assertEqual(len(old), len(new))
            self.assertTrue(all(any(a <= i < b for a, b in ok) for i in d), [hex(i) for i in d if not any(a <= i < b for a, b in ok)])

    def test_a_tile_the_user_put_in_a_folder_is_left_there(self):
        l = flauncher(SYS, [0, 2, 3, 4, 5], folders=[("Mine", 20)])
        s = fsave([GAME, F1], [6, 7], fids=[-1, 0])
        s2, l2, placed, rep = hl.fill_folders(s, l, {F1: "DS"}, set())
        self.assertEqual(info(s2, l2)[0][F1][0], 0); self.assertEqual(rep["moved"], []); self.assertIn(F1, placed)
        self.assertEqual(len(info(s2, l2)[1]), 1)                           # no folder made for a tile that is already filed

    def test_a_tile_moved_out_later_is_never_moved_back(self):
        s, l, placed, _ = self.run_fill({F1: "DS"})
        i = hl._slots(s).index(F1); b = bytearray(s); b[hl.SAVE_FOLDER_ID + i] = 0xFF; struct.pack_into("<H", b, hl.SAVE_POS + 2 * i, 3)   # the user drags it out
        s2, l2, placed2, rep = hl.fill_folders(bytes(b), l, {F1: "DS"}, placed)
        self.assertEqual((s2, l2), (bytes(b), l)); self.assertEqual(rep["moved"], [])

    def test_a_tile_home_has_not_listed_yet_waits(self):
        s, l, placed, rep = self.run_fill({OTHER: "DS", F1: "DS"})
        self.assertEqual(rep["waiting"], [OTHER]); self.assertEqual(placed, {F1})

    def test_idempotent(self):
        s, l, placed, _ = self.run_fill({F1: "DS", F2: "DS"})
        self.assertEqual(hl.fill_folders(s, l, {F1: "DS", F2: "DS"}, placed)[:2], (s, l))

    def test_sixty_folders_is_the_limit_and_nothing_is_moved_past_it(self):
        l = flauncher(SYS, [0, 2, 3, 4, 5], folders=[("f%d" % i, 100 + i) for i in range(60)])
        s2, l2, placed, rep = hl.fill_folders(self.s, l, {F1: "DS"}, set())
        self.assertEqual((s2, l2), (self.s, l)); self.assertEqual(rep["folder_limit"], [F1]); self.assertEqual(placed, set())

    def test_a_full_folder_takes_no_more(self):
        slots = [0x0004000000D50000 + i for i in range(60)] + [F1]
        l = flauncher(SYS, [0, 2, 3, 4, 5], folders=[("DS", 500)])
        s = fsave(slots, list(range(60)) + [61], fids=[0] * 60)
        s2, l2, placed, rep = hl.fill_folders(s, l, {F1: "DS"}, set())
        self.assertEqual(rep["full"], [F1]); self.assertEqual(info(s2, l2)[0][F1][0], -1); self.assertEqual(placed, set())

    def test_unknown_shapes_are_refused_untouched(self):
        with self.assertRaises(hl.Unknown): hl.fill_folders(self.s[:-1], self.l, {F1: "DS"}, set())
        bad = bytearray(self.s); bad[hl.SAVE_FOLDER_ID] = 99
        with self.assertRaises(hl.Unknown): hl.fill_folders(bytes(bad), self.l, {F1: "DS"}, set())
        bad = bytearray(self.l); bad[hl.L_FOLDER_ID + 3] = 200                # 0xC8 = -56
        with self.assertRaises(hl.Unknown): hl.fill_folders(self.s, bytes(bad), {F1: "DS"}, set())

    def test_empty_wanted_changes_nothing(self):
        self.assertEqual(self.run_fill({})[:2], (self.s, self.l))
        self.assertEqual(self.run_fill({})[3]["created"], [])

    def test_names_are_clipped_to_what_home_stores(self):
        s, l, _, _ = self.run_fill({F1: "A very long folder name indeed"})
        self.assertEqual(len(next(iter(info(s, l)[1].values()))[0]), 17)


class FoldersOnDisk(DiskBase):
    def setUp(self):
        super().setUp(); hl.FILE_INTO_FOLDERS = True; self.addCleanup(setattr, hl, "FILE_INTO_FOLDERS", False)

    def write(self):
        open(os.path.join(self.sp, "SaveData.dat"), "wb").write(fsave([GAME, F1, F2], [6, 7, 8]))
        open(os.path.join(self.lp, "Launcher.dat"), "wb").write(flauncher(SYS, [0, 2, 3, 4, 5]))

    def read(self):
        s, l = hl.find(self.u)
        return open(s, "rb").read(), open(l, "rb").read()

    def write_cache(self, listed=(GAME, F1, F2), cached=True):
        """HOME's Cache.dat (and CacheD.dat, one 0x36C0 SMDH per entry, filled with 0xAA) beside SaveData.dat."""
        open(os.path.join(self.sp, "Cache.dat"), "wb").write(cache(listed))
        if cached:
            open(os.path.join(self.sp, "CacheD.dat"), "wb").write(b"\xaa" * hl.CACHEDAT_SIZE)

    def test_applies_once_and_stamps(self):
        self.write()
        self.assertEqual(hl.apply_folders(self.u, {F1: "DS", F2: "DS"}), "placed")
        t, f = info(*self.read())
        self.assertEqual(len(f), 1); self.assertEqual(t[F1][0], t[F2][0]); self.assertNotEqual(t[F1][0], -1)
        st = json.load(open(os.path.join(self.u, hl.FOLDER_STAMP)))
        self.assertEqual(sorted(st["placed"]), sorted(["%016X" % F1, "%016X" % F2]))
        before = self.read()
        self.assertEqual(hl.apply_folders(self.u, {F1: "DS", F2: "DS"}), "nothing")
        self.assertEqual(self.read(), before)

    def test_waiting_unknown_and_missing_files(self):
        self.assertEqual(hl.apply_folders(self.u, {F1: "DS"}), "waiting")
        self.write()
        self.assertEqual(hl.apply_folders(self.u, {OTHER: "DS"}), "waiting")        # HOME has not listed it and wrote no Cache.dat to list it in: nothing written, nothing stamped
        self.assertFalse(os.path.exists(os.path.join(self.u, hl.FOLDER_STAMP)))
        s, l = hl.find(self.u); open(l, "ab").write(b"\0"); before = open(s, "rb").read()
        self.assertEqual(hl.apply_folders(self.u, {F1: "DS"}), "unknown format"); self.assertEqual(open(s, "rb").read(), before)

    def test_stamp_forgets_tiles_that_are_no_longer_wanted(self):
        self.write(); hl.apply_folders(self.u, {F1: "DS", F2: "DS"})
        hl.apply_folders(self.u, {F2: "DS"})
        self.assertEqual(list(json.load(open(os.path.join(self.u, hl.FOLDER_STAMP)))["placed"]), ["%016X" % F2])

    def test_a_corrupt_stamp_is_treated_as_empty(self):
        self.write(); open(os.path.join(self.u, hl.FOLDER_STAMP), "w").write("{nope")
        self.assertEqual(hl.apply_folders(self.u, {F1: "DS"}), "placed")


class StampFiles(DiskBase):
    def test_a_stamp_that_is_not_an_object_reads_as_empty(self):
        for junk in ("[]", "null", '"x"', "7"):
            open(os.path.join(self.u, hl.STAMP), "w").write(junk)
            self.assertEqual(hl._stamp(self.u), {}, junk)

    def test_write_json_is_all_or_nothing(self):
        p = os.path.join(self.u, "s.json"); hl.write_json(p, {"a": 1})
        def torn(obj, f, **kw):
            f.write('{"b'); f.flush(); raise OSError(28, "full")
        with unittest.mock.patch.object(hl.json, "dump", torn):
            with self.assertRaises(OSError):
                hl.write_json(p, {"b": 2})
        self.assertEqual(json.load(open(p)), {"a": 1})
        self.assertEqual(os.listdir(self.u).count("s.json.new"), 0)


class FolderWatch(FoldersOnDisk):
    """The boot-time watcher: restart HOME only when there is something to file (systemctl is injected)."""
    def run_watch(self, tiles, timeout=0.05):
        calls = []
        hl.watch_folders(self.u, tiles, timeout=timeout, step=0.01, run=lambda *a: calls.append(a))
        return calls

    def test_files_listed_titles_between_a_stop_and_a_start_of_home(self):
        self.write()
        calls = self.run_watch({F1: "DS", F2: "DS"})
        self.assertEqual([c[-2:] for c in calls], [("stop", "kiosk"), ("start", "kiosk")])
        self.assertEqual(len(info(*self.read())[1]), 1)

    def test_nothing_to_file_never_restarts_home(self):
        self.write()
        self.assertEqual(self.run_watch({}), [])
        self.run_watch({F1: "DS"}); self.assertEqual(self.run_watch({F1: "DS"}), [])

    def test_a_title_home_has_not_listed_is_listed_and_filed_without_waiting_for_home(self):
        self.write(); self.write_cache()
        started = time.time()
        calls = self.run_watch({F1: "DS", OTHER: "DS"}, timeout=30)
        self.assertLess(time.time() - started, 10)              # HOME does not write new titles by itself: nothing to wait for
        self.assertEqual([c[-2:] for c in calls], [("stop", "kiosk"), ("start", "kiosk")])
        t, f = info(*self.read()); self.assertNotEqual(t[F1][0], -1); self.assertEqual(t[OTHER][0], t[F1][0])

    def test_files_that_are_not_there_are_waited_for_and_never_restart_home(self):
        self.write()                                           # no Cache.dat: HOME has not finished writing its files
        self.assertEqual(self.run_watch({OTHER: "DS"}), [])

    def test_no_files_no_restart(self):
        self.assertEqual(self.run_watch({F1: "DS"}), [])

    def test_unknown_format_is_not_touched_and_home_not_restarted(self):
        self.write(); s, l = hl.find(self.u); open(l, "ab").write(b"\0")
        self.assertEqual(self.run_watch({F1: "DS"}), [])


# ---- listing: HOME writes a new title into SaveData.dat/Cache.dat only when a tile is launched (VM, 2026-12-17), so we write the entry ----
def cache(listed, flags=0x100000000):
    c = bytearray(hl.CACHE_SIZE); struct.pack_into("<II", c, 0, 1, 0)
    for i in range(hl.SLOTS):
        struct.pack_into("<QQ", c, 8 + 16 * i, 2 ** 64 - 1, 0)
    for i, t in enumerate(listed):
        struct.pack_into("<QQ", c, 8 + 16 * i, t, flags)
    return bytes(c)


def diff(a, b): return [i for i in range(len(a)) if a[i] != b[i]]


def cache_ids(c): return [struct.unpack_from("<Q", c, 8 + 16 * k)[0] for k in range(hl.SLOTS)]


class ListTitles(unittest.TestCase):
    def setUp(self):
        self.l = flauncher(SYS, [0, 2, 3, 4, 5]); self.s = fsave([GAME, OURS], [6, 7]); self.c = cache(SYS + [GAME, OURS])

    def go(self, tids, s=None, l=None, c=None):
        return hl.list_titles(self.s if s is None else s, self.l if l is None else l, self.c if c is None else c, tids)

    def test_a_new_title_takes_the_first_free_slot_and_the_next_position(self):
        s, c, added = self.go([F1])
        self.assertEqual(added, [F1])
        i = hl._slots(s).index(F1); self.assertEqual(i, 2)
        self.assertEqual(struct.unpack_from("<H", s, hl.SAVE_POS + 2 * i)[0], 8)                  # after every position in either file
        self.assertEqual(struct.unpack_from("<b", s, hl.SAVE_FOLDER_ID + i)[0], -1)
        j = cache_ids(c).index(F1); self.assertEqual(j, len(SYS) + 2)
        self.assertEqual(struct.unpack_from("<Q", c, 16 + 16 * j)[0], 0x100000000)                # as HOME writes a title it knows

    def test_only_the_new_titles_bytes_change(self):
        s, c, _ = self.go([F1])
        i, j = 2, len(SYS) + 2
        allowed = set(range(hl.SLOT0 + 8 * i, hl.SLOT0 + 8 * i + 8)) | {hl.SAVE_POS + 2 * i, hl.SAVE_POS + 2 * i + 1, hl.SAVE_FOLDER_ID + i, 0xB48 + j}
        self.assertLessEqual(set(diff(self.s, s)), allowed)
        self.assertLessEqual(set(diff(self.c, c)), set(range(8 + 16 * j, 8 + 16 * j + 16)))

    def test_the_cache_slot_is_marked_used_as_home_marks_its_own(self):
        s, _, _ = self.go([F1]); self.assertEqual(s[0xB48 + len(SYS) + 2], 1)

    def test_titles_already_listed_change_nothing(self):
        s, c, added = self.go([GAME, OURS])
        self.assertEqual((s, c, added), (self.s, self.c, []))

    def test_a_title_in_the_layout_but_not_in_the_cache_gets_its_cache_entry_only(self):
        c0 = cache(SYS + [OURS])
        s, c, added = self.go([GAME], c=c0)
        self.assertEqual(added, [GAME]); self.assertEqual(diff(self.s, s), [0xB48 + len(SYS) + 1])      # the slot table is not touched, the entry is marked used
        self.assertIn(GAME, cache_ids(c))

    def test_idempotent_and_several_titles_get_distinct_slots(self):
        s, c, added = self.go([F1, F2, F1])
        self.assertEqual(added, [F1, F2])
        self.assertEqual(self.go([F1, F2], s=s, c=c), (s, c, []))
        pos = [struct.unpack_from("<H", s, hl.SAVE_POS + 2 * hl._slots(s).index(t))[0] for t in (F1, F2)]
        self.assertEqual(pos, [8, 9])

    def test_the_empty_id_and_no_titles_change_nothing(self):
        for tids in ([], [hl.EMPTY]):
            self.assertEqual(self.go(tids), (self.s, self.c, []))

    def test_unknown_shapes_are_refused(self):
        for kw in ({"s": self.s + b"\0"}, {"l": self.l[:-1]}, {"c": self.c + b"\0"}):
            with self.assertRaises(hl.Unknown):
                self.go([F1], **kw)

    def test_a_full_layout_lists_nothing(self):
        full = fsave(list(range(1, hl.SLOTS + 1)), list(range(hl.SLOTS)))
        self.assertEqual(self.go([F1], s=full), (full, self.c, []))

    def test_no_free_cache_entry_lists_nothing(self):
        c = cache(list(range(1, hl.SLOTS + 1)))
        self.assertEqual(self.go([F1], c=c), (self.s, c, []))


class ListOnDisk(FoldersOnDisk):
    """apply_folders lists a title HOME has not (it never does by itself) and files it, in one pass."""
    def test_lists_then_files_and_writes_only_the_new_titles_cache_slot(self):
        self.write(); self.write_cache([GAME])
        before = open(os.path.join(self.sp, "CacheD.dat"), "rb").read()
        self.assertEqual(hl.apply_folders(self.u, {F1: "DS", OTHER: "Homebrew"}), "placed")
        t, f = info(*self.read())
        self.assertNotEqual(t[F1][0], -1); self.assertNotEqual(t[OTHER][0], -1); self.assertEqual(len(f), 2)
        c = open(os.path.join(self.sp, "Cache.dat"), "rb").read(); d = open(os.path.join(self.sp, "CacheD.dat"), "rb").read()
        self.assertEqual(cache_ids(c)[:3], [GAME, F1, OTHER] if F1 < OTHER else [GAME, OTHER, F1])
        self.assertEqual(d[:hl.SMDH_SIZE], before[:hl.SMDH_SIZE])                                  # the user's own title keeps its icon
        self.assertEqual(d[hl.SMDH_SIZE:3 * hl.SMDH_SIZE], bytes(2 * hl.SMDH_SIZE))                # the new ones start empty: HOME fills them from the title
        self.assertEqual(d[3 * hl.SMDH_SIZE:], before[3 * hl.SMDH_SIZE:])

    def test_listing_only_while_folders_are_off_makes_no_folder_and_no_stamp(self):
        hl.FILE_INTO_FOLDERS = False
        self.write(); self.write_cache([GAME]); s0, l0 = self.read()
        self.assertEqual(hl.apply_folders(self.u, {OTHER: "DS"}), "placed")
        s1, l1 = self.read(); t, f = info(s1, l1)
        self.assertEqual(l1, l0); self.assertEqual(f, {}); self.assertEqual(t[OTHER][0], -1); self.assertIn(OTHER, t)
        self.assertFalse(os.path.exists(os.path.join(self.u, hl.FOLDER_STAMP)))
        self.assertEqual(hl.apply_folders(self.u, {OTHER: "DS"}), "nothing")

    def test_listed_needs_both_files(self):
        self.write(); self.assertFalse(hl.listed(self.u, "%016X" % F1))             # no Cache.dat
        self.write_cache([GAME, F1]); self.assertTrue(hl.listed(self.u, "%016X" % F1)); self.assertTrue(hl.listed(self.u, F1))
        self.assertFalse(hl.listed(self.u, F2)); self.assertFalse(hl.listed(self.u, OTHER))

    def test_the_switch_is_off_in_the_shipped_code(self):
        out = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import home_layout as h; print(h.FILE_INTO_FOLDERS)" % os.path.join(os.path.dirname(__file__), "..", "..", "tools")],
                             capture_output=True, text=True).stdout.strip()
        self.assertEqual(out, "False")

    def test_second_run_writes_nothing(self):
        self.write(); self.write_cache([GAME]); hl.apply_folders(self.u, {F1: "DS"})
        files = [os.path.join(self.sp, n) for n in ("SaveData.dat", "Cache.dat", "CacheD.dat")] + [hl.find(self.u)[1]]
        before = [open(f, "rb").read() for f in files]; mt = [os.stat(f).st_mtime_ns for f in files]
        self.assertEqual(hl.apply_folders(self.u, {F1: "DS"}), "nothing")
        self.assertEqual([open(f, "rb").read() for f in files], before); self.assertEqual([os.stat(f).st_mtime_ns for f in files], mt)

    def test_a_title_that_left_and_came_back_is_listed_and_filed_again(self):
        self.write(); self.write_cache([GAME]); hl.apply_folders(self.u, {F1: "DS"})
        s, _ = hl.find(self.u); d = bytearray(open(s, "rb").read()); i = hl._slots(bytes(d)).index(F1)      # HOME dropped it (uninstalled meanwhile)
        struct.pack_into("<Q", d, hl.SLOT0 + 8 * i, hl.EMPTY); open(s, "wb").write(bytes(d))
        self.assertEqual(hl.apply_folders(self.u, {F1: "DS"}), "placed")
        self.assertNotEqual(info(*self.read())[0][F1][0], -1)

    def test_no_cache_file_waits_and_writes_nothing(self):
        self.write(); before = self.read()
        self.assertEqual(hl.apply_folders(self.u, {OTHER: "DS"}), "waiting"); self.assertEqual(self.read(), before)

    def test_a_cache_of_an_unknown_size_is_refused_and_nothing_is_written(self):
        self.write(); self.write_cache([GAME]); before = self.read()
        open(os.path.join(self.sp, "Cache.dat"), "ab").write(b"\0")
        self.assertEqual(hl.apply_folders(self.u, {OTHER: "DS"}), "unknown format"); self.assertEqual(self.read(), before)
        self.assertFalse(os.path.exists(os.path.join(self.u, hl.FOLDER_STAMP)))

    def test_an_icon_cache_of_an_unknown_size_is_refused_and_nothing_is_written(self):
        self.write(); self.write_cache([GAME]); before = self.read()
        open(os.path.join(self.sp, "CacheD.dat"), "ab").write(b"\0")
        self.assertEqual(hl.apply_folders(self.u, {OTHER: "DS"}), "unknown format"); self.assertEqual(self.read(), before)

    def test_a_missing_icon_cache_is_not_needed(self):
        self.write(); self.write_cache([GAME], cached=False)
        self.assertEqual(hl.apply_folders(self.u, {OTHER: "DS"}), "placed")
        self.assertFalse(os.path.exists(os.path.join(self.sp, "CacheD.dat")))

    def test_the_other_titles_and_the_system_apps_keep_their_positions(self):
        self.write(); self.write_cache([GAME]); s0, l0 = self.read(); t0, _ = info(s0, l0)
        hl.apply_folders(self.u, {F1: "DS"}); s1, l1 = self.read(); t1, _ = info(s1, l1)
        self.assertEqual(t1[GAME], t0[GAME]); self.assertEqual(hl._positions(l1, hl.LAUNCHER_POS), hl._positions(l0, hl.LAUNCHER_POS))


class IconCache(DiskBase):
    """HOME caches each title's SMDH (its icon) per slot: Cache.dat lists the titles (u64 id + u64 from 0x8, 16 bytes a slot), CacheD.dat holds one
    0x36C0-byte SMDH a slot. An updated applet keeps its old tile until its slot is emptied, which HOME then refills from the installed title.
    refresh_icons empties only the slots of the titles it is given. The files here are synthetic."""
    SM = hl.SMDH_SIZE

    def write(self, listed=(GAME, OURS)):
        c = bytearray(hl.CACHE_SIZE); struct.pack_into("<II", c, 0, 1, 0)
        for i in range(hl.SLOTS):
            struct.pack_into("<QQ", c, 8 + 16 * i, 2 ** 64 - 1, 0)
        for i, t in enumerate(listed):
            struct.pack_into("<QQ", c, 8 + 16 * i, t, 0x100000000)
        d = bytearray(hl.CACHEDAT_SIZE)
        for i, _ in enumerate(listed):
            d[i * self.SM:(i + 1) * self.SM] = b"SMDH" + bytes([i + 1]) * (self.SM - 4)
        open(os.path.join(self.sp, "SaveData.dat"), "wb").write(save([t for t in listed], list(range(6, 6 + len(listed)))))
        open(os.path.join(self.sp, "Cache.dat"), "wb").write(bytes(c)); open(os.path.join(self.sp, "CacheD.dat"), "wb").write(bytes(d))
        return bytes(c), bytes(d)

    def cached(self): return open(os.path.join(self.sp, "CacheD.dat"), "rb").read()

    def test_only_our_slot_is_emptied(self):
        c, d = self.write()
        self.assertEqual(hl.refresh_icons(self.u, [OURS]), "refreshed")
        n = self.cached()
        self.assertEqual(len(n), len(d))
        self.assertEqual(n[:self.SM], d[:self.SM], "the other title's icon stays")
        self.assertEqual(n[self.SM:2 * self.SM], bytes(self.SM))
        self.assertEqual(n[2 * self.SM:], d[2 * self.SM:])
        self.assertEqual(open(os.path.join(self.sp, "Cache.dat"), "rb").read(), c, "the title list is not touched")

    def test_a_title_not_in_the_cache_changes_nothing(self):
        _, d = self.write(); self.assertEqual(hl.refresh_icons(self.u, [0x0004000000D5B200]), "nothing"); self.assertEqual(self.cached(), d)

    def test_no_titles_given_changes_nothing(self):
        _, d = self.write(); self.assertEqual(hl.refresh_icons(self.u, []), "nothing"); self.assertEqual(self.cached(), d)

    def test_home_has_not_written_its_files_yet(self):
        self.assertEqual(hl.refresh_icons(self.u, [OURS]), "waiting"); self.assertEqual(os.listdir(self.sp), [])
        open(os.path.join(self.sp, "SaveData.dat"), "wb").write(save([OURS], [0]))
        self.assertEqual(hl.refresh_icons(self.u, [OURS]), "waiting")

    def test_unexpected_sizes_are_never_written(self):
        _, d = self.write()
        open(os.path.join(self.sp, "CacheD.dat"), "ab").write(b"\0")
        self.assertEqual(hl.refresh_icons(self.u, [OURS]), "unknown format"); self.assertEqual(len(self.cached()), len(d) + 1)
        self.write(); open(os.path.join(self.sp, "Cache.dat"), "wb").write(b"")
        self.assertEqual(hl.refresh_icons(self.u, [OURS]), "unknown format"); self.assertEqual(self.cached(), self.write()[1])

    def test_a_slot_table_that_names_a_title_twice_empties_both(self):
        c, _ = self.write(listed=(OURS, OURS))
        self.assertEqual(hl.refresh_icons(self.u, [OURS]), "refreshed"); self.assertEqual(self.cached(), bytes(hl.CACHEDAT_SIZE))

    def test_empty_slots_never_match(self):
        _, d = self.write(); self.assertEqual(hl.refresh_icons(self.u, [2 ** 64 - 1]), "nothing"); self.assertEqual(self.cached(), d)

    def test_second_run_is_a_no_op_on_the_bytes(self):
        self.write(); hl.refresh_icons(self.u, [OURS]); a = self.cached(); hl.refresh_icons(self.u, [OURS]); self.assertEqual(self.cached(), a)


class Wiring(unittest.TestCase):
    REPO = os.path.join(os.path.dirname(__file__), "..", "..")

    def test_service_names_the_settings_app_title(self):
        unit = open(os.path.join(self.REPO, "stage", "overlay", "etc", "systemd", "system", "eternalos-home-layout.service")).read()
        rsf = open(os.path.join(self.REPO, "settings-app", "3ds", "app.rsf")).read()
        uid = int(rsf.split("UniqueId:")[1].split()[0], 16)
        self.assertIn("watch /home/kiosk/.local/share/azahar-emu 00040000%06X00" % uid, unit)

    def test_installed_and_enabled_by_the_image_build(self):
        self.assertIn("eternalos-home-layout.service", open(os.path.join(self.REPO, "stage", "customize.sh")).read())
        self.assertIn("tools/home_layout.py", open(os.path.join(self.REPO, "image", "build-system.sh")).read())


if __name__ == "__main__":
    unittest.main()
