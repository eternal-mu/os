"""SR-16: root writes into folders the emulator user owns (docs/security-review.md). A temp name the emulator planted as a link must never be written through."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modes", "common"))
import guestcfg as g  # noqa: E402
import homesync as hs  # noqa: E402
import safeio  # noqa: E402
import test_homesync as th  # noqa: E402


def rd(p):
    with open(p, "rb") as f: return f.read()


class WriteAtomic(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="safeio-"); self.addCleanup(__import__("shutil").rmtree, self.t, True)
        self.victim = self.t + "/victim"; open(self.victim, "wb").write(b"keep")
        self.path = self.t + "/f.bin"; open(self.path, "wb").write(b"old"); os.chmod(self.path, 0o640)

    def test_replaces_and_keeps_the_mode(self):
        safeio.write_atomic(self.path, b"new")
        self.assertEqual((rd(self.path), os.stat(self.path).st_mode & 0o777), (b"new", 0o640))
        self.assertEqual([n for n in os.listdir(self.t) if n.endswith(".eternalos-tmp")], [])

    def test_a_planted_link_at_the_temp_name_is_not_followed(self):
        os.symlink(self.victim, self.path + ".eternalos-tmp")
        safeio.write_atomic(self.path, b"new")
        self.assertEqual((rd(self.victim), rd(self.path)), (b"keep", b"new"))

    def test_a_planted_dangling_link_is_not_followed(self):
        os.symlink(self.t + "/created-by-root", self.path + ".eternalos-tmp")
        safeio.write_atomic(self.path, b"new")
        self.assertFalse(os.path.exists(self.t + "/created-by-root")); self.assertEqual(rd(self.path), b"new")

    def test_a_directory_at_the_temp_name_fails_safe(self):
        os.mkdir(self.path + ".eternalos-tmp")
        with self.assertRaises(OSError): safeio.write_atomic(self.path, b"new")
        self.assertEqual(rd(self.path), b"old")

    def test_a_new_file_gets_the_given_mode(self):
        p = self.t + "/new"; safeio.write_atomic(p, b"x", mode=0o600)
        self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)


class HomesyncWrite(th.Base):
    def test_atomic_does_not_write_through_a_planted_link(self):
        h = self.make(); victim = self.tmp + "/victim"; open(victim, "wb").write(b"keep")
        path = self.tmp + "/file.bin"; open(path, "wb").write(b"old")
        os.symlink(victim, path + ".eternalos-tmp")
        h._atomic(path, b"new")
        self.assertEqual((rd(victim), rd(path)), (b"keep", b"new"))


class FirstbootWork(th.Base):
    def test_work_copy_write_does_not_write_through_a_planted_link(self):
        h = self.make(); victim = self.tmp + "/victim"; open(victim, "wb").write(b"keep")
        path = self.tmp + "/storage/state/ds/firmware.bin"; os.makedirs(os.path.dirname(path)); open(path, "wb").write(b"old")
        os.symlink(victim, path + ".eternalos-tmp")
        h.fb._write_work(path, b"new", None)
        self.assertEqual((rd(victim), rd(path)), (b"keep", b"new"))


class PspConfig(unittest.TestCase):
    def test_ini_write_does_not_write_through_a_planted_link(self):
        import psphome
        t = tempfile.mkdtemp(prefix="psp-"); self.addCleanup(__import__("shutil").rmtree, t, True)
        victim = t + "/victim"; open(victim, "wb").write(b"keep"); path = t + "/ppsspp.ini"
        os.symlink(victim, path + ".tmp")
        psphome.write_config(path, {}, {})
        self.assertEqual(rd(victim), b"keep"); self.assertTrue(os.path.isfile(path) and not os.path.islink(path))


if __name__ == "__main__":
    unittest.main()
