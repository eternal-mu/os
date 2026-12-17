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
        # The drawn sides are sheared, so the backs are not traced from them: each panel
        # keeps the drawing's thickness, measured straight back along its face normal.
        _, up, out = self.fold.axes()
        W, _ = self.fold.linear()
        for name, n, drawn in (('deck', up, [0, 0, -self.fold.thick]), ('lid', out, self.fold.extrude)):
            verts = self.meshes[name][0]
            back = (W @ (verts[len(verts)//2:] - verts[:len(verts)//2]).T).T @ n
            self.assertLess(np.abs(back - (W @ np.array(drawn)) @ n).max(), 1e-6, name)

    def test_two_panels_and_no_hinge(self):
        self.assertEqual(set(self.meshes), {'deck', 'lid'})
        model = (ROOT / 'tools/brand/fold3d/model.py').read_text()
        self.assertNotIn('cylinder', model)
        self.assertNotRegex(model, r'(?i)hinge\s*=')
        # The drawn lid floats above the deck's rear edge.
        self.assertGreater(self.meshes['lid'][0][:, 2].min(), 0)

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
        # The limit of the lid's motion. No animation shows it (they stop at LIFTED;
        # see SilhouetteTest), but the motion that leads there stays solid and centred.
        closed = measure.fold.posed(0, 0)
        n = geometry.SAMPLES
        c, up = measure.plane(closed['deck'][:n])
        up *= np.sign(up[2])
        lid = closed['lid']
        # The lid's face is on the deck's top plane, the lid above it, centred on the deck.
        # The two world panels are different oblique solids, so the closed lid's outline
        # overhangs the deck's a little; it may not overhang by more than 5 % per side.
        self.assertLess(np.abs((lid[:n] - c) @ up).max(), self.TOL)
        self.assertGreater(((lid[n:] - c) @ up).min(), 0)
        width = measure.fold.axes()[0]
        for axis in (width, np.cross(up, width)):
            deck, face = closed['deck'][:n] @ axis, lid[:n] @ axis
            self.assertAlmostEqual(face.min() + face.max(), deck.min() + deck.max(), delta=self.TOL)
            self.assertLess(np.ptp(face) - np.ptp(deck), .1 * np.ptp(deck))


class SilhouetteTest(unittest.TestCase):
    """Seen through each animation's camera, the panels are either two separate slabs
    with a clear gap or a stack whose lid hides the deck. A lid lying on a deck that
    shows past it at the side reads as two misaligned shapes."""

    def test_no_frame_shows_the_deck_past_a_stacked_lid(self):
        for (anim, size), rows in measure.all_silhouettes().items():
            for i, (gap, out) in enumerate(rows):
                self.assertTrue(gap >= measure.GAP or out <= measure.COVER,
                                f'{anim} @{size} frame {i}: gap {gap:.2f} px, deck {out:.2f} px past the lid')

    def test_boot_starts_lifted(self):
        # From black, the first frame already shows the lid clear of the deck.
        (gap, _), = measure.silhouettes(measure.boot()[:1], 'ortho', 160)
        self.assertGreaterEqual(gap, 3)


class PrismTest(unittest.TestCase):
    """Each panel is a right prism: its back is its face moved straight back along the
    face's normal, so from any camera its side wall is a band along the face outline
    no wider than the panel's thickness, never a lobe past the face at an end."""
    TOL = 1e-6

    def test_panels_are_right_prisms_in_world_space(self):
        for name, verts in measure.REST.items():
            cap, base = verts[:geometry.SAMPLES], verts[geometry.SAMPLES:]
            _, n = measure.plane(cap)
            d = base - cap
            along = d @ n
            self.assertLess(np.ptp(along), self.TOL, name)
            self.assertLess(np.abs(d - np.outer(along, n)).max(), self.TOL, f'{name} back is sheared')

    def test_side_wall_is_a_band_along_the_face(self):
        for (anim, size), panels in measure.all_walls().items():
            for name, rows in panels.items():
                for i, extra in enumerate(rows):
                    self.assertLess(extra, .5, f'{anim} @{size} frame {i} {name}: wall {extra:.2f} px past a straight wall')


class WordmarkTest(unittest.TestCase):
    def test_wordmark_is_eternalos(self):
        svg = (BRAND / 'wordmark.svg').read_text()
        self.assertEqual(len(re.findall(r'<path ', svg)), len('EternalOS'))
        self.assertIn("TEXT, WEIGHT, TRACK = 'EternalOS', 585, -35",
                      (ROOT / 'tools/brand/wordmark.py').read_text())
        self.assertIn('width="4436"', svg)   # Outfit 585 advances for E t e r n a l O S

    def test_lockup_fits_the_wordmark(self):
        lock = (BRAND / 'lockup.svg').read_text()
        width = int(re.search(r'width="(\d+)"', lock)[1])
        self.assertEqual(width, 226 + round(4436 * .16) + 2)
        self.assertIn(f'viewBox="0 0 {width} 200"', lock)
        self.assertEqual(len(re.findall(r'<path transform="translate', lock)), 9)


if __name__ == '__main__':
    unittest.main()
