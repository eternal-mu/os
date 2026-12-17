"""The 3DS HOME banner of the settings app says "EternalOS Settings" beside the Fold, and every EternalOS applet shows the Fold icon, not the old parent mark.
The forwarders keep the banner without text (assets/banner/fold.bnr): "EternalOS Settings" on a game's tile would be wrong."""
import struct
import sys
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/brand/fold3d"))
import geometry  # noqa: E402

LIMIT = 512 * 1024      # HOME refuses a larger CGFX


def lz11(d):
    """Nintendo LZ11 (the banner's CGFX is stored so): 0x11, 24-bit size, then flag bytes of 8 literal/reference items."""
    assert d[0] == 0x11
    size = int.from_bytes(d[1:4], "little"); i, out = 4, bytearray()
    while len(out) < size:
        flags = d[i]; i += 1
        for bit in range(8):
            if len(out) >= size:
                break
            if not flags & (0x80 >> bit):
                out.append(d[i]); i += 1; continue
            a = d[i]
            if a >> 4 == 0:
                n = ((a & 15) << 4 | d[i + 1] >> 4) + 0x11; disp = (d[i + 1] & 15) << 8 | d[i + 2]; i += 3
            elif a >> 4 == 1:
                n = ((a & 15) << 12 | d[i + 1] << 4 | d[i + 2] >> 4) + 0x111; disp = (d[i + 2] & 15) << 8 | d[i + 3]; i += 4
            else:
                n = (a >> 4) + 1; disp = (a & 15) << 8 | d[i + 1]; i += 2
            for _ in range(n):
                out.append(out[-disp - 1])
    return bytes(out)


def cgfx(name):
    d = (ROOT / "assets/banner" / name).read_bytes()
    assert d[:4] == b"CBMD"
    return lz11(d[struct.unpack_from("<I", d, 8)[0]:])


def animated_bones(c):
    """Names of the bones the CANM animates (its member DICT: 16-byte nodes after a 12-byte header, name offsets relative to the field)."""
    d = c.find(b"DICT", c.find(b"CANM"))
    n = struct.unpack_from("<I", c, d + 8)[0]
    names = []
    for k in range(1, n + 1):
        o = d + 12 + 16 * k
        a = o + 8 + struct.unpack_from("<i", c, o + 8)[0]
        names.append(c[a:c.index(b"\0", a)].decode())
    return names


def bone_billboard_modes(c, name=b"title"):
    """BillboardMode of every bone called `name` (pycgfx's Bone struct: name ref, 7 ints, 9 + 36 floats, then the mode at +212). A bone is the object a
    name reference's neighbouring data reference points at, when that object's own first field points back at the name."""
    modes, a = [], -1
    while (a := c.find(name + b"\0", a + 1)) >= 0:
        for p in range(0, len(c) - 8, 4):
            if p + struct.unpack_from("<i", c, p)[0] != a:
                continue
            obj = p + 4 + struct.unpack_from("<i", c, p + 4)[0]
            if 0 <= obj <= len(c) - 224 and obj + struct.unpack_from("<i", c, obj)[0] == a:
                modes.append(struct.unpack_from("<i", c, obj + 212)[0])
    return modes


BILLBOARD_SCREEN = 3     # pycgfx BillboardMode.Screen: the bone faces HOME's camera, so the spinning Fold cannot turn the text (proven on the RG DS 2026-12-17)


class Banner(unittest.TestCase):
    def test_title_bone_is_billboarded_to_the_screen(self):
        """Variant A of the e2e banner check: the committed settings banner is built with TITLE_FIX=billboard, so the text stays still while the logo turns."""
        self.assertEqual(bone_billboard_modes(cgfx("settings.bnr")), [BILLBOARD_SCREEN])

    def test_build_defaults_to_the_billboard_fix(self):
        self.assertIn('${TITLE_FIX:-billboard}', (ROOT / "tools/banner/build.sh").read_text())

    def test_title_text_is_never_animated(self):
        """The text stays put: only the Fold's two slabs have animation tracks, the title bone has none."""
        self.assertEqual(sorted(animated_bones(cgfx("settings.bnr"))), ["deck", "lid"])

    def test_settings_banner_has_the_title_texture_and_the_animation_within_the_home_limit(self):
        c = cgfx("settings.bnr")
        self.assertLessEqual(len(c), LIMIT)
        self.assertEqual(c[:4], b"CGFX")
        self.assertIn(b"CANM", c)
        self.assertIn(b"title", c)

    def test_forwarder_banner_has_no_title(self):
        c = cgfx("fold.bnr")
        self.assertIn(b"CANM", c)
        self.assertNotIn(b"title", c)

    def test_builds_stage_the_right_banner(self):
        self.assertIn("assets/banner/settings.bnr", (ROOT / "settings-app/3ds/build.sh").read_text())
        self.assertNotIn("fold.bnr", (ROOT / "settings-app/3ds/build.sh").read_text())
        self.assertIn("assets/banner/fold.bnr", (ROOT / "forwarder/build.sh").read_text())


class Title(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.im = Image.open(ROOT / "assets/banner/title.png").convert("RGBA")

    def test_texture_is_a_power_of_two_the_plane_shows_one_to_one(self):
        w, h = self.im.size
        self.assertTrue(all(n & (n - 1) == 0 and n <= 256 for n in (w, h)), self.im.size)
        left, width, centre = geometry.TITLE_PX
        self.assertLessEqual(width, w)
        self.assertGreaterEqual(left + width, 380)

    def test_text_is_inside_the_plane_and_the_screen_clear_of_the_status_strips(self):
        left, width, centre = geometry.TITLE_PX
        x0, y0, x1, y1 = self.im.getchannel("A").point(lambda v: 255 if v > 20 else 0).getbbox()
        self.assertLessEqual(x1, width, "the plane would crop the text")
        self.assertLessEqual(left + x1, 392, "the text keeps a margin to the screen's right edge")
        top, bottom = centre - self.im.size[1] // 2 + y0, centre - self.im.size[1] // 2 + y1
        self.assertGreaterEqual(top, 30); self.assertLessEqual(bottom, 210)

    def test_two_lines_readable_at_one_to_one(self):
        # "EternalOS" and "Settings" are separate rows of ink; the small line's capital is at least 14 px tall, the wordmark's at least 30.
        a = self.im.getchannel("A").point(lambda v: 255 if v > 100 else 0)
        rows = [any(a.getpixel((x, y)) for x in range(a.width)) for y in range(a.height)]
        runs, start = [], None
        for y, on in enumerate(rows + [False]):
            if on and start is None: start = y
            if not on and start is not None: runs.append((start, y)); start = None
        self.assertEqual(len(runs), 2, runs)
        self.assertGreaterEqual(runs[0][1] - runs[0][0], 30)
        self.assertGreaterEqual(runs[1][1] - runs[1][0], 14)

    def test_fold_clears_the_title_in_every_frame(self):
        # HOME_SHIFT moves the Fold's centre; its widest frame (148 px at HOME's scale) must end left of the title with room for a gap.
        left = geometry.TITLE_PX[0]
        widest, centre_px = 148, 193
        self.assertLessEqual(centre_px + geometry.HOME_SHIFT * geometry.HOME_PX + widest / 2 + 8, left + 6)


class Icons(unittest.TestCase):
    """The Fold's tile is dark; the old parent tile was pale lavender. Every applet's default icon is the Fold."""
    def corner(self, path):
        im = Image.open(ROOT / path).convert("RGB")
        return im.getpixel((1, 1))

    def test_every_default_icon_is_the_fold_tile_not_the_parent_mark(self):
        for path in ("settings-app/3ds/assets/icon48.png", "settings-app/3ds/assets/icon24.png", "assets/icon/icon-48.png", "forwarder/assets/icon48.png"):
            with self.subTest(path=path):
                self.assertLess(max(self.corner(path)), 0x40, "pale background: the old parent icon")

    def test_forwarder_default_icon_is_the_settings_icon(self):
        self.assertEqual((ROOT / "forwarder/assets/icon48.png").read_bytes(), (ROOT / "settings-app/3ds/assets/icon48.png").read_bytes())

    def test_ds_icon_is_the_fold(self):
        im = Image.open(ROOT / "settings-app/nds/icon.gif").convert("RGBA")
        self.assertEqual(im.size, (32, 32))
        self.assertEqual(im.getpixel((0, 0))[3], 0)                      # transparent surround, no pale tile
        px = [p for p in im.getdata() if p[3]]
        self.assertLess(sum(max(p[:3]) for p in px) / len(px), 0xF0)
        self.assertEqual((ROOT / "settings-app/nds/icon.gif").read_bytes(), (ROOT / "settings-app/nds/spike/icon.gif").read_bytes())


ICN = ROOT / "settings-app/3ds/out/icon.icn"


@unittest.skipUnless(ICN.is_file(), "needs settings-app/3ds/build.sh output (the SDK container); tools/brand/check.py checks the same after a build")
class BuiltSmdh(unittest.TestCase):
    """The SMDH makerom packs into the CIA: its 48 px icon is assets icon48.png (the Fold), exactly, in RGB565."""
    def test_large_icon_is_icon48_and_not_the_old_mark(self):
        d = ICN.read_bytes()
        self.assertEqual(d[:4], b"SMDH")
        src = Image.open(ROOT / "settings-app/3ds/assets/icon48.png").convert("RGB")
        for y in range(48):
            for x in range(48):
                morton = sum((((x >> n) & 1) + 2 * ((y >> n) & 1)) << (2 * n) for n in range(3))
                v, = struct.unpack_from("<H", d, 0x24C0 + 2 * (64 * (y // 8 * 6 + x // 8) + morton))
                r, g, b = src.getpixel((x, y))
                self.assertEqual(v, (r >> 3) << 11 | (g >> 2) << 5 | b >> 3, (x, y))
        v, = struct.unpack_from("<H", d, 0x24C0)
        self.assertLess(v >> 11, 8, "pale corner: the old parent tile")

    def test_titles(self):
        d = ICN.read_bytes()
        self.assertEqual(d[8:0x88].decode("utf-16le").split("\0")[0], "EternalOS Settings")


class Titles(unittest.TestCase):
    def test_short_title_is_eternalos_settings_wherever_one_is_set(self):
        self.assertIn('-s "EternalOS Settings"', (ROOT / "settings-app/3ds/Makefile").read_text())
        self.assertIn("GAME_TITLE := EternalOS Settings", (ROOT / "settings-app/nds/Makefile").read_text())

    def test_the_icon_rule_rebuilds_when_the_small_tile_changes(self):
        mk = (ROOT / "settings-app/3ds/Makefile").read_text()
        self.assertIn("$(OUT)/icon.icn: assets/icon48.png assets/icon24.rgb565", mk)


if __name__ == "__main__":
    unittest.main()
