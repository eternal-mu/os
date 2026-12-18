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


class OwnedWrites(unittest.TestCase):
    """Root writers in the session user's tree: what they create or replace ends up owned by the session user, never root. The chown is injected, so no real root is needed."""
    USER = (1000, 1000)

    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="owned-"); self.addCleanup(__import__("shutil").rmtree, self.t, True)
        self.calls = []

    def fchown(self, fd, u, g): self.calls.append(("file", u, g))
    def lchown(self, p, u, g): self.calls.append((os.path.relpath(p, self.t), u, g))

    def test_a_new_file_is_handed_to_the_owner_with_the_wanted_mode(self):
        p = self.t + "/config"
        safeio.write_atomic(p, b"x", mode=0o644, owner=self.USER, chown=self.fchown)
        self.assertEqual((rd(p), os.stat(p).st_mode & 0o777, self.calls), (b"x", 0o644, [("file", 1000, 1000)]))

    def test_a_replaced_root_file_is_handed_to_the_owner_not_kept_as_root(self):
        p = self.t + "/config"; open(p, "wb").write(b"old"); os.chmod(p, 0o640)
        safeio.write_atomic(p, b"new", owner=self.USER, chown=self.fchown)
        self.assertEqual((rd(p), os.stat(p).st_mode & 0o777, self.calls), (b"new", 0o640, [("file", 1000, 1000)]))

    def test_no_owner_keeps_the_old_one(self):
        p = self.t + "/config"; open(p, "wb").write(b"old")
        safeio.write_atomic(p, b"new", chown=self.fchown)
        self.assertEqual(self.calls, [("file", os.stat(p).st_uid, os.stat(p).st_gid)])   # as before: the replaced file's owner

    def test_a_refused_chown_leaves_the_old_file_and_no_temp(self):
        p = self.t + "/config"; open(p, "wb").write(b"old")
        def deny(fd, u, g): raise PermissionError("no")
        with self.assertRaises(OSError): safeio.write_atomic(p, b"new", owner=self.USER, chown=deny)
        self.assertEqual((rd(p), os.listdir(self.t)), (b"old", ["config"]))

    def test_a_link_at_the_name_is_never_written_or_chowned(self):
        v = self.t + "/victim"; open(v, "wb").write(b"keep"); p = self.t + "/config"; os.symlink(v, p)
        with self.assertRaises(OSError): safeio.write_atomic(p, b"new", owner=self.USER, chown=self.fchown)
        self.assertEqual((rd(v), self.calls), (b"keep", []))

    def test_makedirs_owned_hands_only_the_new_folders_down(self):
        os.mkdir(self.t + "/have")
        safeio.makedirs_owned(self.t + "/have/a/b", self.USER, chown=self.lchown)
        self.assertEqual((os.path.isdir(self.t + "/have/a/b"), self.calls), (True, [("have/a", 1000, 1000), ("have/a/b", 1000, 1000)]))
        self.calls.clear(); safeio.makedirs_owned(self.t + "/have/a/b", self.USER, chown=self.lchown)
        self.assertEqual(self.calls, [])

    def test_tree_owner_is_the_nearest_existing_folders_owner_unless_that_is_root(self):
        st = os.stat(self.t)
        want = None if st.st_uid == 0 else (st.st_uid, st.st_gid)
        self.assertEqual(safeio.tree_owner(self.t + "/not/yet/there/config"), want)
        self.assertEqual(safeio.tree_owner(self.t + "/config"), want)


class HomeSyncOwner(th.Base):
    """sysbridge (root) rewriting a home's file: the file ends up the session user's, even when a root run left it root's."""
    def test_atomic_hands_the_file_to_the_session_user(self):
        f = self.make(); calls = []
        f.fb.owner, f.fb.fchown = (1000, 1000), lambda fd, u, g: calls.append((u, g))
        p = self.tmp + "/home.cfg"; open(p, "wb").write(b"old"); os.chmod(p, 0o640)
        f._atomic(p, b"new")
        self.assertEqual((rd(p), calls, os.stat(p).st_mode & 0o777), (b"new", [(1000, 1000)], 0o640))
