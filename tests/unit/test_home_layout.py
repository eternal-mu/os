"""tools/home_layout.py: put our own title first in HOME's icon grid. HOME's two layout files each hold 360 title-id slots and, per slot, a grid
position (0xFFFF = none): SaveData.dat (SD extdata, the titles on the card) and Launcher.dat (NAND sysdata, the system apps). The files here are
synthetic (all-0xFF slot tables, our own byte layout), never a captured HOME file."""
import os, shutil, struct, sys, tempfile, unittest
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


class OnDisk(unittest.TestCase):
    def setUp(self):
        self.u = tempfile.mkdtemp(prefix="homelayout-"); self.addCleanup(shutil.rmtree, self.u, True)
        z = "0" * 32
        self.sp = os.path.join(self.u, "sdmc", "Nintendo 3DS", z, z, "extdata", "00000000", "0000008F", "user")
        self.lp = os.path.join(self.u, "nand", "data", z, "sysdata", "0002008F", "00000000")
        os.makedirs(self.sp); os.makedirs(self.lp)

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
