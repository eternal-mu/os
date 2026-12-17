"""Other homebrew in the games library (games/other.py): an .rpx under games/other is indexed with a stable id, installed as a title in the user's
mlc01 so the Other Menu shows a tile for it, verified, and removed again without touching its saves. Synthetic .rpx bytes only: no Nintendo or
third-party content, no commercial title (docs/spikes/other-other-menu.md)."""
import os, re, shutil, struct, sys, tempfile, unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
from games import fmt, index as X, other as W  # noqa: E402
from games.library import Library  # noqa: E402


def rpx(extra=b"", n=2000):
    """The ELF identification an RPX carries (big-endian 32-bit, OSABI 0xCA, ABI version 0xFE) and padding."""
    return bytes([0x7F, 0x45, 0x4C, 0x46, 1, 2, 1, 0xCA, 0xFE]) + bytes(7) + (b"%d" % n) * 3 + extra + bytes(n)


def tga_dims(p):
    with open(p, "rb") as f:
        h = f.read(18)
    return struct.unpack_from("<HH", h, 12)[0], struct.unpack_from("<HH", h, 12)[1], h[16], h[2], os.path.getsize(p)


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.storage, self.user = os.path.join(self.t, "eternalos"), os.path.join(self.t, "azahar")
        self.mlc = os.path.join(self.storage, "system", "other", "mlc01")
        os.makedirs(os.path.join(self.storage, "games", "other"))
        os.makedirs(os.path.join(self.mlc, "sys", "title", "00050010", "10040100", "code"))   # the user's firmware is there (an empty stand-in)
        self.clock = [1000.0]
        self.lib = Library(self.storage, self.user, now=lambda: self.clock[0], settle=0, log=lambda m: None)

    def tearDown(self):
        shutil.rmtree(self.t)

    def put(self, rel, data):
        p = os.path.join(self.storage, "games", rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def title_dir(self, tid):
        return os.path.join(self.mlc, "usr", "title", tid[:8], tid[8:])


class Detect(unittest.TestCase):
    def test_rpx_recognised_by_its_header_only(self):
        d = tempfile.mkdtemp()
        try:
            good, elf, junk = (os.path.join(d, n) for n in ("a.rpx", "b.rpx", "c.rpx"))
            open(good, "wb").write(rpx())
            open(elf, "wb").write(b"\x7fELF\x01\x02\x01\x00" + bytes(100))    # an ordinary ELF is not an RPX
            open(junk, "wb").write(b"hello" * 100)
            self.assertTrue(W.is_rpx(good))
            self.assertFalse(W.is_rpx(elf))
            self.assertFalse(W.is_rpx(junk))
            self.assertFalse(W.is_rpx(os.path.join(d, "missing.rpx")))
        finally:
            shutil.rmtree(d)

    def test_title_id_is_in_the_homebrew_range_and_follows_the_game_id(self):
        a, b = W.title_id("0123456789abcdef"), W.title_id("0123456789abcdef")
        self.assertEqual(a, b)
        self.assertRegex(a, r"^00050000dc[0-9a-f]{6}$")
        self.assertNotEqual(a, W.title_id("fedcba9876543210"))

    def test_icon_and_boot_textures_have_the_sizes_the_menu_requires(self):
        d = tempfile.mkdtemp()
        try:
            W.write_title(os.path.join(d, "t"), "0123456789abcdef", "Hello Homebrew", "hello.rpx", rpx())
            m = os.path.join(d, "t", "meta")
            self.assertEqual(tga_dims(os.path.join(m, "iconTex.tga")), (128, 128, 32, 2, 18 + 128 * 128 * 4 + 26))
            self.assertEqual(tga_dims(os.path.join(m, "bootTvTex.tga")), (1280, 720, 24, 2, 18 + 1280 * 720 * 3 + 26))
            self.assertEqual(tga_dims(os.path.join(m, "bootDrcTex.tga")), (854, 480, 24, 2, 18 + 854 * 480 * 3 + 26))
            self.assertEqual(tga_dims(os.path.join(m, "bootLogoTex.tga")), (170, 42, 32, 2, 18 + 170 * 42 * 4 + 26))
            for n in ("iconTex", "bootTvTex", "bootDrcTex", "bootLogoTex"):      # the system titles' textures end in the TGA 2.0 footer; the menu shows a "?" tile without it
                self.assertTrue(open(os.path.join(m, n + ".tga"), "rb").read().endswith(b"\0" * 8 + b"TRUEVISION-XFILE.\0"))
        finally:
            shutil.rmtree(d)


class Sync(Base):
    def test_a_new_rpx_is_indexed_as_other_and_installed(self):
        self.put("other/hello.rpx", rpx())
        r = self.lib.sync()
        g = list(self.lib.games().values())
        self.assertEqual(len(g), 1)
        e = g[0]
        self.assertEqual((e["system"], e["homebrew"], e["title"]), ("other", True, "hello"))
        self.assertEqual(r["installed"], [e["id"]])
        tid = e["install"]["title_id"]
        self.assertEqual((e["install"]["state"], tid), ("installed", W.title_id(e["id"])))
        td = self.title_dir(tid)
        for rel in ("code/app.xml", "code/cos.xml", "code/hello.rpx", "meta/meta.xml", "meta/iconTex.tga", "meta/bootTvTex.tga", "meta/bootDrcTex.tga",
                    "meta/bootLogoTex.tga"):
            self.assertTrue(os.path.isfile(os.path.join(td, rel)), rel)
        self.assertTrue(os.path.isdir(os.path.join(td, "content")))                   # Other's scanner wants code, content and meta
        self.assertEqual(open(os.path.join(td, "code", "hello.rpx"), "rb").read(), rpx())

    def test_the_xml_names_the_title_and_the_rpx(self):
        self.put("other/My Game.rpx", rpx())
        self.lib.sync()
        e = next(iter(self.lib.games().values()))
        td = self.title_dir(e["install"]["title_id"])
        app, cos, meta = (ET.parse(os.path.join(td, p)).getroot() for p in ("code/app.xml", "code/cos.xml", "meta/meta.xml"))
        for r in (app, meta):
            self.assertEqual(r.find("title_id").text, e["install"]["title_id"].upper())
        self.assertEqual(app.find("app_type").text, "80000000")                        # a game title: the menu lists it
        self.assertEqual(meta.find("longname_en").text, "My Game")
        self.assertEqual(meta.find("shortname_en").text, "My Game")
        self.assertEqual(cos.find("argstr").text, "My Game.rpx")

    def test_a_title_name_is_xml_escaped(self):
        self.put("other/a <b> & c.rpx", rpx())
        self.lib.sync()
        e = next(iter(self.lib.games().values()))
        meta = ET.parse(os.path.join(self.title_dir(e["install"]["title_id"]), "meta", "meta.xml")).getroot()
        self.assertEqual(meta.find("longname_en").text, "a <b> & c")

    def test_the_id_is_stable_across_rename_and_move(self):
        p = self.put("other/one.rpx", rpx())
        self.lib.sync()
        e1 = next(iter(self.lib.games().values()))
        os.makedirs(os.path.join(self.storage, "games", "other", "sub"))
        os.rename(p, os.path.join(self.storage, "games", "other", "sub", "two.rpx"))
        self.lib.sync()
        gs = list(self.lib.games().values())
        self.assertEqual(len(gs), 1)
        self.assertEqual((gs[0]["id"], gs[0]["install"]["title_id"]), (e1["id"], e1["install"]["title_id"]))
        self.assertEqual(os.listdir(os.path.join(self.mlc, "usr", "title", "00050000")), [e1["install"]["title_id"][8:]])

    def test_a_second_sync_changes_nothing(self):
        self.put("other/hello.rpx", rpx())
        self.lib.sync()
        e = next(iter(self.lib.games().values()))
        meta = os.path.join(self.title_dir(e["install"]["title_id"]), "meta", "meta.xml")
        m1 = os.stat(meta).st_mtime_ns
        r = self.lib.sync()
        self.assertEqual((r["added"], r["changed"], r["installed"], r["errors"]), ([], [], [], {}))
        self.assertEqual(os.stat(meta).st_mtime_ns, m1)

    def test_a_deleted_installed_title_is_put_back(self):
        self.put("other/hello.rpx", rpx())
        self.lib.sync()
        e = next(iter(self.lib.games().values()))
        shutil.rmtree(self.title_dir(e["install"]["title_id"]))
        r = self.lib.sync()
        self.assertEqual(r["installed"], [e["id"]])
        self.assertTrue(os.path.isfile(os.path.join(self.title_dir(e["install"]["title_id"]), "code", "hello.rpx")))

    def test_the_source_stays_after_install(self):
        p = self.put("other/hello.rpx", rpx())
        self.lib.sync()
        self.assertTrue(os.path.isfile(p))

    def test_a_file_that_is_not_an_rpx_is_an_error_and_installs_nothing(self):
        self.put("other/bad.rpx", b"not an rpx at all" * 50)
        r = self.lib.sync()
        self.assertEqual(list(r["errors"].values()), ["bad_file"])
        self.assertFalse(os.path.exists(os.path.join(self.mlc, "usr")))

    def test_without_the_users_firmware_nothing_is_installed_and_it_is_not_an_error(self):
        shutil.rmtree(os.path.join(self.storage, "system"))
        self.put("other/hello.rpx", rpx())
        r = self.lib.sync()
        self.assertEqual((r["installed"], r["errors"]), ([], {}))
        self.assertFalse(os.path.exists(os.path.join(self.storage, "system")))      # no store is created for it
        os.makedirs(os.path.join(self.mlc, "sys", "title"))                          # Connect copies the firmware: the next sync installs
        r = self.lib.sync()
        self.assertEqual(len(r["installed"]), 1)

    def test_a_source_that_leaves_uninstalls_its_title_but_keeps_the_saves(self):
        p = self.put("other/hello.rpx", rpx())
        self.lib.sync()
        e = next(iter(self.lib.games().values()))
        tid = e["install"]["title_id"]
        save = os.path.join(self.mlc, "usr", "save", tid[:8], tid[8:], "user", "80000001")
        os.makedirs(save)
        open(os.path.join(save, "score.sav"), "wb").write(b"1234")
        os.unlink(p)
        self.lib.sync()
        self.assertEqual(self.lib.games(), {})
        self.assertFalse(os.path.exists(self.title_dir(tid)))
        self.assertEqual(open(os.path.join(save, "score.sav"), "rb").read(), b"1234")

    def test_installing_the_same_title_again_keeps_the_saves(self):
        p = self.put("other/hello.rpx", rpx())
        self.lib.sync()
        tid = next(iter(self.lib.games().values()))["install"]["title_id"]
        save = os.path.join(self.mlc, "usr", "save", tid[:8], tid[8:], "user", "common")
        os.makedirs(save)
        with open(os.path.join(save, "counter.txt"), "wb") as f: f.write(b"3")
        os.unlink(p)
        self.lib.sync()
        self.put("other/hello.rpx", rpx())
        self.lib.sync()
        self.assertTrue(os.path.isdir(self.title_dir(tid)))
        with open(os.path.join(save, "counter.txt"), "rb") as f: self.assertEqual(f.read(), b"3")

    def test_a_title_it_did_not_install_is_never_overwritten_or_removed(self):
        self.put("other/hello.rpx", rpx())
        gid = X.game_id(os.path.join(self.storage, "games", "other", "hello.rpx"))
        td = self.title_dir(W.title_id(gid))
        os.makedirs(os.path.join(td, "code"))
        open(os.path.join(td, "code", "theirs.bin"), "wb").write(b"x")
        r = self.lib.sync()
        self.assertEqual(list(r["errors"].values()), ["conflict"])
        self.assertTrue(os.path.isfile(os.path.join(td, "code", "theirs.bin")))
        os.unlink(os.path.join(self.storage, "games", "other", "hello.rpx"))
        self.lib.sync()
        self.assertTrue(os.path.isfile(os.path.join(td, "code", "theirs.bin")))

    def test_remove_uninstalls_drops_the_entry_and_deletes_the_file(self):
        p = self.put("other/hello.rpx", rpx())
        self.lib.sync()
        e = next(iter(self.lib.games().values()))
        self.assertTrue(self.lib.remove(e["id"]))
        self.assertEqual(self.lib.games(), {})
        self.assertFalse(os.path.exists(p))
        self.assertFalse(os.path.exists(self.title_dir(e["install"]["title_id"])))
        self.lib.sync()
        self.assertEqual(self.lib.games(), {})

    def test_other_games_get_no_3ds_home_tile_and_no_3ds_install(self):
        self.put("other/hello.rpx", rpx())
        r = self.lib.sync()
        self.assertEqual(r["forwarders"].get("errors"), {})
        self.assertFalse(os.path.exists(os.path.join(self.user, "sdmc")))

    def test_a_running_other_is_told_to_refresh_on_install_and_removal_only(self):
        calls = []
        self.lib.other_changed = lambda: calls.append(1)
        p = self.put("other/hello.rpx", rpx())
        self.lib.sync()
        self.assertEqual(len(calls), 1)
        self.lib.sync()
        self.assertEqual(len(calls), 1)                    # nothing changed: no rescan
        os.unlink(p)
        self.lib.sync()
        self.assertEqual(len(calls), 2)
        os.makedirs(os.path.join(self.storage, "games", "ds"))
        self.put("ds/x.nds", bytes(1024))
        self.lib.sync()
        self.assertEqual(len(calls), 2)                    # a DS game is not Other's business

    def test_a_failing_refresh_never_fails_the_sync(self):
        import games.other as GW
        old = GW.refresh_running
        GW.refresh_running = lambda *a: (_ for _ in ()).throw(RuntimeError("boom"))
        try:
            self.put("other/hello.rpx", rpx())
            self.assertEqual(len(self.lib.sync()["installed"]), 1)
        finally:
            GW.refresh_running = old

    def test_the_other_systems_still_index_alongside(self):
        os.makedirs(os.path.join(self.storage, "games", "ds"))
        self.put("ds/x.nds", bytes(1024))
        self.put("other/hello.rpx", rpx())
        self.lib.sync()
        self.assertEqual(sorted(e["system"] for e in self.lib.games().values()), ["ds", "other"])

    def test_inspect_gives_the_file_name_as_title(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "Some Tool.rpx")
            open(p, "wb").write(rpx())
            r = fmt.inspect(p, "other")
            self.assertEqual((r["title"], r["homebrew"]), ("Some Tool", True))
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
