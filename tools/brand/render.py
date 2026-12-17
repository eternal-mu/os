"""Build the Fold derivatives, tiles and embedded applet artwork with librsvg."""
import base64
from io import BytesIO
from pathlib import Path
import re
import struct
import subprocess
import sys

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
BRAND = ROOT / 'assets/brand/fold'
ICON = ROOT / 'assets/icon'
APP = ROOT / 'settings-app/3ds/assets'
JS = ROOT / 'mockups/eternalos-shared/applet.js'


def raster(svg, size):
    png = subprocess.check_output(['rsvg-convert', '-w', str(size), '-h', str(size)],
                                  input=svg.encode())
    return Image.open(BytesIO(png)).convert('RGBA')


def small_smdh(image):
    # SMDH stores little-endian RGB565 in Morton order inside each 8x8 tile.
    data = bytearray()
    for y in range(0, 24, 8):
        for x in range(0, 24, 8):
            for i in range(64):
                u = (i & 1) | ((i >> 1) & 2) | ((i >> 2) & 4)
                v = ((i >> 1) & 1) | ((i >> 2) & 2) | ((i >> 3) & 4)
                r, g, b = image.getpixel((x+u, y+v))
                data.extend(struct.pack('<H', (r >> 3) << 11 | (g >> 2) << 5 | b >> 3))
    (APP / 'icon24.rgb565').write_bytes(data)


def nds(image):
    # Quantise opaque pixels only. Reserve slot zero for the transparent surround.
    pixels = list(image.getdata())
    colors = [rgb[:3] for rgb in pixels if rgb[3] >= 128]
    strip = Image.new('RGB', (len(colors), 1))
    strip.putdata(colors)
    indexed = strip.quantize(colors=15)
    indices = iter(indexed.getdata())
    bmp = Image.new('P', image.size)
    bmp.putpalette([0, 0, 0] + indexed.getpalette()[:45])
    bmp.putdata([next(indices) + 1 if p[3] >= 128 else 0 for p in pixels])
    for folder in ('nds', 'nds/spike'):
        bmp.save(ROOT / 'settings-app' / folder / 'icon.gif', transparency=0, optimize=False)


def main():
    mark = (BRAND / 'fold.svg').read_text()
    word = (BRAND / 'wordmark.svg').read_text()
    # The wordmark sits at x 226 at 0.16 scale, with the original 2-unit right margin.
    width = 226 + round(int(re.search(r'width="(\d+)"', word)[1]) * .16) + 2
    word = word.split('<g ', 1)[1].split('</svg>')[0]
    lock = mark.replace('width="200"', f'width="{width}"').replace('0 0 200 200', f'0 0 {width} 200')
    lock = lock.replace('</svg>', '<g transform="translate(226 36) scale(.16)"><g ' + word + '</g></svg>')
    (BRAND / 'lockup.svg').write_text(lock)
    for name, color in [('light', '#f5f3ff'), ('dark', '#0c0c12')]:
        mono = re.sub(r'<defs>.*?</defs>', '', mark, flags=re.S)
        mono = re.sub(r'url\(#\w+\)', color, mono)
        (BRAND / f'fold-{name}.svg').write_text(mono)
    js = JS.read_text()
    for size, gap in [(16, 8), (24, 5), (32, 3), (48, 1)]:
        small = mark.replace('width="200" height="200"', f'width="{size}" height="{size}"')
        small = small.replace('-58 39)', f'-58 {39-gap})').replace('1.6"', f'{1.6+gap/4}"')
        (BRAND / f'fold-{size}.svg').write_text(small)
        if size == 32:
            nds(raster(small, size))
        if size in (24, 48):
            tile = small.replace('<defs>', '<rect width="200" height="200" fill="#161320"/>\n<defs>')
            (ICON / ('icon-tile-small.svg' if size == 24 else 'icon-tile.svg')).write_text(tile)
            im = raster(tile, size).convert('RGB')
            im.save(ICON / f'icon-{size}.png')
            path = APP / f'icon{size}.png'
            im.save(path)
            if size == 48:
                im.save(ROOT / 'forwarder/assets/icon48.png')    # the forwarders' default tile (a game's own art replaces it)
            if size == 24:
                small_smdh(im)
            key = 'ICON24' if size == 24 else 'ICON'
            data = base64.b64encode(path.read_bytes()).decode()
            js = re.sub(f'^const {key} = .*', f'const {key} = "data:image/png;base64,{data}";', js, flags=re.M)
    raster(mark, 128).save(ICON / 'banner-mark-128.png')
    preview = Image.new('RGB', (72, 48), '#161320')
    for size, xy in [(48, (0, 0)), (24, (48, 12))]:
        preview.paste(Image.open(APP / f'icon{size}.png'), xy)
    preview.resize((288, 192), Image.Resampling.NEAREST).save(APP / 'icon-preview.png')
    for key, source in [('MARK', mark), ('UPSTREAM', (ICON / 'upstream-mark.svg').read_text())]:
        svg = ''.join(line.strip() for line in source.splitlines()).replace('<svg ', '<svg class="mark" ')
        js = re.sub(f'^const {key} = .*', f'const {key} = `{svg}`;', js, flags=re.M)
    JS.write_text(js)
    for script in ['gen-overlay-icons.py', 'gen-firstboot-icons.py']:
        subprocess.run([sys.executable, ROOT / 'tools' / script], check=True)


if __name__ == '__main__':
    main()
