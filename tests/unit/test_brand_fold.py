import re
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/brand/fold3d'))
import geometry  # noqa: E402
import measure  # noqa: E402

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


def distances(verts):
    return np.linalg.norm(verts[:, None] - verts[None], axis=-1)


class RigidMotionTest(unittest.TestCase):
    """Every panel moves as a solid in every animation: no skew, scale or morph."""
    TOL = 1e-6  # world units (the 200-unit mark is 32 wide) and relative size

    @classmethod
    def setUpClass(cls):
        cls.rest = measure.REST
        cls.d0 = {name: distances(v) for name, v in cls.rest.items()}
        cls.anims = {'boot': measure.boot(), 'transition': measure.transition(),
                     'banner': measure.home()}

    def test_meshes_are_rigid_transforms_of_the_drawn_panels(self):
        for anim, frames in self.anims.items():
            scale = geometry.HOME_SCALE if anim == 'banner' else 1
            for i, frame in enumerate(frames):
                for name, verts in frame.items():
                    err = np.abs(distances(verts) / scale - self.d0[name]).max()
                    self.assertLess(err, self.TOL, f'{anim} frame {i} {name}: {err:.4f}')

    def test_banner_keys_the_designed_pose_exactly(self):
        # HOME keys a rotation and translation per panel; the designed pose must be one.
        for frame in geometry.HOME_FRAMES:
            for name, verts in measure.fold.posed(*geometry.home_pose(frame)).items():
                R, t = geometry.rigid(self.rest[name], verts)
                err = np.abs(self.rest[name] @ R.T + t - verts).max()
                self.assertLess(err, self.TOL, f'HOME frame {frame} {name}: {err:.4f}')

    def test_drawn_size_is_constant_once_perspective_and_pose_are_removed(self):
        for anim, panels in measure.all_series().items():
            for name, rows in panels.items():
                for i, (area, edge) in enumerate(rows):
                    self.assertAlmostEqual(area, 1, delta=self.TOL, msg=f'{anim} frame {i} {name}')
                    self.assertLess(edge, self.TOL, f'{anim} frame {i} {name}')

    def test_boot_ends_on_the_drawing_and_the_banner_starts_there(self):
        last = self.anims['boot'][-1]
        first = self.anims['banner'][0]
        for name, verts in self.rest.items():
            self.assertLess(np.abs(last[name] - verts).max(), self.TOL)
            home = geometry.HOME_SCALE * verts + [0, 0, geometry.HOME_LIFT]
            self.assertLess(np.abs(first[name] - home).max(), self.TOL)

    def test_closed_lid_lies_face_down_on_the_deck(self):
        closed = self.anims['boot'][0]
        n = geometry.SAMPLES
        c, up = measure.plane(closed['deck'][:n])
        up *= np.sign(up[2])
        lid = closed['lid']
        # The lid's face is on the deck's top plane, the lid above it, inside its outline.
        self.assertLess(np.abs((lid[:n] - c) @ up).max(), self.TOL)
        self.assertGreater(((lid[n:] - c) @ up).min(), 0)
        e1 = closed['deck'][1] - closed['deck'][0]
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(up, e1)
        for axis in (e1, e2):
            deck, face = closed['deck'][:n] @ axis, lid[:n] @ axis
            self.assertGreaterEqual(face.min(), deck.min() - .05 * np.ptp(deck), axis)
            self.assertLessEqual(face.max(), deck.max() + .05 * np.ptp(deck), axis)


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
