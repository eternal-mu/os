"""games/install.py: install a decrypted cart or CIA into an Azahar user dir, verify it from disk, delete the source only after, uninstall
only what we installed. Destructive paths (delete_source, uninstall) were written first. Synthetic homebrew only (tests/guest/mkcart.py, ciahelp.py)."""
import hashlib, os, shutil, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "guest"))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import mkcart  # noqa: E402
from ciahelp import make_cia  # noqa: E402
from games import install as I  # noqa: E402

TID = 0x0004000000DD0001
Z = "0" * 32


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.user = os.path.join(self.t, "azahar")
        self.root = os.path.join(self.t, "games")
        os.makedirs(os.path.join(self.root, "3ds"))
        self.az = I.Azahar(self.user)

    def tearDown(self):
        shutil.rmtree(self.t)

    def put(self, name, data):
        p = os.path.join(self.root, "3ds", name)
        open(p, "wb").write(data)
        return p

    def title_dir(self, tid="0004000000dd0001"):
        return os.path.join(self.user, "sdmc", "Nintendo 3DS", Z, Z, "title", tid[:8], tid[8:])

    def tickets(self):
        d = os.path.join(self.user, "nand", "dbs", "ticket.db")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []


class InstallCart(Base):
    def test_cart_installs_as_sd_title_with_tmd_app_ticket(self):
        src = self.put("a.3ds", mkcart.cart(TID))
        rec = I.install(self.az, src, {})
        self.assertEqual(rec["title_id"], "0004000000DD0001")
        c = os.path.join(self.title_dir(), "content")
        self.assertEqual(sorted(os.listdir(c)), ["00000000.app", "00000000.tmd"])
        app = open(os.path.join(c, "00000000.app"), "rb").read()
        self.assertEqual(app[0x100:0x104], b"NCCH")
        self.assertEqual(rec["contents"][0]["sha256"], hashlib.sha256(app).hexdigest())
        self.assertEqual(rec["contents"][0]["size"], len(app))
        self.assertEqual(self.tickets(), ["0004000000DD0001.0004DEADBEEF0001.tik"])
        self.assertTrue(I.verify(self.az, rec))
        self.assertTrue(os.path.exists(src), "install alone never deletes the source")

    def test_cia_installs_directly(self):
        src = self.put("b.cia", make_cia("0004000000dd0002", b"x" * 100))
        rec = I.install(self.az, src, {})
        self.assertEqual(rec["title_id"], "0004000000DD0002")
        self.assertEqual(open(os.path.join(self.title_dir("0004000000dd0002"), "content", "00000000.app"), "rb").read(), b"x" * 100)
        self.assertTrue(I.verify(self.az, rec))

    def test_encrypted_and_unknown_are_refused_and_nothing_written(self):
        enc = bytearray(mkcart.cart(TID)); enc[0x200 + 0x188 + 7] = 0          # NoCrypto cleared
        for name, data, why in (("e.3ds", bytes(enc), "encrypted"), ("z.3ds", b"", "bad_file"), ("j.3ds", b"\x01" * 4096, "bad_file")):
            with self.assertRaises(I.InstallError) as cm:
                I.install(self.az, self.put(name, data), {})
            self.assertEqual(cm.exception.reason, why, name)
        self.assertFalse(os.path.exists(os.path.join(self.user, "sdmc")))

    def test_truncated_cart_is_incomplete(self):
        c = mkcart.cart(TID)
        with self.assertRaises(I.InstallError) as cm:
            I.install(self.az, self.put("t.3ds", c[:len(c) - 0x400]), {})
        self.assertEqual(cm.exception.reason, "incomplete")
        self.assertFalse(os.path.exists(self.title_dir()))

    def test_only_application_titles(self):
        with self.assertRaises(I.InstallError) as cm:
            I.install(self.az, self.put("s.cia", make_cia("0004001000021300")), {})     # a system-application id
        self.assertEqual(cm.exception.reason, "unsupported_title")
        with self.assertRaises(I.InstallError):
            I.install(self.az, self.put("m.cia", make_cia("00040130" "00003802")), {})  # an LLE sysmodule
        self.assertFalse(os.path.exists(os.path.join(self.user, "sdmc")))

    def test_conflict_with_a_title_we_did_not_install_is_refused(self):
        d = os.path.join(self.title_dir(), "content"); os.makedirs(d)
        open(os.path.join(d, "00000000.app"), "wb").write(b"someone else's")
        open(os.path.join(d, "00000000.tmd"), "wb").write(b"tmd")
        with self.assertRaises(I.InstallError) as cm:
            I.install(self.az, self.put("a.3ds", mkcart.cart(TID)), {})
        self.assertEqual(cm.exception.reason, "conflict")
        self.assertEqual(open(os.path.join(d, "00000000.app"), "rb").read(), b"someone else's")

    def test_identical_unowned_title_is_adopted(self):
        src = self.put("a.3ds", mkcart.cart(TID))
        rec = I.install(self.az, src, {})
        again = I.install(self.az, src, {})            # nobody owns it any more, but the content is identical
        self.assertEqual(again["contents"], rec["contents"])

    def test_reinstall_keeps_the_save(self):
        src = self.put("a.3ds", mkcart.cart(TID))
        rec = I.install(self.az, src, {})
        save = os.path.join(self.title_dir(), "data"); os.makedirs(save)
        open(os.path.join(save, "00000001.sav"), "wb").write(b"my progress")
        new = self.put("a2.3ds", mkcart.cart(TID, payload=b"\x07" * 0x400))
        rec2 = I.install(self.az, new, {rec["title_id"]: rec})
        self.assertNotEqual(rec2["contents"], rec["contents"])
        self.assertEqual(open(os.path.join(save, "00000001.sav"), "rb").read(), b"my progress")
        self.assertTrue(I.verify(self.az, rec2))
        self.assertEqual([n for n in os.listdir(os.path.dirname(self.title_dir())) if n != "0004000000dd0001"[8:]], [])

    def test_uninstall_then_reinstall_keeps_the_save(self):
        src = self.put("a.3ds", mkcart.cart(TID))
        rec = I.install(self.az, src, {})
        save = os.path.join(self.title_dir(), "data"); os.makedirs(save)
        open(os.path.join(save, "00000001.sav"), "wb").write(b"progress")
        self.assertTrue(I.uninstall(self.az, rec, {rec["title_id"]: rec}))
        self.assertFalse(os.path.exists(os.path.join(self.title_dir(), "content")))
        self.assertEqual(self.tickets(), [])
        I.install(self.az, src, {})
        self.assertEqual(open(os.path.join(save, "00000001.sav"), "rb").read(), b"progress")


class VerifyAndDeleteSource(Base):
    def setUp(self):
        super().setUp()
        self.src = self.put("a.3ds", mkcart.cart(TID))
        self.snap = I.snapshot(self.src)
        self.rec = I.install(self.az, self.src, {})

    def test_verified_source_is_deleted(self):
        self.assertTrue(I.delete_source(self.root, "3ds/a.3ds", self.snap, self.az, self.rec))
        self.assertFalse(os.path.exists(self.src))

    def test_verify_fails_when_content_is_missing_short_or_changed(self):
        app = os.path.join(self.title_dir(), "content", "00000000.app")
        data = open(app, "rb").read()
        for bad in (None, data[:-1], data[:-1] + b"\x01"):
            if bad is None: os.unlink(app)
            else: open(app, "wb").write(bad)
            self.assertFalse(I.verify(self.az, self.rec))
            self.assertFalse(I.delete_source(self.root, "3ds/a.3ds", self.snap, self.az, self.rec))
            self.assertTrue(os.path.exists(self.src), "source must survive a failed verify")

    def test_verify_fails_without_the_ticket(self):
        for f in self.tickets():
            os.unlink(os.path.join(self.user, "nand", "dbs", "ticket.db", f))
        self.assertFalse(I.verify(self.az, self.rec))
        self.assertFalse(I.delete_source(self.root, "3ds/a.3ds", self.snap, self.az, self.rec))
        self.assertTrue(os.path.exists(self.src))

    def test_garbage_records_never_verify(self):
        for rec in (None, {}, {"title_id": ""}, {"title_id": "0004000000DD0001"}, {"title_id": "0004000000DD0001", "contents": []},
                    {"title_id": "../../x", "contents": [{"id": 0, "size": 1, "sha256": "0"}]}):
            self.assertFalse(I.verify(self.az, rec), rec)
            self.assertFalse(I.delete_source(self.root, "3ds/a.3ds", self.snap, self.az, rec), rec)
        self.assertTrue(os.path.exists(self.src))

    def test_source_changed_since_the_snapshot_is_kept(self):
        open(self.src, "ab").write(b"more bytes still being copied")
        self.assertFalse(I.delete_source(self.root, "3ds/a.3ds", self.snap, self.az, self.rec))
        self.assertTrue(os.path.exists(self.src))

    def test_bad_paths_delete_nothing(self):
        other = os.path.join(self.t, "outside.3ds"); open(other, "wb").write(b"keep")
        os.symlink(other, os.path.join(self.root, "3ds", "link.3ds"))
        for rel in ("", ".", "..", "3ds", "3ds/", "3ds/missing.3ds", "../outside.3ds", "/etc/passwd", "3ds/../../outside.3ds", "3ds/link.3ds", "3ds/\0x"):
            self.assertFalse(I.delete_source(self.root, rel, I.snapshot(self.src), self.az, self.rec), rel)
        self.assertFalse(I.delete_source("", "3ds/a.3ds", self.snap, self.az, self.rec))
        self.assertFalse(I.delete_source(os.path.join(self.t, "nodir"), "3ds/a.3ds", self.snap, self.az, self.rec))
        self.assertTrue(os.path.exists(other) and os.path.exists(self.src))
        self.assertTrue(os.path.islink(os.path.join(self.root, "3ds", "link.3ds")))

    def test_a_directory_is_never_deleted(self):
        d = os.path.join(self.root, "3ds", "sub"); os.makedirs(d)
        self.assertFalse(I.delete_source(self.root, "3ds/sub", I.snapshot(d), self.az, self.rec))
        self.assertTrue(os.path.isdir(d))

    def test_snapshot_of_nothing_is_none(self):
        self.assertIsNone(I.snapshot(os.path.join(self.root, "nope")))
        self.assertIsNone(I.snapshot(os.path.join(self.root, "3ds")))


class Uninstall(Base):
    def setUp(self):
        super().setUp()
        self.rec = I.install(self.az, self.put("a.3ds", mkcart.cart(TID)), {})
        self.owned = {self.rec["title_id"]: self.rec}

    def test_owned_title_is_removed_with_its_ticket(self):
        self.assertTrue(I.uninstall(self.az, self.rec, self.owned))
        self.assertFalse(os.path.exists(os.path.join(self.title_dir(), "content")))
        self.assertEqual(self.tickets(), [])

    def test_not_in_the_index_is_never_uninstalled(self):
        sysapp = make_cia("0004001000021300", b"settings applet stand-in")
        src = self.put("sys.cia", sysapp)
        import install_cias  # the tools/ installer: the way the image installs its own titles
        install_cias.install(self.user + "-n", src)
        d = os.path.join(self.user, "nand", Z, "title", "00040010", "00021300", "content")
        os.makedirs(os.path.dirname(d)); shutil.copytree(os.path.join(self.user + "-n", Z, "title", "00040010", "00021300", "content"), d)
        fake = {"title_id": "0004001000021300", "contents": [{"id": 0, "size": 1, "sha256": "0" * 64}]}
        self.assertFalse(I.uninstall(self.az, fake, self.owned))
        self.assertFalse(I.uninstall(self.az, fake, {fake["title_id"]: fake}), "system category is never ours")
        self.assertTrue(os.path.isdir(d))

    def test_unowned_application_title_is_kept(self):
        other = I.install(self.az, self.put("o.cia", make_cia("0004000000dd0009", b"o")), {})
        self.assertFalse(I.uninstall(self.az, other, self.owned))                  # owned has only the first title
        self.assertTrue(I.verify(self.az, other))

    def test_title_changed_on_disk_since_we_installed_it_is_kept(self):
        app = os.path.join(self.title_dir(), "content", "00000000.app")
        open(app, "ab").write(b"an update installed by something else")
        self.assertFalse(I.uninstall(self.az, self.rec, self.owned))
        self.assertTrue(os.path.exists(app))

    def test_empty_and_bad_input(self):
        for rec in (None, {}, {"title_id": ""}, {"title_id": "0004000000DD0001"}, {"title_id": "../../..", "contents": [{"id": 0, "size": 0, "sha256": ""}]},
                    {"title_id": "0004000000DD0001", "contents": []}):
            self.assertFalse(I.uninstall(self.az, rec, self.owned), rec)
        self.assertFalse(I.uninstall(self.az, self.rec, {}))
        self.assertFalse(I.uninstall(self.az, self.rec, None))
        self.assertTrue(I.verify(self.az, self.rec))

    def test_already_gone_is_not_an_error(self):
        self.assertTrue(I.uninstall(self.az, self.rec, self.owned))
        self.assertTrue(I.uninstall(self.az, self.rec, self.owned))


if __name__ == "__main__":
    unittest.main()
