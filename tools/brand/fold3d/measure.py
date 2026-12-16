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


# Silhouettes: each panel is a convex slab, so its drawn silhouette is the convex hull
# of its projected vertices. Pixels: boot renders 320 px over the 32-unit ortho frame
# and bakes 160 px; HOME draws its 40 x 24 frustum at 400 x 240.
VIEWS = {'boot': ((320, 160), 'ortho'), 'transition': ((320, 160), 'ortho'), 'banner': ((10,), 'home')}
GAP = 2  # px between the panels for them to read as two separate slabs
COVER = 1  # px a stacked deck may show beyond the lid (antialiasing)


def to_px(verts, camera, size):
    if camera == 'ortho':
        return np.column_stack([verts[:, 0] + 16, 16 - verts[:, 2]]) * size / 32
    d = verts - geometry.HOME_EYE
    image = geometry.HOME_FOCAL * d[:, [0, 2]] / d[:, 1:2]
    return np.column_stack([200 + size*image[:, 0], 120 - size*image[:, 1]])


def hull(points):
    """Counter-clockwise (in y-down pixels: clockwise on screen) convex hull."""
    pts = sorted(map(tuple, np.round(points, 9)))

    def half(seq):
        out = []
        for q in seq:
            while len(out) > 1 and ((out[-1][0]-out[-2][0])*(q[1]-out[-2][1]) -
                                    (out[-1][1]-out[-2][1])*(q[0]-out[-2][0])) <= 0:
                out.pop()
            out.append(q)
        return out[:-1]
    return np.array(half(pts) + half(pts[::-1]))


def _outside(points, poly):
    """Distance of each point outside a convex polygon (0 inside)."""
    a, b = poly, np.roll(poly, -1, 0)
    ab = b - a
    side = ab[:, 0]*(points[:, None, 1] - a[:, 1]) - ab[:, 1]*(points[:, None, 0] - a[:, 0])
    t = np.clip(((points[:, None] - a) * ab).sum(-1) / (ab*ab).sum(-1), 0, 1)
    dist = np.linalg.norm(points[:, None] - (a + t[..., None]*ab), axis=-1).min(1)
    return np.where((side >= 0).all(1), 0, dist)


def gap(p, q):
    """Distance between two convex polygons; 0 if they touch or overlap."""
    if (_outside(p, q) == 0).any() or (_outside(q, p) == 0).any():
        return 0.0
    return float(min(_outside(p, q).min(), _outside(q, p).min()))


def silhouettes(frames, camera, size):
    """[(gap px, deck px beyond the lid), ...] per frame."""
    out = []
    for f in frames:
        lid, deck = (hull(to_px(f[k], camera, size)) for k in ('lid', 'deck'))
        out.append((gap(lid, deck), float(_outside(deck, lid).max())))
    return out


def walls(frames, camera, size):
    """{panel: [px, ...]} per frame: how far the panel's back outline (the far edge of its
    side wall) reaches past its face outline on screen, less the most a straight wall of
    the panel's thickness could show there. A right prism stays <= 0; a sheared or
    offset body shows as a lobe past the face."""
    out = {name: [] for name in REST}
    for f in frames:
        for name, verts in f.items():
            cap, base = verts[:N], verts[N:]
            c, n = plane(cap)
            t = np.abs((base - c) @ n).max()
            n = n * np.sign(((base - c) @ n).sum())  # towards the back
            face = hull(to_px(cap, camera, size))
            reach = _outside(to_px(base, camera, size), face).max()
            band = np.linalg.norm(to_px(cap + t*n, camera, size) - to_px(cap, camera, size), axis=1).max()
            out[name].append(float(reach - band))
    return out


def all_walls():
    frames = {'boot': boot(), 'transition': transition(), 'banner': home()}
    return {(anim, size): walls(frames[anim], camera, size)
            for anim, (sizes, camera) in VIEWS.items() for size in sizes}


def all_silhouettes():
    """{(anim, px per unit size): silhouettes} over every frame of every animation."""
    frames = {'boot': boot(), 'transition': transition(), 'banner': home()}
    return {(anim, size): silhouettes(frames[anim], camera, size)
            for anim, (sizes, camera) in VIEWS.items() for size in sizes}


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
    for (anim, size), rows in all_silhouettes().items():
        bad = [i for i, (g, out) in enumerate(rows) if g < GAP and out > COVER]
        print(f'{anim:10} {size:>3}: gap {min(g for g, _ in rows):.2f}..{max(g for g, _ in rows):.2f} px, '
              f'stacked with deck showing: {len(bad)} frames {bad[:8]}')
    for (anim, size), panels in all_walls().items():
        print(f'{anim:10} {size:>3}: side wall past a straight wall: ' +
              ', '.join(f'{k} {max(v):.2f} px' for k, v in panels.items()))
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps(data))
