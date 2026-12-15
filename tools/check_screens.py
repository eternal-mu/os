#!/usr/bin/env python3
"""Image checks for tools/test-two-screens.sh (Pillow). usage:
  check_screens.py top <top.png> <bottom.png>      top output = 3DS top screen letterboxed (black bars), bottom output = full-height bottom screen, and they differ
  check_screens.py diff <a.png> <b.png> x0 y0 x1 y1 [fuzz]   print the number of pixels in the box that differ by more than fuzz (default 24 per channel)"""
import sys
from PIL import Image, ImageChops


def rows(im, y0, y1):  # mean brightness 0..255 of a band of rows
    band = im.convert('L').crop((0, y0, im.width, y1)); return sum(band.getdata()) / (band.width * band.height)


def ndiff(a, b, box, fuzz=24):
    d = ImageChops.difference(Image.open(a).convert('RGB').crop(box), Image.open(b).convert('RGB').crop(box))
    return sum(1 for p in d.getdata() if max(p) > fuzz)


if __name__ == '__main__':
    c = sys.argv[1]
    if c == 'top':
        t, b = Image.open(sys.argv[2]).convert('RGB'), Image.open(sys.argv[3]).convert('RGB')
        h = t.height; bar = h // 12   # 400x240 on a 4:3 panel leaves 10% bars at the top and bottom
        ok = rows(t, 0, bar) < 8 and rows(t, h - bar, h) < 8 and rows(t, h // 3, 2 * h // 3) > 40   # letterboxed top screen
        ok &= rows(b, 0, bar) > 40 and rows(b, h - bar, h) > 40                                      # bottom screen fills its panel
        ok &= ndiff(sys.argv[2], sys.argv[3], (0, 0, t.width, t.height)) > t.width * h // 4          # different pictures
        print('layout ok' if ok else 'layout WRONG'); sys.exit(0 if ok else 1)
    if c == 'diff':
        box = tuple(int(v) for v in sys.argv[4:8]); print(ndiff(sys.argv[2], sys.argv[3], box, int(sys.argv[8]) if len(sys.argv) > 8 else 24))
