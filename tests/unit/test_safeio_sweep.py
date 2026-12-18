"""SR-19, SR-21, SR-22 (docs/security-review.md): the rest of the root writers and readers that work in folders the session user owns.
A planted link, pipe or huge file at a name root touches must never be followed, waited on or read whole."""
import json, os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
for p in (HERE, os.path.join(HERE, "..", "..", "sysbridge"), os.path.join(HERE, "..", ".."), os.path.join(HERE, "..", "..", "modes", "common")):
    sys.path.insert(0, p)
import hbmenu as hb  # noqa: E402
import psphome  # noqa: E402
import ra as ra_mod  # noqa: E402
import rescue as R  # noqa: E402
import report as rep  # noqa: E402
import safeio  # noqa: E402
import test_crashes as tc  # noqa: E402
import test_homesync as th  # noqa: E402
from saves import store as sv  # noqa: E402
from saves.errors import SavesError  # noqa: E402

MiB = 1 << 20


def rd(p):
    with open(p, "rb") as f: return f.read()


def wr(p, b=b""):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f: f.write(b)


class Dir(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="sweep-"); self.addCleanup(__import__("shutil").rmtree, self.t, True)
        self.victim = self.t + "/victim"; wr(self.victim, b"keep")

    def link(self, name, to=None):
        os.symlink(to or self.victim, name)
        return name


class ReadBounded(Dir):
    def test_reads_a_plain_file(self):
        p = self.t + "/f"; wr(p, b"abc")
        self.assertEqual(safeio.read_bounded(p), b"abc")

    def test_a_link_is_refused(self):
        with self.assertRaises(OSError): safeio.read_bounded(self.link(self.t + "/l"))

    def test_a_pipe_is_refused_without_waiting(self):
        p = self.t + "/pipe"; os.mkfifo(p)
        with self.assertRaises(OSError): safeio.read_bounded(p)

    def test_a_folder_and_a_missing_file_are_refused(self):
        with self.assertRaises(OSError): safeio.read_bounded(self.t)
        with self.assertRaises(FileNotFoundError): safeio.read_bounded(self.t + "/none")

    def test_over_the_limit_is_refused_and_the_limit_itself_is_read(self):
        p = self.t + "/big"; wr(p, b"x" * 100)
        with self.assertRaises(OSError): safeio.read_bounded(p, 99)
        self.assertEqual(len(safeio.read_bounded(p, 100)), 100)


class WriteAtomicName(Dir):
    def test_a_given_temp_name_is_not_followed_either(self):
        p = self.t + "/f"; wr(p, b"old"); self.link(self.t + "/.f.new")
        safeio.write_atomic(p, b"new", tmp=self.t + "/.f.new")
        self.assertEqual((rd(self.victim), rd(p)), (b"keep", b"new"))


class HomeSyncReads(th.Base):
    def test_bytes_refuse_a_link_a_pipe_and_a_huge_file(self):
        h = self.make()
        os.symlink(self.tmp + "/settings.json", self.tmp + "/l")
        os.mkfifo(self.tmp + "/pipe"); wr(self.tmp + "/huge", b"x" * (2 * MiB)); wr(self.tmp + "/ok", b"ok")
        for n in ("l", "pipe", "huge"):
            with self.assertRaises(OSError, msg=n): h._bytes(self.tmp + "/" + n)
        self.assertEqual(h._bytes(self.tmp + "/ok"), b"ok")


class HomeSyncApply(th.Base):
    def test_a_non_finite_or_far_future_mtime_is_refused_and_changes_nothing(self):
        h = self.make()
        for bad in (float("inf"), float("-inf"), float("nan"), 1e300, h.now() + 86400):
            with self.assertRaises(ValueError, msg=repr(bad)): h.apply("psp", {"nickname": "Ada1"}, mtime=bad)
        self.assertEqual(h.apply("psp", {"nickname": "Ada1"}, mtime=h.now())["changed"], ["user.nickname"])

    def test_a_refused_stamp_does_not_block_the_next_honest_write(self):
        h = self.make()
        with self.assertRaises(ValueError): h.apply("psp", {"nickname": "Ada1"}, mtime=1e300)
        self.assertEqual(h.apply("psp", {"nickname": "Bob22"})["changed"], ["user.nickname"])


class PspIni(Dir):
    def test_a_link_a_pipe_and_a_huge_ini_read_as_nothing(self):
        self.link(self.t + "/l", self.t + "/ok.ini")
        wr(self.t + "/ok.ini", b"[GENERAL]\nNickName = Ada1\n"); os.mkfifo(self.t + "/pipe"); wr(self.t + "/huge.ini", b"[GENERAL]\n" + b"a = b\n" * (400 * 1024))
        for n in ("l", "pipe", "huge.ini"): self.assertIsNone(psphome._ini_section(self.t + "/" + n, "GENERAL"), n)
        self.assertEqual(psphome._ini_section(self.t + "/ok.ini", "GENERAL"), {"NickName": "Ada1"})


class Hbmenu(Dir):
    def test_write_does_not_write_through_a_planted_link(self):
        root = self.t + "/card/hbmenu"; os.makedirs(root)
        h = hb.Hbmenu(root, self.t + "/factory", None)
        self.link(root + "/.boot.3dsx.new")
        h._write(root + "/boot.3dsx", b"3DSXnew")
        self.assertEqual((rd(self.victim), rd(root + "/boot.3dsx")), (b"keep", b"3DSXnew"))

    def test_write_fails_with_the_menu_error_when_a_folder_is_in_the_way(self):
        root = self.t + "/card/hbmenu"; os.makedirs(root + "/.boot.3dsx.new")
        h = hb.Hbmenu(root, self.t + "/factory", None)
        with self.assertRaises(hb.HbmenuError): h._write(root + "/boot.3dsx", b"3DSXnew")


class SavesRestore(Dir):
    def test_restore_does_not_write_through_a_link_at_the_temp_name(self):
        dest = self.t + "/root/a.sav"; wr(dest, b"old"); self.link(dest + ".restoring")
        src = self.t + "/src"; wr(src, b"saved")
        sv.place_file(dest, src, 5, __import__("hashlib").sha256(b"saved").hexdigest())
        self.assertEqual((rd(self.victim), rd(dest)), (b"keep", b"saved"))

    def test_copy_file_does_not_read_through_a_link(self):
        with self.assertRaises(OSError): sv.copy_file(self.link(self.t + "/l"), self.t + "/out")
        self.assertFalse(os.path.exists(self.t + "/out") and rd(self.t + "/out") == b"keep")

    def test_export_does_not_write_through_a_link_at_the_partial_name(self):
        from saves import archive
        dest = self.t + "/transfer/saves-export.zip"; os.makedirs(self.t + "/transfer"); self.link(dest + ".partial")
        r = archive.export_zip({}, dest)
        self.assertEqual(rd(self.victim), b"keep"); self.assertEqual(r["files"], 0); self.assertTrue(os.path.isfile(dest) and not os.path.islink(dest))


class RescueDisarm(Dir):
    def test_disarm_does_not_truncate_through_a_link(self):
        flag, dis = self.t + "/flag", self.t + "/run/failsafe-disarm"
        wr(flag, b"120\n"); os.makedirs(self.t + "/run"); self.link(dis)
        self.assertIn("disarmed", R.failsafe_verb("disarm", [], flag, dis))
        self.assertEqual(rd(self.victim), b"keep"); self.assertTrue(os.path.isfile(dis) and not os.path.islink(dis))


class RunDirReads(Dir):
    def test_read_mode_ignores_a_link_a_pipe_and_a_huge_file(self):
        wr(self.t + "/real", b"ds\n"); self.link(self.t + "/l", self.t + "/real"); os.mkfifo(self.t + "/pipe"); wr(self.t + "/huge", b"dsi" + b" " * MiB)
        self.assertEqual(rep.read_mode(self.t + "/real"), "ds")
        for n in ("l", "pipe", "huge"): self.assertEqual(rep.read_mode(self.t + "/" + n), "3ds", n)

    def test_ra_token_file_read_refuses_a_link_and_a_pipe(self):
        real = self.t + "/real.json"; wr(real, json.dumps({"user": "ada", "token": "t"}).encode())
        os.makedirs(self.t + "/a"); os.makedirs(self.t + "/b"); os.symlink(real, self.t + "/a/token.json"); os.mkfifo(self.t + "/b/token.json")
        wr(self.t + "/c/token.json", real and rd(real))
        self.assertEqual((ra_mod.Ra(self.t + "/a")._user(), ra_mod.Ra(self.t + "/b")._user(), ra_mod.Ra(self.t + "/c")._user()), (None, None, "ada"))


class CrashSpool(unittest.TestCase):
    def test_an_oversize_event_is_dropped_unread(self):
        g = tc.Rig2(self, "ask")
        g.crash(pad="x" * (2 * MiB))
        self.assertEqual(g.c.ingest(), [])
        self.assertEqual(os.listdir(g.spool), [])


class OtherSettingsRegex(unittest.TestCase):
    """SR-24: settings.xml is the session user's file and root parses it (HomeSync): a well-formed document must not make the language regex run for minutes."""
    def run_child(self, code):
        import subprocess
        mc = os.path.join(HERE, "..", "..", "modes", "common")
        return subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); import othercfg; %s" % (mc, code)], capture_output=True, timeout=20)

    def test_a_long_whitespace_run_before_a_nested_element_is_read_in_linear_time(self):
        r = self.run_child('d = b"<content><console_language>" + b" " * 60000 + b"<a/></console_language></content>"; print(othercfg.lang_read(d))')
        self.assertEqual((r.returncode, r.stdout.strip()), (0, b"None"))

    def test_the_language_still_reads_and_writes(self):
        import othercfg
        d = b"<content>\n    <console_language> 1 </console_language>\n</content>\n"
        self.assertEqual(othercfg.lang_read(d), "en")
        self.assertIn(b"<console_language>3</console_language>", othercfg.lang_put(d, "de"))
        self.assertEqual(othercfg.lang_read(b"<content><console_language>x</console_language></content>"), None)


class GamesAdopt(Dir):
    """SR-25: the USB daemon (root) hands what it installed to the Azahar user; a link the user planted on the way must not make it chown the link's target."""
    def test_adopt_never_chowns_through_a_link(self):
        import games.install as I
        from unittest import mock
        user = self.t + "/azahar"; os.makedirs(user)
        os.makedirs(self.t + "/elsewhere/Nintendo 3DS")
        os.symlink(self.t + "/elsewhere", user + "/sdmc")
        az = I.Azahar(user); tid = "00040000" + "0DEADBEE"
        os.makedirs(az.title_dir(tid), exist_ok=True)
        tik = self.t + "/t.tik"; wr(tik)
        calls = []
        with mock.patch.object(I.os, "geteuid", return_value=0), mock.patch.object(I.os, "chown", side_effect=lambda *a, **k: calls.append((a[0], k.get("follow_symlinks", True)))):
            I._adopt(az, az.title_dir(tid), tik)
        self.assertTrue(calls)
        self.assertEqual([c for c in calls if c[1] is not False], [])

    def test_write_does_not_write_through_a_link_at_the_target_or_the_temp_name(self):
        import games.install as I
        p = self.t + "/t.tik"; wr(p, b"old"); self.link(p + ".eternalos-tmp")
        I._write(p, b"new")
        self.assertEqual((rd(self.victim), rd(p)), (b"keep", b"new"))
        q = self.t + "/u.tik"; self.link(q)
        with self.assertRaises(OSError): I._write(q, b"new")
        self.assertEqual(rd(self.victim), b"keep")


if __name__ == "__main__":
    unittest.main()
