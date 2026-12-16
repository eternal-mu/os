#!/usr/bin/env python3
"""Bake small BGR + reveal-time patches, in logical orientation, for both renderers."""
import math
import struct
import sys
from pathlib import Path

from PIL import Image, ImageDraw
from screens_conf import load

VOID = (12, 12, 18)


def phase(x, y):
    # Coordinates in the approved emblem's SVG space. Trace both loops from
    # the upper crossing, around the arcs, then back under the crossing.
    if x < 0:
        x, y = -x, -y
    if x < 136:
        if abs(.792 * x + .612 * y) < 44 and y < 44:
            return max(0, round((.612 * x - .792 * y) / 6))
        return min(220, round(220 - (.612 * x + .792 * y) / 6))
    if math.hypot(x - 270, y) < 154:  # controls appear in the wake of the trace
        return round(178 + (y + 130) / 5)
    return round(110 + 38 * math.atan2(y, x - 270))


def patch(mark, panel, short):
    if panel == 'top':
        width = round(short * .58)
        img = mark.resize((width, round(width * mark.height / mark.width)), Image.Resampling.LANCZOS)
        rgb = Image.new('RGB', img.size, VOID)
        rgb.paste(img, mask=img.getchannel('A'))
        times = bytes(phase((x + .5 - width / 2) * 1052 / width,
                            (y + .5 - img.height / 2) * 1052 / width)
                      for y in range(img.height) for x in range(width))
    else:
        width, height = round(short * .24), max(2, round(short * .007))
        rgb = Image.new('RGB', (width, height), VOID)
        ImageDraw.Draw(rgb).rounded_rectangle((0, 0, width - 1, height - 1), height // 2, (81, 62, 132))
        times = bytes(round(228 * x / width) for x in range(width)) * height
    rgba = rgb.convert('RGBA')
    rgba.putalpha(Image.frombytes('L', rgb.size, times))
    return struct.pack('<II', *rgb.size) + rgba.tobytes('raw', 'BGRA')


def main(toml, root):
    d = load(toml)
    share = Path(root) / 'usr/share/eternalos'
    etc = Path(root) / 'etc/eternalos'
    for directory in (share, etc):
        directory.mkdir(parents=True, exist_ok=True)
    mark = Image.open(Path(__file__).resolve().parents[1] / 'stage/splash/front.png').convert('RGBA')
    with (etc / 'splash.conf').open('w') as f:
        for panel in ('top', 'bottom'):
            s = d[panel]
            short = min(map(int, s['mode'].split('x')))
            file = share / f'splash-{panel}.bin'
            file.write_bytes(patch(mark, panel, short))
            rot = int(s.get('transform', 'normal').replace('normal', '0'))
            print(s['output'], s['mode'], rot, int(panel == 'bottom'), f'/usr/share/eternalos/{file.name}', file=f)


if __name__ == '__main__':
    main(*sys.argv[1:])
