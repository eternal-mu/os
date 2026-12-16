"""Write assets/brand/fold/wordmark.svg: "EternalOS" in Outfit 585, -0.035 em, as outlines.

python3 tools/brand/wordmark.py /path/to/Outfit[wght].ttf   (fontTools; Google Fonts, OFL)
"""
from pathlib import Path
import sys

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

TEXT, WEIGHT, TRACK = 'EternalOS', 585, -35   # TRACK in units of a 1000-unit em
OUT = Path(__file__).resolve().parents[2] / 'assets/brand/fold/wordmark.svg'


def outlines(font, text=TEXT, weight=WEIGHT, track=TRACK):
    """([<path/> per letter], width) of `text` in the font at `weight`, in 1000-unit-em units, y up from the baseline. The banner title uses the same family."""
    font = instantiateVariableFont(TTFont(font), {'wght': weight})
    assert font['head'].unitsPerEm == 1000
    glyphs, cmap = font.getGlyphSet(), font.getBestCmap()
    paths, x = [], 0
    for ch in text:
        glyph = glyphs[cmap[ord(ch)]]
        pen = SVGPathPen(glyphs)
        glyph.draw(pen)
        paths.append(f'<path transform="translate({x:.1f})" d="{pen.getCommands()}"/>'.replace(
            'translate(0.0)', 'translate(0)'))
        x += glyph.width + track
    return paths, x - track


def wordmark(font):
    paths, width = outlines(font)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="800" viewBox="0 0 {width} 800">\n'
            f'<!-- Outfit {WEIGHT}, {TRACK/1000:.3f}em -->\n'
            + '<g transform="translate(0 750) scale(1 -1)" fill="#f5f3ff">\n' + '\n'.join(paths) + '</g></svg>\n')


if __name__ == '__main__':
    OUT.write_text(wordmark(sys.argv[1]))
