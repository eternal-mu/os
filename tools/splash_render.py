#!/usr/bin/env python3
"""Bake BGR + highlight-time patches, in logical orientation, for both renderers."""

import struct
import sys
from pathlib import Path

from PIL import Image, ImageDraw
from screens_conf import load, panels

VOID = (12, 12, 18)


ART = Path(__file__).resolve().parents[1] / 'stage/splash'
FRAMES = 24


def encode(rgb):
    # Preserve the BGR + phase layout for every pose, including the bottom bar.
    rgba = rgb.convert('RGBA')
    times = bytes(round(228 * x / rgb.width) for x in range(rgb.width)) * rgb.height
    rgba.putalpha(Image.frombytes('L', rgb.size, times))
    return rgba.tobytes('raw', 'BGRA')


def patch(panel, short):
    if panel == 'bottom':
        width, height = round(short * .24), max(2, round(short * .007))
        rgb = Image.new('RGB', (width, height), VOID)
        ImageDraw.Draw(rgb).rounded_rectangle((0, 0, width - 1, height - 1), height // 2, (81, 62, 132))
        return struct.pack('<II', *rgb.size) + encode(rgb)

    width = min(128, round(short * .267))
    sheet = Image.open(ART / 'fold.png').convert('RGBA')
    assert sheet.height == sheet.width * FRAMES
    word = Image.open(ART / 'wordmark.png').convert('RGBA')
    word = word.resize((round(width*.85), round(width*.85*word.height/word.width)), Image.Resampling.LANCZOS)
    data = bytearray(struct.pack('<II', width, width + word.height))
    for i in range(FRAMES):
        size = sheet.width
        pose = sheet.crop((0, size*i, size, size*(i+1)))
        pose = pose.resize((width, width), Image.Resampling.LANCZOS)
        rgb = Image.new('RGB', (width, width + word.height), VOID)
        rgb.paste(pose, mask=pose.getchannel('A'))
        opacity = min(1, max(0, (i-12)/10))
        rgb.paste(word, ((width-word.width)//2, width), word.getchannel('A').point(lambda a: a*opacity))
        data.extend(encode(rgb))
    return data


def main(toml, root):
    d = load(toml)
    share = Path(root) / 'usr/share/eternalos'
    etc = Path(root) / 'etc/eternalos'
    for directory in (share, etc):
        directory.mkdir(parents=True, exist_ok=True)
    with (etc / 'splash.conf').open('w') as f:
        for panel in panels(d):
            s = d[panel]
            short = min(map(int, s['mode'].split('x')))
            file = share / f'splash-{panel}.bin'
            file.write_bytes(patch(panel, short))
            rot = int(s.get('transform', 'normal').replace('normal', '0'))
            print(s['output'], s['mode'], rot, int(panel == 'bottom'), f'/usr/share/eternalos/{file.name}', file=f)


if __name__ == '__main__':
    main(*sys.argv[1:])
