"""Overlay the model's flat front-on silhouette on fold.svg at 512 px and report the mismatch.

python3 tools/brand/fold3d/overlay.py [OUTDIR]   (Blender 5.2, librsvg, Pillow, SciPy)
Writes mask.png, svg.png and overlay.png (red: model only, cyan: SVG only) to OUTDIR.
The SVG silhouette is its fills; the 1.6-unit rim stroke is drawn on top in the mark.
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image
from scipy import ndimage

here = Path(__file__).resolve().parent
svg = here.parents[2] / 'assets/brand/fold/fold.svg'
out = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp())
out.mkdir(parents=True, exist_ok=True)
subprocess.run(['blender', '-b', '--factory-startup', '--python-exit-code', '1', '-P', here/'model.py',
                '--', out, 'mask'], check=True, stdout=subprocess.DEVNULL)
flat = re.sub(r'(fill|stroke)="url\(#\w+\)"', r'\1="#000"', svg.read_text())
flat = re.sub(r' stroke="#000" stroke-width="[\d.]+"', '', flat)
(out/'flat.svg').write_text(flat)
subprocess.run(['rsvg-convert', '-w', '512', '-h', '512', out/'flat.svg', '-o', out/'svg.png'], check=True)
model = np.asarray(Image.open(out/'mask.png').convert('RGBA'))[..., 3] >= 128
drawn = np.asarray(Image.open(out/'svg.png').convert('RGBA'))[..., 3] >= 128


def edge(m):
    return m & ~ndimage.binary_erosion(m)


# Distance from each outline pixel to the other outline.
d_drawn = ndimage.distance_transform_edt(~edge(drawn))[edge(model)]
d_model = ndimage.distance_transform_edt(~edge(model))[edge(drawn)]
both = np.concatenate([d_drawn, d_model])
xor = model ^ drawn
rgb = np.full(model.shape + (3,), 20, np.uint8)
rgb[model & drawn] = (200, 200, 210)
rgb[model & ~drawn] = (255, 40, 40)
rgb[drawn & ~model] = (40, 220, 255)
Image.fromarray(rgb).save(out/'overlay.png')
print(f'outline px at 512: max {both.max():.2f}, p99 {np.percentile(both, 99):.2f}, '
      f'mean {both.mean():.3f}; differing pixels {xor.sum()} of {drawn.sum()} '
      f'({100*xor.sum()/drawn.sum():.2f}%); within 1 px: {100*(both <= 1).mean():.1f}%')
