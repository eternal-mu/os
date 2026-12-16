"""themes/format.py: LZ11, body / BGM / SMDH validation, ThemeManage.bin and SaveData.dat fields (docs/themes.md section 1)."""
import os
import struct
import sys
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
from themes import format as F  # noqa: E402
from themes.errors import ThemesError  # noqa: E402
from themeshelp import SAVEDATA_SIZE, SENTINEL, body_raw, lz11_literals, make_bgm, make_body, make_smdh, u32  # noqa: E402


def code(fn, *a):
    try:
        fn(*a)
    except ThemesError as e:
        return e.code, e.detail
    return None


class Lz11(unittest.TestCase):
    def test_short_match(self):
        self.assertEqual(F.lz11_decompress(bytes.fromhex("11 0C 00 00 10 61 62 63 80 02")), b"abcabcabcabc")

    def test_three_byte_match(self):
        self.assertEqual(F.lz11_decompress(bytes.fromhex("11 21 00 00 40 61 00 F0 00")), b"a" * 33)

    def test_literals_round_trip(self):
        raw = bytes(range(200))
        self.assertEqual(F.lz11_decompress(lz11_literals(raw)), raw)
        self.assertEqual(F.lz11_decompress(F.lz11_store(raw)), raw)

    def test_store_matches_installer_framing(self):
        self.assertEqual(F.lz11_store(b"abcdefghij"), b"\x11\x0a\x00\x00" + b"\x00abcdefgh" + b"\x00ij")

    def test_damage_is_refused(self):
        for bad in (b"", b"\x11", b"\x10\x04\x00\x00\x00abcd", bytes.fromhex("11 0C 00 00 10 61 62 63 80"),
                    bytes.fromhex("11 0C 00 00 10 61 62 63 80 05"), b"\x11\x10\x00\x00\x00abc"):
            self.assertEqual((code(F.lz11_decompress, bad) or ("",))[0], "bad_package", bad.hex())

    def test_declared_size_is_capped(self):
        self.assertEqual((code(F.lz11_decompress, b"\x11\xff\xff\xff\x00a") or ("",))[0], "bad_package")


class Body(unittest.TestCase):
    def test_valid(self):
        r = F.validate_body(make_body(bgm_flag=1))
        self.assertEqual((r["size"], r["bgm_flag"]), (0x400, 1))
        self.assertEqual(F.validate_body(make_body(bgm_flag=0))["bgm_flag"], 0)

    def test_refused(self):
        cases = {"empty": b"", "not lz11": b"\x10" + make_body()[1:], "too big": make_body(size=0x151000),
                 "version": lz11_literals(b"\x02\0\0\0" + body_raw()[4:]), "short": lz11_literals(b"\1\0\0\0" + bytes(20)),
                 "top draw": make_body(top=4), "bottom draw 2": make_body(bottom=2), "bottom draw 4": make_body(bottom=4)}
        for n, d in cases.items():
            c = code(F.validate_body, d)
            self.assertIsNotNone(c, n)
            self.assertEqual(c[0], "bad_package", n)
        self.assertEqual(code(F.validate_body, make_body(size=0x151000))[1], "body_too_big")
        self.assertEqual(code(F.validate_body, b"")[1], "missing_body")

    def test_flag_set_when_bgm_shipped(self):
        b0 = make_body(bgm_flag=0)
        b1 = F.with_bgm_flag(b0)
        raw = F.lz11_decompress(b1)
        self.assertEqual(raw[5], 1)
        self.assertEqual(raw[:5] + raw[6:], body_raw(bgm_flag=0)[:5] + body_raw(bgm_flag=0)[6:])
        same = make_body(bgm_flag=1)
        self.assertEqual(F.with_bgm_flag(same), same)

    def test_flag_fix_that_overflows_the_cache_is_refused(self):
        b = make_body(bgm_flag=0)
        with unittest.mock.patch.object(F, "BODY_MAX", len(b) - 1):
            self.assertEqual(code(F.with_bgm_flag, b), ("bad_package", "body_too_big"))


class BgmSmdh(unittest.TestCase):
    def test_bgm(self):
        F.validate_bgm(make_bgm())
        for d, det in ((b"", "bad_bgm"), (b"RIFF" + bytes(100), "bad_bgm"), (make_bgm(F.BGM_MAX + 1), "bgm_too_big"), (b"CSTM", "bad_bgm")):
            self.assertEqual(code(F.validate_bgm, d), ("bad_package", det))
        F.validate_bgm(make_bgm(F.BGM_MAX))

    def test_smdh(self):
        self.assertEqual(F.parse_smdh(make_smdh()), {"name": "Cool Theme", "description": "A test theme", "author": "Tester"})

    def test_smdh_english_first_japanese_fallback(self):
        d = bytearray(make_smdh(name="Jp"))
        d[8 + 0x200:8 + 0x200 + 0x80] = bytes(0x80)
        self.assertEqual(F.parse_smdh(bytes(d))["name"], "Jp")

    def test_bad_smdh(self):
        for d in (b"", b"SMDH" + bytes(10), bytes(0x36C0), b"XXXX" + make_smdh()[4:]):
            self.assertEqual(code(F.parse_smdh, d), ("bad_package", "bad_smdh"))


class Manage(unittest.TestCase):
    OLD = bytes([SENTINEL]) * 0x800

    def test_single_fields(self):
        m = F.build_manage(self.OLD, "single", [0x1234], [0x5678])
        self.assertEqual(len(m), 0x800)
        self.assertEqual([u32(m, o) for o in (0, 4, 8, 0xC, 0x10, 0x14, 0x18, 0x1C)], [1, 0, 0x1234, 0x5678, 0xFF, 1, 0xFF, 0x200])
        self.assertEqual(m[0x20:], self.OLD[0x20:])

    def test_single_without_bgm_zeroes_the_bgm_size(self):
        self.assertEqual(u32(F.build_manage(self.OLD, "single", [10], [0]), 0xC), 0)

    def test_shuffle_fields(self):
        m = F.build_manage(self.OLD, "shuffle", [100, 200, 300], [0, 5, 6])
        self.assertEqual((u32(m, 8), u32(m, 0xC)), (0, 0))
        self.assertEqual([u32(m, 0x338 + 4 * i) for i in range(10)], [100, 200, 300] + [0] * 7)
        self.assertEqual([u32(m, 0x360 + 4 * i) for i in range(10)], [0, 5, 6] + [0] * 7)
        self.assertEqual(m[0x20:0x338], self.OLD[0x20:0x338])
        self.assertEqual(m[0x388:], self.OLD[0x388:])

    def test_missing_or_odd_old_file_gives_a_clean_one(self):
        for old in (None, b"", b"x" * 100):
            m = F.build_manage(old, "single", [1], [2])
            self.assertEqual((len(m), u32(m, 8)), (0x800, 1))
            self.assertEqual(m[0x20:0x338], bytes(0x318))

    def test_bad_arguments(self):
        for a in (("single", [1, 2], [1, 2]), ("shuffle", [1], [1]), ("shuffle", [1] * 11, [1] * 11), ("single", [], []), ("bogus", [1], [1])):
            self.assertEqual(code(F.build_manage, self.OLD, *a)[0], "bad_request", a)

    def test_reset(self):
        m = F.reset_manage(F.build_manage(self.OLD, "shuffle", [1, 2], [3, 4]))
        self.assertEqual([u32(m, o) for o in (8, 0xC)], [0, 0])
        self.assertEqual(m[0x338:0x388], bytes(0x50))
        self.assertEqual(len(m), 0x800)
        self.assertEqual(len(F.reset_manage(None)), 0x800)


class SaveData(unittest.TestCase):
    OLD = bytes([0xA5]) * SAVEDATA_SIZE

    def outside_same(self, new):
        self.assertEqual((len(new), new[:0x13B8], new[0x1426:]), (SAVEDATA_SIZE, self.OLD[:0x13B8], self.OLD[0x1426:]))

    def test_single(self):
        s = F.patch_savedata(self.OLD, "single")
        self.outside_same(s)
        self.assertEqual(s[0x13B8:0x13C0], struct.pack("<IBBBB", 0xFF, 0, 3, 0, 0))
        self.assertEqual(s[0x13C0:0x1410], bytes(0x50))
        self.assertEqual(s[0x141B], 0)

    def test_shuffle(self):
        s = F.patch_savedata(self.OLD, "shuffle", 3)
        self.outside_same(s)
        self.assertEqual(s[0x13B8:0x13C0], bytes(8))
        ents = [s[0x13C0 + 8 * i:0x13C8 + 8 * i] for i in range(10)]
        self.assertEqual(ents[:3], [struct.pack("<IBBBB", i, 0, 3, 0, 0) for i in range(3)])
        self.assertEqual(ents[3:], [bytes(8)] * 7)
        self.assertEqual(s[0x1410:0x141B], bytes([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 0]))
        self.assertEqual((s[0x141B], s[0x141C:0x1426]), (1, bytes(range(10))))

    def test_shuffle_count_range(self):
        for n in (0, 1, 11, -1):
            self.assertEqual(code(F.patch_savedata, self.OLD, "shuffle", n)[0], "bad_request", n)

    def test_short_or_missing_file_is_refused_not_invented(self):
        for old in (None, b"", bytes(0x1425)):
            self.assertEqual(code(F.patch_savedata, old, "single")[0], "no_home")

    def test_reset(self):
        s = F.reset_savedata(F.patch_savedata(self.OLD, "shuffle", 4))
        self.outside_same(s)
        self.assertEqual((s[0x13B8:0x13C0], s[0x13C0:0x1410], s[0x141B]), (bytes(8), bytes(0x50), 0))


class State(unittest.TestCase):
    def test_modes(self):
        sd, mg = bytes(SAVEDATA_SIZE), bytes(0x800)
        self.assertEqual(F.theme_state(mg, sd)["mode"], "default")
        m1 = F.build_manage(mg, "single", [10], [20])
        self.assertEqual(F.theme_state(m1, F.patch_savedata(sd, "single")), {"mode": "single", "body_sizes": [10], "bgm_sizes": [20]})
        m2 = F.build_manage(mg, "shuffle", [1, 2], [3, 4])
        self.assertEqual(F.theme_state(m2, F.patch_savedata(sd, "shuffle", 2)), {"mode": "shuffle", "body_sizes": [1, 2], "bgm_sizes": [3, 4]})

    def test_builtin_or_dlc_selection_is_other(self):
        sd = bytearray(SAVEDATA_SIZE)
        sd[0x13B8:0x13C0] = struct.pack("<IBBBB", 2, 0, 1, 0, 0)
        self.assertEqual(F.theme_state(bytes(0x800), bytes(sd))["mode"], "other")
        sd[0x13B8:0x13C0] = struct.pack("<IBBBB", 7, 0, 2, 0, 0)
        self.assertEqual(F.theme_state(bytes(0x800), bytes(sd))["mode"], "other")


if __name__ == "__main__":
    unittest.main()
