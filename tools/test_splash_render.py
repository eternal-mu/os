import struct
import tempfile
import unittest
from pathlib import Path

import splash_render
from screens_conf import load, sway_conf


class SplashTest(unittest.TestCase):
    def test_profiles(self):
        for profile in (Path(__file__).parents[1] / 'devices').glob('*.screens.toml'):
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as root:
                splash_render.main(profile, root)
                panels = load(profile)
                conf = (Path(root) / 'etc/eternalos/splash.conf').read_text().splitlines()
                self.assertEqual(len(conf), 1 if panels['one_screen'] else 2)
                size = 0
                for i, name in enumerate(('top',) if panels['one_screen'] else ('top', 'bottom')):
                    output, mode, rot, bottom, src = conf[i].split()
                    self.assertEqual((output, mode), (panels[name]['output'], panels[name]['mode']))
                    self.assertEqual(int(bottom), i)
                    self.assertIn(int(rot), (0, 90, 180, 270))
                    patch = (Path(root) / src.lstrip('/')).read_bytes()
                    w, h = struct.unpack_from('<II', patch)
                    self.assertEqual(len(patch), 8 + w * h * 4 * (1 if i else 24))
                    if not i:
                        stride = w * h * 4
                        self.assertNotEqual(patch[8:8+stride], patch[-stride:])
                        # The white wordmark arrives only after the lid opens.
                        self.assertLess(max(patch[8+4*w*w:8+stride:4]), 40)
                        self.assertGreater(max(patch[-4*w*(h-w)::4]), 200)
                    self.assertGreater(len(set(patch[11::4])), 100)
                    self.assertLessEqual(max(w, h), min(map(int, mode.split('x'))))
                    size += len(patch)
                self.assertLess(size, 2_000_000)
                self.assertNotIn('opacity 0', sway_conf(panels))


if __name__ == '__main__':
    unittest.main()
