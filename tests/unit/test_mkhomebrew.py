"""tests/guest/mkhomebrew.py: the DS-mode test title is unchanged, and the "dsi" option writes a DSi-mode title with a banner that
tools/dsi-import accepts (headless case b of docs/ds-dsi-applets.md section 1 imports it as a Menu tile)."""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "guest")); sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "tools"))
import mkhomebrew as mk, dsi_import as di


class Homebrew(unittest.TestCase):
    def test_ds_title_is_the_old_512_byte_header_one(self):
        r = mk.build()
        self.assertEqual((len(r), r[0x12], r[0x84]), (0x10000, 0, 0)); self.assertEqual(int.from_bytes(r[0x84:0x88], "little"), 0x200)   # 64 KiB: melonDS refuses a cart under 4 KiB

    def test_dsi_title_has_dsi_unit_code_header_and_banner(self):
        r = mk.build(dsi=True)
        self.assertEqual(r[0x12], 3); self.assertGreaterEqual(len(r), 0x1000)
        self.assertEqual(int.from_bytes(r[0x15E:0x160], "little"), mk.crc16(r[:0x15E]))
        bo = int.from_bytes(r[0x68:0x6C], "little"); b = r[bo:bo + 0x840]
        self.assertEqual(len(b), 0x840); self.assertEqual(int.from_bytes(b[2:4], "little"), mk.crc16(b[0x20:0x840]))
        self.assertEqual(b[0x240:0x240 + 28].decode("utf-16-le"), "EternalOS Test")
        for off, size in ((0x20, 4), (0x30, 4)):                       # both payloads sit inside the file
            o, _, _, n = (int.from_bytes(r[off + i * 4: off + i * 4 + 4], "little") for i in range(4)); self.assertLessEqual(o + n, len(r))

    def test_dsi_title_imports_as_a_eternalos_tile(self):
        t = di.tile_copy(mk.build(dsi=True), "ZDHB")
        self.assertEqual((t[0x0C:0x10], t[0x230:0x234]), (b"ZDHB", b"BHDZ"))

    def test_ds_title_is_refused_as_a_tile(self):
        with self.assertRaises(di.ImportError_): di.tile_copy(mk.build() + bytes(0x1000), "ZDHB")


if __name__ == "__main__": unittest.main()
