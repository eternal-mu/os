"""DSi mode runs melonDS on EternalOS' NAND working copy (<storage>/eternalos/state/dsi/nand.bin), made from the user's NAND on first use and
given our tiles with tools/dsi-import. The user's own NAND is never written. The importer is a fake that records its calls.
Run: python3 -m unittest discover -s modes/tests"""
import hashlib, json, os, shutil, sys, tempfile, tomllib, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "common"))
import modelib, workcopy

MODES = modelib.load_modes()
NAND_SIZE = 0x10EE00 + 0x100000 + 4096


def sha(p): return hashlib.sha1(open(p, "rb").read()).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(); self.s = self.tmp + "/storage"
        self.apps = self.tmp + "/applets"; os.makedirs(self.apps)
        self.modes = dict(MODES, applets=self.apps)
        os.makedirs(self.s + "/eternalos/system/dsi")
        self.user = self.s + "/eternalos/system/dsi/nand.bin"
        with open(self.user, "wb") as f: f.write(b"U" * 4096); f.truncate(NAND_SIZE)
        os.utime(self.user, (1000, 1000))
        self.work = self.s + "/eternalos/state/dsi/nand.bin"
        self.before = (sha(self.user), os.stat(self.user).st_mtime_ns)
        self.calls = []; self.rc = 0
        self.addCleanup(shutil.rmtree, self.tmp)

    def applet(self, name, data=b"A"):
        open(f"{self.apps}/{name}", "wb").write(data)

    def run_importer(self, argv):
        self.calls.append(argv); return self.rc, "" if self.rc == 0 else "boom"

    def prep(self, mode="dsi"):
        return workcopy.prepare(mode, self.modes, self.s, run=self.run_importer, log=lambda *a: None)

    def codes(self): return [c[c.index("--code") + 1] for c in self.calls]

    def assertUserNandUntouched(self):
        self.assertEqual((sha(self.user), os.stat(self.user).st_mtime_ns), self.before, "the user's own NAND was written")


class PathChosen(unittest.TestCase):
    def test_dsi_config_points_at_the_working_copy(self):
        text, _ = modelib.build_config("dsi", MODES, {}, storage="/storage")
        self.assertEqual(tomllib.loads(text)["DSi"]["NANDPath"], "/storage/eternalos/state/dsi/nand.bin")

    def test_the_users_nand_is_still_what_decides_the_home(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/eternalos/state/dsi"); open(d + "/eternalos/state/dsi/nand.bin", "wb").write(b"x")   # a copy alone does not turn DSi on
            self.assertIn("nand", modelib.home_missing("dsi", MODES, d))

    def test_ds_and_3ds_have_no_working_copy(self):
        self.assertIsNone(modelib.workcopy_path("/storage", MODES["modes"]["ds"]))
        self.assertEqual(workcopy.prepare("ds", MODES, "/nonexistent", run=None), {"path": None, "ran": [], "copied": False})


class FirstStart(Base):
    def test_copy_made_and_tiles_imported(self):
        self.applet("eternalos-settings-dsi.nds"); self.applet("eternalos-games-dsi.nds")
        r = self.prep()
        self.assertEqual(r["path"], self.work); self.assertTrue(r["copied"])
        self.assertEqual(sha(self.work), self.before[0])
        self.assertEqual(self.codes(), ["ZDSA", "ZDGC"])
        self.assertIn("add", self.calls[0])
        self.assertIn(f"{self.apps}/eternalos-settings-dsi.nds", self.calls[0])
        self.assertIn("--root", self.calls[0]); self.assertEqual(self.calls[0][self.calls[0].index("--root") + 1], self.s + "/eternalos")
        self.assertUserNandUntouched()

    def test_a_tile_whose_file_is_not_installed_is_skipped(self):
        self.applet("eternalos-settings-dsi.nds")      # no Games cart in the image
        self.prep(); self.assertEqual(self.codes(), ["ZDSA"])

    def test_no_applets_at_all_still_gives_a_working_copy(self):
        r = self.prep()
        self.assertTrue(os.path.isfile(self.work)); self.assertEqual(self.calls, []); self.assertEqual(r["ran"], [])


class Idempotent(Base):
    def test_second_start_runs_nothing(self):
        self.applet("eternalos-settings-dsi.nds"); self.prep(); n = len(self.calls)
        r = self.prep()
        self.assertEqual(len(self.calls), n); self.assertFalse(r["copied"]); self.assertEqual(r["ran"], [])
        self.assertUserNandUntouched()

    def test_working_copy_content_is_not_rewritten_on_a_rerun(self):
        self.applet("eternalos-settings-dsi.nds"); self.prep()
        open(self.work, "r+b").write(b"W")           # something melonDS saved into the copy
        self.prep(); self.assertEqual(open(self.work, "rb").read(1), b"W")

    def test_a_changed_applet_is_imported_again_alone(self):
        self.applet("eternalos-settings-dsi.nds"); self.applet("eternalos-games-dsi.nds"); self.prep(); self.calls.clear()
        self.applet("eternalos-settings-dsi.nds", b"B"); r = self.prep()
        self.assertEqual(self.codes(), ["ZDSA"]); self.assertEqual(r["ran"], ["ZDSA"])

    def test_importer_failure_is_retried_next_start_and_the_copy_stays_usable(self):
        self.applet("eternalos-settings-dsi.nds"); self.rc = 2
        r = self.prep()
        self.assertEqual(r["ran"], []); self.assertTrue(os.path.isfile(self.work))
        self.rc = 0; self.calls.clear(); r = self.prep()
        self.assertEqual(self.codes(), ["ZDSA"]); self.assertEqual(r["ran"], ["ZDSA"])


class Stale(Base):
    def test_a_newer_user_nand_rebuilds_the_copy_and_reimports(self):
        self.applet("eternalos-settings-dsi.nds"); self.prep(); self.calls.clear()
        open(self.work, "r+b").write(b"W")
        with open(self.user, "r+b") as f: f.write(b"N" * 8)
        os.utime(self.user, (2000, 2000))
        self.before = (sha(self.user), os.stat(self.user).st_mtime_ns)
        r = self.prep()
        self.assertTrue(r["copied"]); self.assertEqual(sha(self.work), self.before[0])
        self.assertEqual(self.codes(), ["ZDSA"])
        self.assertEqual(open(self.work + ".prev", "rb").read(1), b"W", "the old copy is kept once, not thrown away")
        self.assertUserNandUntouched()
        self.calls.clear(); self.prep(); self.assertEqual(self.calls, [])      # and then it is quiet again

    def test_a_clock_behind_the_nand_mtime_does_not_rebuild_every_start(self):
        os.utime(self.user, (4e9, 4e9)); self.before = (sha(self.user), os.stat(self.user).st_mtime_ns)   # no RTC: now < the file's mtime
        self.prep(); open(self.work, "r+b").write(b"W")
        self.assertFalse(self.prep()["copied"]); self.assertEqual(open(self.work, "rb").read(1), b"W")

    def test_a_copy_older_than_the_nand_with_no_record_is_rebuilt_once(self):
        os.makedirs(os.path.dirname(self.work)); shutil.copyfile(self.user, self.work); os.utime(self.work, (10, 10))
        self.assertTrue(self.prep()["copied"]); self.assertFalse(self.prep()["copied"])

    def test_an_older_user_nand_leaves_the_copy_alone(self):
        self.prep(); open(self.work, "r+b").write(b"W")
        self.assertFalse(self.prep()["copied"]); self.assertEqual(open(self.work, "rb").read(1), b"W")


class Refused(Base):
    def test_missing_user_nand_is_refused_and_nothing_is_created(self):
        os.remove(self.user); self.applet("eternalos-settings-dsi.nds")
        with self.assertRaises(workcopy.WorkcopyError): self.prep()
        self.assertFalse(os.path.exists(self.s + "/eternalos/state")); self.assertEqual(self.calls, [])

    def test_missing_user_nand_leaves_an_existing_copy_alone(self):
        self.prep(); h = sha(self.work); os.remove(self.user)
        with self.assertRaises(workcopy.WorkcopyError): self.prep()
        self.assertEqual(sha(self.work), h); self.assertEqual(self.calls, [])

    def test_an_empty_user_nand_is_refused(self):
        open(self.user, "wb").close()
        with self.assertRaises(workcopy.WorkcopyError): self.prep()
        self.assertFalse(os.path.exists(self.work))

    def test_a_working_copy_that_is_the_users_file_is_refused(self):
        os.makedirs(os.path.dirname(self.work)); os.symlink(self.user, self.work)
        with self.assertRaises(workcopy.WorkcopyError): self.prep()
        self.assertEqual(self.calls, []); self.assertUserNandUntouched()


class SwitchHook(unittest.TestCase):
    class Ctl:
        def __init__(self): self.log = []
        def current_running(self): return "melonds"
        def stop(self, k): self.log.append("stop"); return True
        def prepare(self, mode): self.log.append(("prepare", mode))
        def write_config(self, mode, game): self.log.append("config")
        def start(self, mode, game): self.log.append("start")
        def set_mode(self, mode): pass
        def agent(self, on): pass

    def test_prepare_runs_after_the_old_system_stops_and_before_its_config(self):
        c = self.Ctl(); modelib.switch("dsi", MODES, c)
        self.assertEqual(c.log, ["stop", ("prepare", "dsi"), "config", "start"])

    def test_a_refusal_from_prepare_starts_nothing(self):
        c = self.Ctl(); c.prepare = lambda m: (_ for _ in ()).throw(modelib.SwitchError("no NAND"))
        with self.assertRaises(modelib.SwitchError): modelib.switch("dsi", MODES, c)
        self.assertNotIn("start", c.log)


if __name__ == "__main__": unittest.main()


class FirmwareCopy(unittest.TestCase):
    """melonDS writes firmware changes (the DS settings screen, the DSi Internet settings) back to its firmware path: DS and DSi run on a copy."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp(); self.s = self.tmp + "/storage"; self.addCleanup(shutil.rmtree, self.tmp)
        for m in ("ds", "dsi"):
            os.makedirs(f"{self.s}/eternalos/system/{m}")
            with open(f"{self.s}/eternalos/system/{m}/firmware.bin", "wb") as f: f.write(m.encode() * 100); f.truncate(262144)
            os.utime(f"{self.s}/eternalos/system/{m}/firmware.bin", (1000, 1000))

    def test_ds_firmware_is_copied_once_and_the_users_file_stays(self):
        user = self.s + "/eternalos/system/ds/firmware.bin"; before = (sha(user), os.stat(user).st_mtime_ns)
        r = workcopy.prepare_firmware("ds", MODES, self.s)
        work = self.s + "/eternalos/state/ds/firmware.bin"
        self.assertEqual(r, work); self.assertEqual(sha(work), sha(user))
        with open(work, "r+b") as f: f.write(b"CHANGED")                # the guest's settings screen wrote it
        workcopy.prepare_firmware("ds", MODES, self.s)
        self.assertEqual(open(work, "rb").read(7), b"CHANGED")           # kept: it holds the user's answers
        self.assertEqual((sha(user), os.stat(user).st_mtime_ns), before)

    def test_a_replaced_user_firmware_is_copied_again(self):
        workcopy.prepare_firmware("ds", MODES, self.s)
        user = self.s + "/eternalos/system/ds/firmware.bin"
        with open(user, "wb") as f: f.write(b"N" * 10); f.truncate(262144)
        os.utime(user, (5000, 5000))
        workcopy.prepare_firmware("ds", MODES, self.s)
        self.assertEqual(open(self.s + "/eternalos/state/ds/firmware.bin", "rb").read(1), b"N")

    def test_dsi_and_twilight_share_one_copy_and_3ds_has_none(self):
        self.assertEqual(workcopy.prepare_firmware("dsi", MODES, self.s), self.s + "/eternalos/state/dsi/firmware.bin")
        self.assertEqual(workcopy.prepare_firmware("twilight", MODES, self.s), self.s + "/eternalos/state/dsi/firmware.bin")
        self.assertIsNone(workcopy.prepare_firmware("3ds", MODES, self.s))

    def test_missing_user_firmware_is_refused(self):
        os.remove(self.s + "/eternalos/system/ds/firmware.bin")
        with self.assertRaises(workcopy.WorkcopyError): workcopy.prepare_firmware("ds", MODES, self.s)
