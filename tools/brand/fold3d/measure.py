"""Per-frame panel measurements for the boot, transition and HOME animations.

python3 tools/brand/fold3d/measure.py [OUT.json]

Each frame's panels are drawn through that animation's camera (orthographic for boot
and the transition, HOME's perspective for the banner), and the drawn face outline is
lifted back onto the face's plane in that frame's pose. The area and edge lengths of
the lifted outline are the panel's size with perspective and pose removed; a rigid
panel keeps them constant. Values are relative to the drawn (open) pose.
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import geometry  # noqa: E402

fold = geometry.Fold()
REST = fold.rest()
N = geometry.SAMPLES  # the first N vertices of each mesh are its face outline


def boot():
    return [fold.posed(*pose) for pose in geometry.boot_poses()]


def transition():
    # The layer-shell transition plays the boot frames (fold.png) backwards.
    return boot()[::-1]


def home():
    """World vertices as exported: the rigid fit of each panel's pose, HOME scale and lift."""
    frames = []
    for frame in geometry.HOME_FRAMES:
        out = {}
        for name, verts in fold.posed(*geometry.home_pose(frame)).items():
            R, t = geometry.rigid(REST[name], verts)
            out[name] = geometry.HOME_SCALE * (REST[name] @ R.T + t) + [0, 0, geometry.HOME_LIFT]
        frames.append(out)
    return frames


def plane(cap):
    c = cap.mean(0)
    n = sum(np.cross(a - c, b - c) for a, b in zip(cap, np.roll(cap, -1, 0)))
    return c, n / np.linalg.norm(n)


def lift_ortho(cap):
    """Draw the face orthographically along +y, then lift the outline onto its plane."""
    c, n = plane(cap)
    xz = cap[:, [0, 2]]
    y = c[1] - ((xz[:, 0] - c[0]) * n[0] + (xz[:, 1] - c[2]) * n[2]) / n[1]
    return np.column_stack([xz[:, 0], y, xz[:, 1]])


def lift_home(cap):
    """Draw the face through HOME's pinhole camera, then cast the image rays onto its plane."""
    c, n = plane(cap)
    d = cap - geometry.HOME_EYE
    image = geometry.HOME_FOCAL * d[:, [0, 2]] / d[:, 1:2]
    rays = np.column_stack([image[:, 0], np.full(len(image), geometry.HOME_FOCAL), image[:, 1]])
    s = ((c - geometry.HOME_EYE) @ n) / (rays @ n)
    return (geometry.HOME_EYE + rays * s[:, None]) / geometry.HOME_SCALE


def size(outline):
    c, n = plane(outline)
    area = abs(sum(np.cross(a - c, b - c) for a, b in zip(outline, np.roll(outline, -1, 0))) @ n) / 2
    edges = np.linalg.norm(outline - np.roll(outline, -1, 0), axis=1)
    return area, edges


def series(frames, lift):
    """{panel: [(area / rest area, worst |edge / rest edge - 1|), ...]} per frame."""
    out = {}
    for name in REST:
        area0, edges0 = size(REST[name][:N])
        out[name] = []
        for f in frames:
            area, edges = size(lift(f[name][:N]))
            out[name].append((area / area0, float(np.abs(edges / edges0 - 1).max())))
    return out


def all_series():
    return {'boot': series(boot(), lift_ortho), 'transition': series(transition(), lift_ortho),
            'banner': series(home(), lift_home)}


if __name__ == '__main__':
    data = all_series()
    for anim, panels in data.items():
        for name, rows in panels.items():
            a = [r[0] for r in rows]
            print(f'{anim:10} {name:4} area {min(a):.6f}..{max(a):.6f} '
                  f'({100*(max(a)-min(a)):.4f}%), worst edge {100*max(r[1] for r in rows):.4f}%')
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps(data))
