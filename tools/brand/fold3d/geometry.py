"""Fold geometry recovered from assets/brand/fold/fold.svg. Shared by Blender and the tests.

The mark is an oblique drawing of a clamshell, so no real camera reproduces it. Model
space is a true clamshell: the deck lies on z = 0 with width along x and depth along y
(deck depth = 1), and the lid is a slab of the same depth lifted above the deck's rear
edge and opened by OPEN degrees. PROJECT (screen = P @ model + origin) is the oblique
projection that maps that clamshell onto the SVG, recovered from the drawn deck
corners, the lid's height edge and an upright z. Every outline is lifted back through
it, so the open pose projects onto the SVG exactly. There is no hinge.
"""
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

SVG = Path(__file__).resolve().parents[3] / 'assets/brand/fold/fold.svg'
NS = '{http://www.w3.org/2000/svg}'
SAMPLES = 160  # points per outline; the deck loft pairs them by arc length
ASPECT = 1.6  # deck width / depth in model space; only the turntable reveals it
# Blender world units: an orthographic camera of scale 32 frames the 200-unit SVG exactly.
UNIT = 32 / 200
DEPTH = 80  # SVG units of depth per model unit along the view direction
BOOT_FRAMES = 24
HOME_FRAMES = range(1, 242, 3)  # keyed HOME frames of the 240-frame loop
HOME_SCALE, HOME_LIFT = .56, .55  # HOME mesh scale and lift into its frustum
HOME_SHIFT = -8.0  # the Fold sits this far left (units = 10 screen px at the panels' depth) to leave the right of the top screen to the title
HOME_PX = 10.0  # screen px per unit on the plane y = 0 (400 px = HOME's 40-unit frustum)
TITLE_PX = (192, 208, 120)  # the title plane: left screen x, width, centre y (px of the 400 x 240 top screen); one texel is one pixel
HOME_EYE = np.array([0, -44.786, 1.0])  # HOME's perspective camera, looking along +y
HOME_FOCAL = 44.786


def _mul(m, n):
    a, b, c, d, e, f = m
    return [a*n[0] + c*n[1], b*n[0] + d*n[1], a*n[2] + c*n[3], b*n[2] + d*n[3],
            a*n[4] + c*n[5] + e, b*n[4] + d*n[5] + f]


def _matrix(text):
    m = [1, 0, 0, 1, 0, 0]
    for op, args in re.findall(r'(\w+)\(([^)]*)\)', text or ''):
        v = [float(a) for a in re.split(r'[\s,]+', args.strip())]
        if op == 'translate':
            v = [1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0]
        elif op != 'matrix':
            raise ValueError(op)
        m = _mul(m, v)
    return m


def _apply(m, p):
    return (m[0]*p[0] + m[2]*p[1] + m[4], m[1]*p[0] + m[3]*p[1] + m[5])


def parse_path(d, step=16):
    """M/L/H/V/Q/Z with implicit repeats. Returns (points, straight segments);
    quadratics are sampled `step` times."""
    tokens = re.findall(r'[MLHVQZmlhvqz]|-?[\d.]+(?:e-?\d+)?', d)
    pts, lines, cmd, i, cur = [], [], None, 0, (0.0, 0.0)
    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
            if cmd in 'Zz':
                continue
        num = [float(t) for t in tokens[i:i+4] if not t.isalpha()]
        prev = cur
        if cmd in 'ML':
            cur, i = (num[0], num[1]), i + 2
            if cmd == 'L':
                lines.append((prev, cur))
            cmd = 'L'
        elif cmd == 'H':
            cur, i = (num[0], cur[1]), i + 1
            lines.append((prev, cur))
        elif cmd == 'V':
            cur, i = (cur[0], num[0]), i + 1
            lines.append((prev, cur))
        elif cmd == 'Q':
            i += 4
            c, cur = (num[0], num[1]), (num[2], num[3])
            for s in range(1, step):
                t = s / step
                pts.append(tuple((1-t)**2*prev[k] + 2*(1-t)*t*c[k] + t*t*cur[k] for k in (0, 1)))
        else:
            raise ValueError(cmd)
        pts.append(cur)
    if pts[0] == pts[-1]:
        pts.pop()
    return pts, lines


def area(poly):
    return sum(a[0]*b[1] - b[0]*a[1] for a, b in zip(poly, poly[1:] + poly[:1])) / 2


def resample(poly, n=SAMPLES):
    """n even arc-length samples, one winding, starting at the leftmost-lowest point."""
    poly = [tuple(p) for p in poly]
    if area(poly) < 0:
        poly = poly[::-1]
    k = min(range(len(poly)), key=lambda j: poly[j][0] - poly[j][1])
    poly = poly[k:] + poly[:k]
    seg = [math.dist(poly[j], poly[(j+1) % len(poly)]) for j in range(len(poly))]
    total, out, j, acc = sum(seg), [], 0, 0.0
    for s in range(n):
        target = total * s / n
        while acc + seg[j] < target:
            acc += seg[j]
            j += 1
        t = (target - acc) / seg[j]
        a, b = poly[j], poly[(j+1) % len(poly)]
        out.append((a[0] + (b[0]-a[0])*t, a[1] + (b[1]-a[1])*t))
    return np.array(out)


class Path2:
    def __init__(self, d, m, fill):
        local, lines = parse_path(d)
        self.m, self.grad = m, fill[5:-1]
        self.local = np.array(local)
        self.screen = np.array([_apply(m, p) for p in local])
        self.lines = [np.array([_apply(m, a), _apply(m, b)]) for a, b in lines]
        self.bbox = self.local.min(0), self.local.max(0)

    def uv(self, screen):
        """objectBoundingBox coordinates (SVG gradient space) of screen points."""
        a, b, c, d, e, f = self.m
        local = np.linalg.solve(np.array([[a, c], [b, d]]), (np.asarray(screen) - [e, f]).T).T
        return (local - self.bbox[0]) / (self.bbox[1] - self.bbox[0])


def load(svg=SVG):
    """{'lid'|'deck': {'face'|'side': Path2}} from the document order of fold.svg."""
    paths = []

    def walk(node, m):
        m = _mul(m, _matrix(node.get('transform')))
        if node.tag == NS + 'path':
            paths.append(Path2(node.get('d'), m, node.get('fill')))
        for child in node:
            walk(child, m)
    walk(ET.parse(svg).getroot().find(f'{NS}g'), [1, 0, 0, 1, 0, 0])
    return {'lid': {'side': paths[0], 'face': paths[1]}, 'deck': {'side': paths[2], 'face': paths[3]}}


def gradients(svg=SVG):
    """{id: (x1, y1, x2, y2, [(offset, (r, g, b)), ...])} for the linear gradients."""
    out = {}
    for g in ET.parse(svg).getroot().iter(NS + 'linearGradient'):
        coords = [float(g.get(k, d)) for k, d in (('x1', 0), ('y1', 0), ('x2', 1), ('y2', 0))]
        stops = [(float(s.get('offset', 0)), tuple(bytes.fromhex(s.get('stop-color')[1:])))
                 for s in g]
        out[g.get('id')] = (*coords, stops)
    return out


def _meet(l1, l2):
    d1, d2 = l1[1] - l1[0], l2[1] - l2[0]
    t = np.linalg.solve(np.array([d1, -d2]).T, l2[0] - l1[0])
    return l1[0] + t[0]*d1


class Fold:
    """The recovered clamshell. Model coordinates are deck depths."""

    def __init__(self, svg=SVG):
        self.paths = p = load(svg)
        # Straight edges: lid left, top, right, bottom; deck left, rear, right, front.
        left, top, right, bottom = p['lid']['face'].lines
        dleft, rear, dright, front = p['deck']['face'].lines
        self.origin = fl = _meet(dleft, front)
        fr, rl = _meet(dright, front), _meet(dleft, rear)
        bl, tl = _meet(left, bottom), _meet(left, top)
        px, py = (fr - fl) / ASPECT, rl - fl
        # Lid height edge = cos(open) * depth axis + sin(open) * z, z drawn straight up.
        h = tl - bl
        c = h[0] / py[0]
        self.open = math.acos(-c)          # lid angle from closed, about +x
        s = (c*py[1] - h[1]) / math.sin(self.open)
        self.P = np.array([px, py, (0, -s)]).T
        # View direction: the projection's null vector, pointing into the drawing.
        n = np.cross(self.P[0], self.P[1])
        self.view = n / np.linalg.norm(n) * (1 if n[2] < 0 else -1)
        # Lid front face: through its bottom-left corner above the deck's rear edge.
        x, z = np.linalg.solve(self.P[:, [0, 2]], bl - fl - py)
        self.hinge = np.array([x, 1.0, z])
        self.up = np.array([0, -math.cos(self.open), math.sin(self.open)])
        self.front = np.array([0, -math.sin(self.open), -math.cos(self.open)])
        # Deck thickness: the drawn side's front edge sits this far below the face.
        self.thick = float(np.mean([a[1] for a in p['deck']['side'].lines[-1]]) -
                           np.mean([a[1] for a in front])) / s
        # Lid back: the drawn side offset, made as square to the lid as it allows.
        offset = p['lid']['side'].screen[0] - p['lid']['face'].screen[0]
        e0 = np.linalg.pinv(self.P) @ offset
        lam = (-self.thick - e0 @ self.front) / (self.view @ self.front)
        self.extrude = e0 + lam*self.view

    def project(self, X):
        return (np.asarray(X) @ self.P.T) + self.origin

    def lift(self, screen, point, a, b):
        """Screen points onto the plane point + span(a, b)."""
        A = self.P @ np.array([a, b]).T
        st = np.linalg.solve(A, (np.asarray(screen) - self.origin - self.P @ point).T).T
        return point + st[:, :1]*a + st[:, 1:]*b

    def meshes(self):
        """{'lid'|'deck': (verts, faces, materials, uvs)} at the open pose.
        materials: 0 side, 1 face. uvs: per face, per corner gradient coordinates."""
        p, x, y = self.paths, np.array([1., 0, 0]), np.array([0., 1, 0])
        deck_top = self.lift(resample(p['deck']['face'].screen), np.zeros(3), x, y)
        lid_front = self.lift(resample(p['lid']['face'].screen), self.hinge, x, self.up)
        out = {'deck': self._slab(deck_top, deck_top + self.back('deck'), p['deck']),
               'lid': self._slab(lid_front, lid_front + self.back('lid'), p['lid'])}
        return out

    def back(self, name):
        """Model offset from a panel's face to its back: straight back along the face's
        world normal, so each world panel is a right prism. The thickness is the drawn
        one measured along that normal (the drawing's own sides are sheared)."""
        W, _ = self.linear()
        _, up, out = self.axes()
        n, drawn = (up, np.array([0, 0, -self.thick])) if name == 'deck' else (out, self.extrude)
        return np.linalg.solve(W, ((W @ drawn) @ n) * n)

    def _slab(self, cap, base, paths):
        n = len(cap)
        verts = np.vstack([cap, base])
        faces = [(i, (i+1) % n, n + (i+1) % n, n + i) for i in range(n)]
        faces += [tuple(range(n))[::-1], tuple(range(n, 2*n))]
        # Outlines run clockwise on screen (y down); the cap must face the viewer.
        newell = sum(np.cross(a, b) for a, b in zip(cap, np.roll(cap, -1, 0)))
        if newell @ self.view < 0:
            faces = [f[::-1] for f in faces]
        mats = [0]*n + [1, 0]
        screen = self.project(verts)
        uvs = [paths['face' if m else 'side'].uv(screen[list(f)]) for f, m in zip(faces, mats)]
        return verts, faces, mats, uvs

    def center(self):
        return np.array([ASPECT / 2, .5, 0])

    def world(self, X):
        """Model points to Blender world: x right, y into the screen, z up."""
        X = np.asarray(X)
        screen = self.project(X)
        return np.column_stack([(screen[:, 0] - 100) * UNIT, (X @ self.view) * DEPTH * UNIT,
                                (100 - screen[:, 1]) * UNIT])

    def rest(self):
        """{'deck'|'lid': world vertices} at the drawn pose."""
        if not hasattr(self, '_rest'):
            self._rest = {name: self.world(mesh[0]) for name, mesh in self.meshes().items()}
        return self._rest

    def linear(self):
        """world(X) = W @ X + w0. W is oblique: it keeps lines and planes, not lengths."""
        w0 = self.world(np.zeros((1, 3)))[0]
        return self.world(np.eye(3)).T - w0[:, None], w0

    def axes(self):
        """World hinge axis (deck width), deck top normal (up) and lid face normal (out)."""
        W, _ = self.linear()
        axis = W[:, 0] / np.linalg.norm(W[:, 0])
        up = np.cross(W[:, 0], W[:, 1])
        up *= np.sign(up @ W[:, 2]) / np.linalg.norm(up)
        out = np.cross(W[:, 0], W @ self.up)
        out *= -np.sign(out @ (W @ self.extrude)) / np.linalg.norm(out)
        return axis, up, out

    def lid_pose(self, opening):
        """World rotation and translation of the lid, relative to the drawing.
        opening 1 is the drawing; 0 lays the lid face down on the deck. The lid turns
        about the hinge line (its bottom edge, parallel to the deck's width) and drops
        onto the deck; the pose is solid in world space, so the lid keeps its shape."""
        axis, up, out = self.axes()
        W, w0 = self.linear()
        hinge = W @ self.hinge + w0
        closed = math.atan2(np.cross(out, -up) @ axis, out @ -up)
        drop = ((hinge - w0) @ up) * up

        def place(a, k):
            R = rotation(axis, a * closed)
            return R, hinge - R @ hinge - k * drop

        R, t = place(1 - opening, 1 - opening)
        if opening < 1:
            # The world panels are different oblique solids, so the closed lid cannot
            # trace the deck's outline. Slide it in the deck's plane to centre it.
            Rc, tc = place(1, 1)
            face = self.rest()['lid'][:SAMPLES] @ Rc.T + tc
            t = t + (1 - opening) * self._centre_offset(face, self.rest()['deck'][:SAMPLES], axis, up)
        return R, t

    @staticmethod
    def _centre_offset(face, deck, axis, up):
        out = np.zeros(3)
        for k in (axis, np.cross(up, axis)):
            out += k * (np.ptp(deck @ k) / 2 + (deck @ k).min() - np.ptp(face @ k) / 2 - (face @ k).min())
        return out

    def turn(self, yaw):
        """World turntable about the deck's normal through its centre."""
        _, up, _ = self.axes()
        c = self.world(self.center()[None])[0]
        R = rotation(up, math.radians(yaw))
        return R, c - R @ c

    def posed(self, opening, yaw):
        """{'deck'|'lid': world vertices}, rigid moves of the drawn panels.
        opening 1 and yaw 0 is the drawing."""
        rest = self.rest()
        T, t = self.turn(yaw)
        R, s = self.lid_pose(opening)
        return {'deck': rest['deck'] @ T.T + t, 'lid': (rest['lid'] @ R.T + s) @ T.T + t}


def rotation(axis, angle):
    """Right-handed rotation by angle (radians) about a unit axis."""
    x, y, z = axis
    K = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + math.sin(angle) * K + (1 - math.cos(angle)) * K @ K


# Lowest opening any animation shows. Below it the lid's silhouette meets the deck's,
# and a lid lying on the deck cannot hide it: in world space the deck is the larger
# oblique slab, so it would show past the lid at the side.
LIFTED = .34


def opening_curve(t):
    """Boot pose at t in [0, 1]: (opening, yaw). Starts lifted, ends on the drawing."""
    return LIFTED + (1 - LIFTED) * (1 - (1-t)**3), 22*(1-t)**2


def boot_poses():
    return [opening_curve(i / (BOOT_FRAMES - 1)) for i in range(BOOT_FRAMES)]


def home_pose(frame):
    phase = math.tau * (frame-1)/240
    return (1 + LIFTED)/2 + (1 - LIFTED)/2*math.cos(phase), 16*math.sin(phase)


def rigid(a, b):
    """Least-squares rotation and translation taking points a to b (Kabsch)."""
    ca, cb = a.mean(0), b.mean(0)
    u, _, vt = np.linalg.svd((a - ca).T @ (b - cb))
    d = np.sign(np.linalg.det(vt.T @ u.T))
    R = vt.T @ np.diag([1, 1, d]) @ u.T
    return R, cb - R @ ca

