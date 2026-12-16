"""themes/store.py: package reading, the library (install, list, remove) and the theme extdata writes on a temp Azahar tree."""
import hashlib
import os
import sys
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
from themes import format as F, store as S  # noqa: E402
from themes.errors import ThemesError  # noqa: E402
from themeshelp import get, SENTINEL, UserTree, make_bgm, make_body, make_smdh, sha, u32, write_folder, write_zip  # noqa: E402


def code(fn, *a, **k):
    try:
        fn(*a, **k)
    except ThemesError as e:
        return e.code, e.detail
    return None


class Package(UserTree):
    def test_folder(self):
        write_folder(os.path.join(self.transfer, "themes-in", "Mine"), make_body(), make_bgm(), make_smdh(), b"\x89PNG\r\n\x1a\n" + bytes(20))
        p = S.read_package("themes-in/Mine", self.transfer)
        self.assertEqual((p.name, p.body, p.bgm, p.warnings), ("Mine", make_body(), make_bgm(), []))
        self.assertEqual(p.smdh["name"], "Cool Theme")
        self.assertTrue(p.preview.startswith(b"\x89PNG"))

    def test_zip_top_level_nested_and_case_insensitive(self):
        write_zip(os.path.join(self.transfer, "a.zip"), {"Body_LZ.BIN": make_body(), "BGM.bcstm": make_bgm()})
        write_zip(os.path.join(self.transfer, "b.zip"), {"body_LZ.bin": make_body()}, prefix="MyTheme/")
        a, b = S.read_package("a.zip", self.transfer), S.read_package("b.zip", self.transfer)
        self.assertEqual((a.name, a.bgm, b.name, b.bgm), ("a", make_bgm(), "b", None))

    def test_bad_smdh_is_a_warning_not_a_refusal(self):
        write_folder(os.path.join(self.transfer, "t"), make_body(), smdh=b"junk")
        p = S.read_package("t", self.transfer)
        self.assertEqual((p.smdh, p.warnings), (None, ["bad_smdh"]))

    def test_refusals(self):
        write_folder(os.path.join(self.transfer, "nobody"), None, make_bgm())
        write_folder(os.path.join(self.transfer, "badbody"), b"nope")
        write_folder(os.path.join(self.transfer, "badbgm"), make_body(), b"nope")
        write_zip(os.path.join(self.transfer, "huge.zip"), {"body_LZ.bin": b"\x11" + bytes(F.BODY_MAX + 10)})
        open(os.path.join(self.transfer, "broken.zip"), "wb").write(b"PK\x03\x04 not a zip")
        os.makedirs(os.path.join(self.transfer, "empty"))
        for path, want in (("nobody", ("bad_package", "missing_body")), ("badbody", ("bad_package", "bad_body")), ("badbgm", ("bad_package", "bad_bgm")),
                           ("huge.zip", ("bad_package", "body_too_big")), ("broken.zip", ("bad_package", "bad_archive")),
                           ("empty", ("bad_package", "missing_body")), ("nothere", ("not_found", ""))):
            c = code(S.read_package, path, self.transfer)
            self.assertEqual(c[0], want[0], path)
            if want[1]:
                self.assertEqual(c[1], want[1], path)

    def test_path_must_stay_inside_the_transfer_dir(self):
        os.makedirs(os.path.join(self.t, "outside"))
        write_folder(os.path.join(self.t, "outside", "x"), make_body())
        os.symlink(os.path.join(self.t, "outside"), os.path.join(self.transfer, "link"))
        for bad in ("", ".", "..", "../outside/x", "/etc", os.path.join(self.t, "outside", "x"), "link/x", "a/../../outside/x"):
            self.assertEqual((code(S.read_package, bad, self.transfer) or ("",))[0], "bad_request", bad)


class LibraryCase(UserTree):
    def pkg(self, name="Mine", body=None, bgm=None, smdh=None, preview=None):
        write_folder(os.path.join(self.transfer, name), body or make_body(), bgm, smdh, preview)
        return S.read_package(name, self.transfer)

    def ids(self):
        return sorted(os.listdir(self.lib)) if os.path.isdir(self.lib) else []


class Install(LibraryCase):
    def test_install_and_list(self):
        L = S.Library(self.lib)
        m, already = L.install(self.pkg(bgm=make_bgm(), smdh=make_smdh(), preview=b"\x89PNG\r\n\x1a\n"), now=1700000000)
        self.assertFalse(already)
        self.assertEqual((m["id"], m["name"], m["author"], m["description"]), ("cool-theme", "Cool Theme", "Tester", "A test theme"))
        self.assertEqual((m["body_size"], m["bgm_size"], m["added"], m["preview"]), (len(make_body()), len(make_bgm()), 1700000000, True))
        self.assertEqual(self.ids(), ["cool-theme"])
        self.assertEqual(sorted(os.listdir(os.path.join(self.lib, "cool-theme"))), ["bgm.bcstm", "body_LZ.bin", "info.smdh", "preview.png", "theme.json"])
        self.assertEqual(L.list(), [m])
        self.assertEqual(get(L.path("cool-theme", "body_LZ.bin")), make_body())

    def test_cache_hash_covers_the_bgm_flag_fix(self):
        L = S.Library(self.lib)
        m, _ = L.install(self.pkg(body=make_body(bgm_flag=0), bgm=make_bgm()))
        self.assertEqual(m["sha256"], sha(F.with_bgm_flag(make_body(bgm_flag=0))))
        m2, _ = L.install(self.pkg("Other", body=make_body(bgm_flag=0)))
        self.assertEqual(m2["sha256"], sha(make_body(bgm_flag=0)))

    def test_same_content_is_already_and_same_name_new_content_gets_a_suffix(self):
        L = S.Library(self.lib)
        a, _ = L.install(self.pkg("Mine"))
        b, already = L.install(self.pkg("Mine"))
        self.assertEqual((b["id"], already), (a["id"], True))
        c, already = L.install(self.pkg("Mine", body=make_body(fill=0x42)))
        self.assertEqual((c["id"], already), (a["id"] + "-2", False))
        self.assertEqual(self.ids(), ["mine", "mine-2"])

    def test_name_becomes_a_safe_slug(self):
        L = S.Library(self.lib)
        for n, want in (("Hello World!!", "hello-world"), ("..", "theme"), ("  ", "theme"), ("Ünï", "n"), ("A" * 200, "a" * 48)):
            self.assertEqual(S.slug(n), want, n)

    def test_failed_install_leaves_no_trace(self):
        L = S.Library(self.lib)
        os.makedirs(self.lib)
        with unittest.mock.patch.object(S.os, "replace", side_effect=OSError(28, "full")), self.assertRaises(ThemesError):
            L.install(self.pkg())
        self.assertEqual(self.ids(), [])
        L.install(self.pkg())
        self.assertEqual(self.ids(), ["mine"])

    def test_stale_tmp_dirs_never_list(self):
        os.makedirs(os.path.join(self.lib, ".tmp-x"))
        os.makedirs(os.path.join(self.lib, "not-a-theme"))
        self.assertEqual(S.Library(self.lib).list(), [])

    def test_library_full(self):
        L = S.Library(self.lib, max_themes=2)
        L.install(self.pkg("a", body=make_body(fill=1)))
        L.install(self.pkg("b", body=make_body(fill=2)))
        self.assertEqual(code(L.install, self.pkg("c", body=make_body(fill=3))), ("library_full", ""))
        self.assertEqual(L.install(self.pkg("a", body=make_body(fill=1)))[1], True)  # an identical one is still answered


class Remove(LibraryCase):
    def setUp(self):
        super().setUp()
        self.L = S.Library(self.lib)
        self.a = self.L.install(self.pkg("a", body=make_body(fill=1)))[0]["id"]
        self.b = self.L.install(self.pkg("b", body=make_body(fill=2)))[0]["id"]

    def test_remove_one(self):
        self.assertEqual(self.L.remove(self.a)["id"], self.a)
        self.assertEqual(self.ids(), [self.b])
        self.assertEqual(code(self.L.get, self.a)[0], "not_found")

    def test_empty_and_odd_ids_remove_nothing(self):
        keep = self.tree()
        open(os.path.join(self.lib, "stray.txt"), "w").write("x")
        before = sorted(os.listdir(self.lib))
        for bad in ("", " ", ".", "..", "/", "../themes", "a/..", "a/", "a/b", "/etc", "A", "a\x00", None, 5, ["a"], "-x", "a" * 70):
            c = code(self.L.remove, bad)
            self.assertEqual((c or ("",))[0], "bad_request", repr(bad))
        self.assertEqual(sorted(os.listdir(self.lib)), before)
        self.assertEqual(self.tree(), keep)

    def test_unknown_id_and_empty_library(self):
        self.assertEqual(code(self.L.remove, "nope")[0], "not_found")
        self.assertEqual(code(S.Library(os.path.join(self.t, "none")).remove, "nope")[0], "not_found")
        self.assertFalse(os.path.exists(os.path.join(self.t, "none")))
        self.assertEqual(self.ids(), [self.a, self.b])

    def test_only_directories_with_our_theme_json_are_removed(self):
        os.makedirs(os.path.join(self.lib, "foreign"))
        open(os.path.join(self.lib, "foreign", "precious.txt"), "w").write("x")
        self.assertEqual(code(self.L.remove, "foreign")[0], "not_found")
        self.assertTrue(os.path.exists(os.path.join(self.lib, "foreign", "precious.txt")))

    def test_symlinked_entry_is_refused_and_its_target_kept(self):
        outside = os.path.join(self.t, "outside")
        write_folder(outside, make_body())
        open(os.path.join(outside, "theme.json"), "w").write("{}")
        os.symlink(outside, os.path.join(self.lib, "evil"))
        self.assertEqual(code(self.L.remove, "evil")[0], "not_found")
        self.assertTrue(os.path.exists(os.path.join(outside, "body_LZ.bin")))

    def test_remove_never_touches_extdata(self):
        keep = self.tree()
        self.L.remove(self.a)
        self.assertEqual(self.tree(), keep)


class ExtdataCase(UserTree):
    def ext(self):
        return S.find_extdata(self.user)

    def other_files_same(self, before, changed):
        after = self.tree()
        for k, v in before.items():
            if os.path.basename(k) not in changed:
                self.assertEqual(after[k], v, k)
        return after


class FindExtdata(ExtdataCase):
    def test_found_and_region_is_taken_from_home_extdata_id(self):
        e = self.ext()
        self.assertTrue(e.theme_dir.endswith(self.THEME + "/user") and e.savedata.endswith(self.HOME + "/user/SaveData.dat"))

    def test_every_region(self):
        for home, th in (("00000082", "000002cc"), ("00000098", "000002ce"), ("000000a9", "000002cf")):
            import shutil
            shutil.rmtree(os.path.join(self.user, "sdmc"))
            hu = os.path.join(self.user, os.path.dirname(os.path.dirname(os.path.relpath(self.home_user, self.user))), home, "user")
            tu = os.path.join(os.path.dirname(os.path.dirname(hu)), th, "user")
            os.makedirs(hu)
            os.makedirs(tu)
            open(os.path.join(hu, "SaveData.dat"), "wb").write(bytes(0x2CB0))
            self.assertTrue(S.find_extdata(self.user).theme_dir.endswith(th + "/user"), th)

    def test_no_home_and_no_theme_extdata(self):
        os.remove(os.path.join(self.home_user, "SaveData.dat"))
        self.assertEqual(code(S.find_extdata, self.user)[0], "no_home")
        self.assertEqual(code(S.find_extdata, os.path.join(self.t, "nowhere"))[0], "no_home")
        self.write(self.home_user, "SaveData.dat", bytes(0x2CB0))
        import shutil
        shutil.rmtree(os.path.dirname(self.theme_user))
        self.assertEqual(code(S.find_extdata, self.user)[0], "no_theme_extdata")
        self.assertFalse(os.path.exists(os.path.dirname(self.theme_user)))   # never fabricated


class WriteSingle(ExtdataCase):
    def test_single(self):
        before = self.tree()
        body, bgm = make_body(), make_bgm()
        self.ext().write_single(body, bgm)
        b, g = self.rd(self.theme_user, "BodyCache.bin"), self.rd(self.theme_user, "BgmCache.bin")
        self.assertEqual((len(b), b[:len(body)], b[len(body):]), (0x150000, body, bytes(0x150000 - len(body))))
        self.assertEqual((len(g), g[:len(bgm)], g[len(bgm):]), (0x337000, bgm, bytes(0x337000 - len(bgm))))
        m = self.rd(self.theme_user, "ThemeManage.bin")
        self.assertEqual((len(m), u32(m, 8), u32(m, 0xC), m[0x20:]), (0x800, len(body), len(bgm), bytes([SENTINEL]) * (0x800 - 0x20)))
        sd = self.rd(self.home_user, "SaveData.dat")
        self.assertEqual(sd, F.patch_savedata(bytes([0xA5]) * 0x2CB0, "single"))
        self.other_files_same(before, {"BodyCache.bin", "BgmCache.bin", "ThemeManage.bin", "SaveData.dat"})
        self.assertEqual(get(self.by), b"user save, never touched")
        self.assertEqual(self.ext().state()["mode"], "single")
        self.assertEqual(sorted(os.listdir(self.theme_user)), ["BgmCache.bin", "BodyCache.bin", "ThemeManage.bin"])

    def test_no_bgm_clears_the_bgm_cache_and_size(self):
        self.write(self.theme_user, "BgmCache.bin", b"\x07" * 0x337000)
        self.ext().write_single(make_body(), None)
        self.assertEqual(self.rd(self.theme_user, "BgmCache.bin"), bytes(0x337000))
        self.assertEqual(u32(self.rd(self.theme_user, "ThemeManage.bin"), 0xC), 0)

    def test_missing_cache_files_are_created_at_the_right_size(self):
        os.remove(os.path.join(self.theme_user, "BodyCache.bin"))
        os.remove(os.path.join(self.theme_user, "ThemeManage.bin"))
        self.ext().write_single(make_body(), None)
        self.assertEqual(os.path.getsize(os.path.join(self.theme_user, "BodyCache.bin")), 0x150000)
        self.assertEqual(os.path.getsize(os.path.join(self.theme_user, "ThemeManage.bin")), 0x800)

    def test_oversize_input_is_refused_before_any_write(self):
        before = self.tree()
        self.assertEqual(code(self.ext().write_single, bytes(0x150001), None)[0], "bad_package")
        self.assertEqual(code(self.ext().write_single, make_body(), bytes(0x337001))[0], "bad_package")
        self.assertEqual(self.tree(), before)

    def test_write_error_before_the_commit_changes_nothing(self):
        before = self.tree()
        os.makedirs(os.path.join(self.theme_user, "ThemeManage.bin.new"))   # the temp file cannot be created: a failure after the cache temps were written
        with self.assertRaises(ThemesError) as c:
            self.ext().write_single(make_body(), make_bgm())
        self.assertIn(c.exception.code, ("io", "no_space"))
        os.rmdir(os.path.join(self.theme_user, "ThemeManage.bin.new"))
        self.assertEqual(self.tree(), before)
        self.assertEqual(sorted(os.listdir(self.theme_user)), ["BgmCache.bin", "BodyCache.bin", "ThemeManage.bin"])

    def test_savedata_is_written_last(self):
        order = []
        real = os.replace
        with unittest.mock.patch.object(S.os, "replace", side_effect=lambda a, b: (order.append(os.path.basename(b)), real(a, b))[1]):
            self.ext().write_single(make_body(), make_bgm())
        self.assertEqual(order[-1], "SaveData.dat")
        self.assertEqual(order[-2], "ThemeManage.bin")

    def test_odd_savedata_is_refused_untouched(self):
        self.write(self.home_user, "SaveData.dat", bytes(100))
        before = self.tree()
        self.assertEqual(code(self.ext().write_single, make_body(), None)[0], "no_home")
        self.assertEqual(self.tree(), before)

    def test_mode_and_owner_are_kept(self):
        os.chmod(os.path.join(self.theme_user, "BodyCache.bin"), 0o640)
        self.ext().write_single(make_body(), None)
        self.assertEqual(os.stat(os.path.join(self.theme_user, "BodyCache.bin")).st_mode & 0o777, 0o640)


class WriteShuffle(ExtdataCase):
    ITEMS = [(make_body(fill=1), make_bgm(fill=1)), (make_body(fill=2), None), (make_body(fill=3), make_bgm(fill=3))]

    def test_shuffle(self):
        before = self.tree()
        self.ext().write_shuffle(self.ITEMS)
        rd = self.rd(self.theme_user, "BodyCache_rd.bin")
        self.assertEqual(len(rd), 10 * 0x150000)
        for i, (body, bgm) in enumerate(self.ITEMS):
            self.assertEqual(rd[i * 0x150000:i * 0x150000 + len(body)], body)
            self.assertEqual(rd[i * 0x150000 + len(body):(i + 1) * 0x150000], bytes(0x150000 - len(body)))
            g = self.rd(self.theme_user, "BgmCache_%02d.bin" % i)
            self.assertEqual((len(g), g[:len(bgm or b"")], g.count(0) >= len(g) - len(bgm or b"")), (0x337000, bgm or b"", True))
        for i in range(3, 10):
            self.assertEqual(self.rd(self.theme_user, "BgmCache_%02d.bin" % i), bytes(0x337000))
        self.assertEqual(rd[3 * 0x150000:], bytes(7 * 0x150000))
        m = self.rd(self.theme_user, "ThemeManage.bin")
        self.assertEqual([u32(m, 8), u32(m, 0xC)] + [u32(m, 0x338 + 4 * i) for i in range(4)], [0, 0] + [len(b) for b, _ in self.ITEMS] + [0])
        self.assertEqual([u32(m, 0x360 + 4 * i) for i in range(4)], [len(make_bgm()), 0, len(make_bgm()), 0])
        sd = self.rd(self.home_user, "SaveData.dat")
        self.assertEqual(sd, F.patch_savedata(bytes([0xA5]) * 0x2CB0, "shuffle", 3))
        self.other_files_same(before, {"BodyCache_rd.bin", "ThemeManage.bin", "SaveData.dat"} | {"BgmCache_%02d.bin" % i for i in range(10)})
        self.assertEqual(self.ext().state()["mode"], "shuffle")

    def test_count_limits(self):
        before = self.tree()
        for items in ([], self.ITEMS[:1], self.ITEMS * 4):
            self.assertEqual(code(self.ext().write_shuffle, items)[0], "bad_request", len(items))
        self.assertEqual(self.tree(), before)


class ResetAndHashes(ExtdataCase):
    def test_reset_restores_default_and_zeroes_caches(self):
        self.ext().write_single(make_body(), make_bgm())
        self.ext().reset()
        sd = self.rd(self.home_user, "SaveData.dat")
        self.assertEqual((sd[0x13B8:0x13C0], sd[0x141B]), (bytes(8), 0))
        self.assertEqual(self.rd(self.theme_user, "BodyCache.bin"), bytes(0x150000))
        self.assertEqual(self.rd(self.theme_user, "BgmCache.bin"), bytes(0x337000))
        m = self.rd(self.theme_user, "ThemeManage.bin")
        self.assertEqual((u32(m, 8), u32(m, 0xC)), (0, 0))
        self.assertEqual(self.ext().state()["mode"], "default")

    def test_reset_after_shuffle_zeroes_the_shuffle_caches(self):
        self.ext().write_shuffle(WriteShuffle.ITEMS)
        self.ext().reset()
        self.assertEqual(self.rd(self.theme_user, "BodyCache_rd.bin"), bytes(10 * 0x150000))
        self.assertEqual(self.rd(self.theme_user, "BgmCache_00.bin"), bytes(0x337000))

    def test_active_hashes_single_and_shuffle(self):
        self.assertEqual(self.ext().active_hashes(), {"mode": "default", "hashes": []})
        self.ext().write_single(make_body(), make_bgm())
        self.assertEqual(self.ext().active_hashes(), {"mode": "single", "hashes": [sha(make_body())]})
        self.ext().write_shuffle(WriteShuffle.ITEMS)
        self.assertEqual(self.ext().active_hashes(), {"mode": "shuffle", "hashes": [sha(b) for b, _ in WriteShuffle.ITEMS]})

    def test_active_hashes_with_a_lying_size_does_not_crash(self):
        m = bytearray(self.rd(self.theme_user, "ThemeManage.bin"))
        m[8:12] = (0xFFFFFFF0).to_bytes(4, "little")
        self.write(self.theme_user, "ThemeManage.bin", bytes(m))
        self.ext().active_hashes()


if __name__ == "__main__":
    unittest.main()
