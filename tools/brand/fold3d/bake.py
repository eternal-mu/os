"""Render the poses once on a workstation. The image builder needs only Pillow."""
from pathlib import Path
import subprocess
import tempfile

from PIL import Image

root = Path(__file__).resolve().parents[3]
with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(['blender', '-b', '--factory-startup', '--python-exit-code', '1',
                    '-P', Path(__file__).with_name('model.py'), '--', tmp, 'render'], check=True)
    frames = Image.new('RGBA', (160, 160*24))
    for i in range(24):
        pose = Image.open(Path(tmp)/f'pose{i:02}.png')
        frames.paste(pose.resize((160,160), Image.Resampling.LANCZOS), (0,i*160))
    frames.save(root/'stage/splash/fold.png')
subprocess.run(['rsvg-convert', '-w', '320', root/'assets/brand/fold/wordmark.svg',
                '-o', root/'stage/splash/wordmark.png'], check=True)
