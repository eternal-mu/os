#!/usr/bin/env python3
"""Helpers for the applet render tests (no ImageMagick needed).
   shots.py atlas ATLAS.png OUT.rgba     the 3DS atlas as raw RGBA bytes (render3ds reads it)
   shots.py png DIR                      every DIR/*.ppm -> .png, the .ppm removed"""
import os
import sys

from PIL import Image


def main():
    if sys.argv[1] == "atlas":
        im = Image.open(sys.argv[2]).convert("RGBA")
        assert im.size == (1024, 512), im.size
        open(sys.argv[3], "wb").write(im.tobytes())
    elif sys.argv[1] == "png":
        for f in sorted(os.listdir(sys.argv[2])):
            if f.endswith(".ppm"):
                p = os.path.join(sys.argv[2], f)
                Image.open(p).save(p[:-4] + ".png")
                os.remove(p)


main()
