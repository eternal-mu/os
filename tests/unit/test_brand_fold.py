import re
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/brand/fold3d'))
import geometry  # noqa: E402

BRAND = ROOT / 'assets/brand/fold'


class FoldModelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fold = geometry.Fold()
        cls.meshes = cls.fold.meshes()

    def test_open_pose_projects_onto_the_svg(self):
        for name in ('deck', 'lid'):
            verts = self.meshes[name][0]
            n = len(verts) // 2
            drawn = geometry.resample(self.fold.paths[name]['face'].screen)
            self.assertLess(np.abs(self.fold.project(verts[:n]) - drawn).max(), 1e-6, name)
        # The lid's back is the drawn side, offset exactly as in the SVG.
        lid = self.meshes['lid'][0]
        offset = self.fold.paths['lid']['side'].screen[0] - self.fold.paths['lid']['face'].screen[0]
        self.assertLess(np.abs(self.fold.project(lid[len(lid)//2:]) - self.fold.project(lid[:len(lid)//2])
                               - offset).max(), 1e-6)

    def test_two_panels_and_no_hinge(self):
        self.assertEqual(set(self.meshes), {'deck', 'lid'})
        model = (ROOT / 'tools/brand/fold3d/model.py').read_text()
        self.assertNotIn('cylinder', model)
        self.assertNotRegex(model, r'(?i)hinge\s*=')
        # The drawn lid floats above the deck's rear edge.
        self.assertGreater(self.meshes['lid'][0][:, 2].min(), 0)

    def test_closed_lid_rests_on_the_deck(self):
        R, t = self.fold.lid_pose(0)
        lid = self.meshes['lid'][0] @ R.T + t
        deck = self.meshes['deck'][0]
        self.assertAlmostEqual(lid[:, 2].min(), 0, places=6)
        self.assertGreater(lid[:, 0].min(), deck[:, 0].min())
        self.assertLess(lid[:, 0].max(), deck[:, 0].max())
        self.assertGreater(lid[:, 1].min(), deck[:, 1].min() - .05)
        self.assertLess(lid[:, 1].max(), deck[:, 1].max())
        R, t = self.fold.lid_pose(1)
        self.assertTrue(np.allclose(R, np.eye(3)) and np.allclose(t, 0))

    def test_caps_face_the_viewer(self):
        for name, (verts, faces, mats, _) in self.meshes.items():
            cap = verts[list(faces[-2])]
            normal = sum(np.cross(a, b) for a, b in zip(cap, np.roll(cap, -1, 0)))
            self.assertLess(normal @ self.fold.view, 0, name)
            self.assertEqual(mats[-2], 1)


class WordmarkTest(unittest.TestCase):
    def test_wordmark_is_eternalos(self):
        svg = (BRAND / 'wordmark.svg').read_text()
        self.assertEqual(len(re.findall(r'<path ', svg)), len('EternalOS'))
        self.assertIn("TEXT, WEIGHT, TRACK = 'EternalOS', 585, -35",
                      (ROOT / 'tools/brand/wordmark.py').read_text())
        self.assertIn('width="3390"', svg)   # Outfit 585 advances for D u e t O S

    def test_lockup_fits_the_wordmark(self):
        lock = (BRAND / 'lockup.svg').read_text()
        width = int(re.search(r'width="(\d+)"', lock)[1])
        self.assertEqual(width, 226 + round(3390 * .16) + 2)
        self.assertIn(f'viewBox="0 0 {width} 200"', lock)
        self.assertEqual(len(re.findall(r'<path transform="translate', lock)), 6)


if __name__ == '__main__':
    unittest.main()
