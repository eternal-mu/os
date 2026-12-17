"""Check the artwork actually packed by the three SDK builds. No ROM inputs."""
from pathlib import Path
import struct
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / 'settings-app'


class PackagedArt(unittest.TestCase):
    def test_home(self):
        out = APP / '3ds/out'
        cia = (out / 'eternalos-settings.cia').read_bytes()
        icon = (out / 'icon.icn').read_bytes()
        self.assertGreaterEqual(cia.find(icon), 0)
        self.assertGreaterEqual(cia.find((ROOT / 'assets/banner/settings.bnr').read_bytes()), 0)
        self.assertEqual(icon[:4], b'SMDH')
        for size, start in [(24, 0x2040), (48, 0x24c0)]:
            with Image.open(APP / f'3ds/assets/icon{size}.png') as image:
                source = image.convert('RGB')
            for x in range(size):
                for y in range(size):
                    tile = y//8 * (size//8) + x//8
                    morton = sum((((x >> n) & 1) + 2*((y >> n) & 1)) << (2*n) for n in range(3))
                    value, = struct.unpack_from('<H', icon, start + 2*(64*tile + morton))
                    r, g, b = source.getpixel((x, y))
                    self.assertEqual(value, (r >> 3) << 11 | (g >> 2) << 5 | b >> 3)

    def test_ds_banners(self):
        with Image.open(APP / 'nds/icon.gif') as image:
            source = image.convert('RGBA')
        for mode in ('ds', 'dsi'):
            for directory, name in [(APP / 'nds', 'settings'), (ROOT / 'gamescart', 'games')]:
                with self.subTest(mode=mode, app=name):
                    data = (directory / f'out/eternalos-{name}-{mode}.nds').read_bytes()
                    banner, = struct.unpack_from('<I', data, 0x68)
                    palette = struct.unpack_from('<16H', data, banner+0x220)
                    used = set()
                    # ndstool can reorder the non-transparent palette slots.
                    for y in range(32):
                        for x in range(32):
                            tile = y//8 * 4 + x//8
                            byte = data[banner + 32 + tile*32 + (y%8)*4 + (x%8)//2]
                            index = (byte >> (4*(x%2))) & 15
                            used.add(index)
                            r, g, b, alpha = source.getpixel((x, y))
                            self.assertEqual(index == 0, alpha == 0)
                            if alpha:
                                self.assertEqual(palette[index] & 32767, r//8 | (g//8)<<5 | (b//8)<<10)
                    self.assertEqual(len(used), 16)


if __name__ == '__main__':
    unittest.main()
