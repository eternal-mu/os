"""Write assets/banner/title.png: "EternalOS" (the wordmark, Outfit 585) over "Settings" (Outfit 450, same family), as the texture of the HOME banner's title plane.

python3 tools/banner/title.py /path/to/Outfit[wght].ttf        (fontTools, librsvg; Outfit is Google Fonts, OFL)

256 x 128 (a power of two for the 3DS), drawn to be shown 1:1 on the 400 x 240 top screen: model.py places the plane so one texel is one screen pixel.
"""
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'brand'))
import wordmark  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / 'assets/banner/title.png'
SIZE = (256, 128)
LEFT = 6                                    # texels
LINES = [                                   # text, weight, tracking (1000-unit em), em in texels, baseline row, fill
    ('EternalOS', wordmark.WEIGHT, wordmark.TRACK, 52, 64, '#f5f3ff'),
    ('Settings', 450, 0, 30, 98, '#c4b5fd'),
]


def svg(font):
    parts = []
    for text, weight, track, em, base, fill in LINES:
        paths, _ = wordmark.outlines(font, text, weight, track)
        parts.append(f'<g transform="translate({LEFT} {base}) scale({em / 1000} {-em / 1000})" fill="{fill}">' + ''.join(paths) + '</g>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{SIZE[0]}" height="{SIZE[1]}" viewBox="0 0 {SIZE[0]} {SIZE[1]}">'
            + ''.join(parts) + '</svg>')


def render(font):
    return subprocess.check_output(['rsvg-convert', '-w', str(SIZE[0]), '-h', str(SIZE[1])], input=svg(font).encode())


if __name__ == '__main__':
    OUT.write_bytes(render(sys.argv[1]))
