"""A .wuhb (Aroma/wut homebrew bundle) in games/other (games/wuhb.py + games/other.py): unpacked into an installed title like an .rpx, so the Other Menu
lists it with its icon and launches it. Bundles are built by tests/unit/wuhb_fixture.py from our own bytes; malformed and truncated ones are refused."""
import os, shutil, struct, sys, tempfile, unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import wuhb_fixture as F  # noqa: E402
from test_games_other import Base, rpx  # noqa: E402
from games import fmt, other as W, wuhb as B  # noqa: E402

INI = b"[menu]\nlongname=Tiny Tool\nshortname=Tiny\nauthor=Somebody\n"


def tga_of(w, h, bpp, footer=True):
    return W.tga(w, h, bpp, (200, 30, 30))[:-26] + (bytes(8) + b"TRUEVISION-XFILE.\0" if footer else b"")


def bundle(extra=None, ini=INI, code=True):
    files = {"meta/meta.ini": ini, "content/data/level1.bin": b"L1" * 40, "content/readme.txt": b"hi"}
    if code:
        files["code/root.rpx"] = rpx(n=3000)
    files.update(extra or {})
    return F.build(files)


class Reader(Base):
    def wuhb(self, data, name="x.wuhb"):
        p = os.path.join(self.t, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_the_files_of_a_bundle_are_listed_with_sizes(self):
        b = B.Bundle(self.wuhb(bundle()))
        self.assertEqual(sorted(b.files), ["code/root.rpx", "content/data/level1.bin", "content/readme.txt", "meta/meta.ini"])
        self.assertEqual(b.files["content/readme.txt"][1], 2)
        self.assertEqual(b.read("content/data/level1.bin"), b"L1" * 40)
        self.assertEqual(b.read("code/root.rpx"), rpx(n=3000))

    def test_meta_ini_gives_the_name(self):
        m = B.Bundle(self.wuhb(bundle())).meta()
        self.assertEqual((m["longname"], m["shortname"], m["author"]), ("Tiny Tool", "Tiny", "Somebody"))

    def test_a_bundle_without_meta_ini_has_no_name(self):
        self.assertEqual(B.Bundle(self.wuhb(F.build({"code/root.rpx": rpx()}))).meta(), {})

    def test_is_wuhb_checks_the_header_and_refuses_links_and_other_files(self):
        good = self.wuhb(bundle())
        junk = self.wuhb(b"WUHX" + bytes(200), "j.wuhb")
        link = os.path.join(self.t, "l.wuhb")
        os.symlink(good, link)
        self.assertTrue(B.is_wuhb(good))
        self.assertFalse(B.is_wuhb(junk))
        self.assertFalse(B.is_wuhb(link))
        self.assertFalse(B.is_wuhb(os.path.join(self.t, "missing.wuhb")))

    def test_every_truncation_is_refused_or_reads_only_whole_files(self):
        data = bundle()
        for cut in list(range(0, 120, 7)) + [200, 512, 600, len(data) - 200, len(data) - 40, len(data) - 1]:
            p = self.wuhb(data[:cut], "t%d.wuhb" % cut)
            try:
                b = B.Bundle(p)
            except B.WuhbError:
                continue
            for rel in b.files:                                         # accepted: then every listed file lies fully inside the file
                self.assertIsNotNone(b.read(rel), (cut, rel))

    def test_bad_magic_and_header_size_are_refused(self):
        data = bytearray(bundle())
        bad = bytearray(data); bad[:4] = b"WUHX"
        self.assertRaises(B.WuhbError, B.Bundle, self.wuhb(bytes(bad)))
        bad = bytearray(data); struct.pack_into(">I", bad, 4, 0x60)
        self.assertRaises(B.WuhbError, B.Bundle, self.wuhb(bytes(bad)))

    def test_tables_outside_the_file_are_refused(self):
        for off in (8, 24, 40, 56, 72):                                 # an offset field: pushed past the end, and huge
            for v in (len(bundle()) + 4096, 1 << 62):
                bad = bytearray(bundle()); struct.pack_into(">Q", bad, off, v)
                self.assertRaises(B.WuhbError, B.Bundle, self.wuhb(bytes(bad)))

    def test_a_file_that_runs_past_the_end_is_refused(self):
        bad = bytearray(bundle())
        hs, dhto, dhts, dto, dts, fhto, fhts, fto, fts, pof = struct.unpack(">I9Q", bad[4:80])
        struct.pack_into(">Q", bad, fto + 16, 1 << 40)                  # first file entry: its size
        self.assertRaises(B.WuhbError, B.Bundle, self.wuhb(bytes(bad)))

    def test_a_loop_in_the_lists_is_refused(self):
        bad = bytearray(bundle())
        hs, dhto, dhts, dto, dts, fhto, fhts, fto, fts, pof = struct.unpack(">I9Q", bad[4:80])
        struct.pack_into(">I", bad, fto + 4, 0)                         # the first file's next is itself
        self.assertRaises(B.WuhbError, B.Bundle, self.wuhb(bytes(bad)))
        bad = bytearray(bundle())
        struct.pack_into(">I", bad, dto + 12, 0xFFFFFFFF)
        struct.pack_into(">I", bad, dto + 8, 0)                         # the root is its own child
        self.assertRaises(B.WuhbError, B.Bundle, self.wuhb(bytes(bad)))

    def test_names_that_could_leave_the_title_are_refused(self):
        for name in ("..", ".", "a/b", "a\\b", "", "x\0y", "../../etc"):
            with self.assertRaises(B.WuhbError, msg=repr(name)):
                B.Bundle(self.wuhb(F.build({"code/root.rpx": rpx()}, raw_files={name: b"evil"}), "n.wuhb"))
            with self.assertRaises(B.WuhbError, msg=repr(name)):
                B.Bundle(self.wuhb(F.build({"code/root.rpx": rpx()}, raw_dirs={name: 1}), "d.wuhb"))

    def test_too_many_entries_and_too_deep_are_refused(self):
        many = F.build({"content/f%d" % i: b"" for i in range(B.MAX_ENTRIES + 5)})
        self.assertRaises(B.WuhbError, B.Bundle, self.wuhb(many))
        deep = F.build({"/".join(["d"] * (B.MAX_DEPTH + 3)) + "/f": b"x"})
        self.assertRaises(B.WuhbError, B.Bundle, self.wuhb(deep, "deep.wuhb"))

    def test_the_real_bundle_wuhbtool_wrote_is_read(self):
        p = os.environ.get("SAVEPROBE_WUHB")
        if not p or not os.path.isfile(p):
            self.skipTest("SAVEPROBE_WUHB (tests/other/guest/build.sh output) not set")
        b = B.Bundle(p)
        self.assertEqual(sorted(b.files), ["code/root.rpx", "meta/meta.ini"])
        self.assertEqual(b.meta()["longname"], "Save Probe")
        self.assertTrue(W.is_rpx_bytes(b.read("code/root.rpx")[:9]))


class Install(Base):
    def put_wuhb(self, data, name="other/tool.wuhb"):
        return self.put(name, data)

    def test_a_wuhb_installs_as_a_title_with_its_code_content_and_name(self):
        self.put_wuhb(bundle())
        r = self.lib.sync()
        e = list(self.lib.games().values())[0]
        self.assertEqual((e["system"], e["title"], e["homebrew"]), ("other", "Tiny Tool", True))
        self.assertEqual((r["errors"], r["installed"]), ({}, [e["id"]]))
        self.assertEqual(e["install"]["state"], "installed")
        td = self.title_dir(e["install"]["title_id"])
        self.assertEqual(open(os.path.join(td, "code", "root.rpx"), "rb").read(), rpx(n=3000))
        self.assertEqual(open(os.path.join(td, "content", "data", "level1.bin"), "rb").read(), b"L1" * 40)
        for rel in ("code/app.xml", "code/cos.xml", "meta/meta.xml", "meta/iconTex.tga", "meta/bootTvTex.tga", "meta/bootDrcTex.tga", "meta/bootLogoTex.tga"):
            self.assertTrue(os.path.isfile(os.path.join(td, rel)), rel)
        cos = ET.parse(os.path.join(td, "code", "cos.xml")).getroot()
        self.assertEqual(cos.find("argstr").text, "root.rpx")
        meta = ET.parse(os.path.join(td, "meta", "meta.xml")).getroot()
        self.assertEqual(meta.find("longname_en").text, "Tiny Tool")
        self.assertTrue(W.verify(self.mlc, e["id"], e["install"]))

    def test_the_bundles_own_xml_and_ini_never_replace_ours(self):
        self.put_wuhb(bundle({"code/app.xml": b"<evil/>", "code/cos.xml": b"<evil/>", "meta/meta.xml": b"<evil/>"}))
        self.lib.sync()
        e = list(self.lib.games().values())[0]
        td = self.title_dir(e["install"]["title_id"])
        for rel in ("code/app.xml", "code/cos.xml", "meta/meta.xml"):
            self.assertNotIn(b"evil", open(os.path.join(td, rel), "rb").read())
        self.assertFalse(os.path.exists(os.path.join(td, "meta", "meta.ini")))

    def test_the_bundles_icon_is_the_tile_and_the_library_icon(self):
        icon = tga_of(128, 128, 32, footer=False)
        self.put_wuhb(bundle({"meta/iconTex.tga": icon}))
        self.lib.sync()
        e = list(self.lib.games().values())[0]
        td = self.title_dir(e["install"]["title_id"])
        tile = open(os.path.join(td, "meta", "iconTex.tga"), "rb").read()
        self.assertEqual(tile[:len(icon)], icon)
        self.assertTrue(tile.endswith(b"TRUEVISION-XFILE.\0"))              # the menu shows "?" for a tile without the footer
        self.assertTrue(e["icon"])
        png = open(os.path.join(self.lib.state, e["icon"]), "rb").read()
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")

    def test_a_wrong_sized_icon_is_replaced_by_a_generated_one(self):
        self.put_wuhb(bundle({"meta/iconTex.tga": tga_of(64, 64, 32), "meta/bootTvTex.tga": b"junk"}))
        self.lib.sync()
        e = list(self.lib.games().values())[0]
        td = self.title_dir(e["install"]["title_id"])
        self.assertEqual(os.path.getsize(os.path.join(td, "meta", "iconTex.tga")), len(W.tga(128, 128, 32, (0, 0, 0))))
        self.assertEqual(os.path.getsize(os.path.join(td, "meta", "bootTvTex.tga")), len(W.tga(1280, 720, 24, (0, 0, 0))))

    def test_without_a_name_the_file_name_is_the_title(self):
        self.put_wuhb(F.build({"code/root.rpx": rpx()}), "other/Plain Name.wuhb")
        self.lib.sync()
        self.assertEqual(list(self.lib.games().values())[0]["title"], "Plain Name")

    def test_a_bundle_without_root_rpx_is_refused_and_installs_nothing(self):
        self.put_wuhb(bundle(code=False))
        r = self.lib.sync()
        self.assertEqual(list(r["errors"].values()), ["bad_file"])
        self.assertFalse(os.path.exists(os.path.join(self.mlc, "usr")))

    def test_a_root_rpx_that_is_not_an_rpx_is_refused(self):
        self.put_wuhb(bundle({"code/root.rpx": b"not an rpx" * 100}))
        r = self.lib.sync()
        self.assertEqual(list(r["errors"].values()), ["bad_file"])
        self.assertFalse(os.path.exists(os.path.join(self.mlc, "usr")))

    def test_a_malformed_wuhb_is_an_error_and_leaves_no_stage_behind(self):
        self.put_wuhb(bundle()[:300])
        r = self.lib.sync()
        self.assertEqual(list(r["errors"].values()), ["bad_file"])
        self.assertFalse(os.path.exists(os.path.join(self.mlc, "usr")))

    def test_a_hostile_name_writes_nothing_outside_the_title(self):
        before = sorted(os.listdir(self.t))
        data = F.build({"code/root.rpx": rpx()}, raw_files={"../../evil": b"x"})
        self.put_wuhb(data)
        r = self.lib.sync()
        self.assertEqual(list(r["errors"].values()), ["bad_file"])
        self.assertEqual(sorted(os.listdir(self.t)), before)
        self.assertFalse(os.path.exists(os.path.join(self.t, "evil")))

    def test_uninstall_removes_the_title_and_keeps_the_saves(self):
        p = self.put_wuhb(bundle())
        self.lib.sync()
        e = list(self.lib.games().values())[0]
        tid = e["install"]["title_id"]
        save = os.path.join(self.mlc, "usr", "save", tid[:8], tid[8:], "user", "common")
        os.makedirs(save)
        open(os.path.join(save, "counter.txt"), "w").write("3")
        os.remove(p)
        self.lib.sync()
        self.assertFalse(os.path.exists(self.title_dir(tid)))
        self.assertEqual(open(os.path.join(save, "counter.txt")).read(), "3")

    def test_a_changed_bundle_is_installed_again_over_its_own_title(self):
        p = self.put_wuhb(bundle())
        self.lib.sync()
        os.remove(p)
        self.put_wuhb(bundle({"content/readme.txt": b"hello again, longer"}))
        self.lib.sync()
        e = [g for g in self.lib.games().values() if g.get("path")]
        self.assertEqual(len(e), 1)

    def test_inspect_reads_the_name_and_icon_of_a_bundle(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "x.wuhb")
            open(p, "wb").write(bundle({"meta/iconTex.tga": tga_of(128, 128, 32)}))
            r = fmt.inspect(p, "other")
            self.assertEqual((r["title"], r["homebrew"]), ("Tiny Tool", True))
            self.assertEqual(r["icon"][:8], b"\x89PNG\r\n\x1a\n")
            open(p, "wb").write(b"junk")
            self.assertEqual(fmt.inspect(p, "other")["title"], "x")
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
