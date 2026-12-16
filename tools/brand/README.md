# Fold

The inputs are `assets/brand/fold/fold.svg` (Lift study 01, marketing
0099630) and `wordmark.svg` (Outfit 585 outlines, −0.035 em). The only
parent mark used in the UI is `assets/icon/upstream-mark.svg`, for About.
The DS and DSi builds share the same icon and applet sources.

From the repo root, with Python 3, Pillow, librsvg, Node and Chromium:

```sh
python3 tools/brand/render.py
python3 tools/gen-nds-assets.py --fonts /path/to/inter
(cd mockups && npm ci && node atlas.mjs)
```

The first command writes the SVG variants, 3DS tiles, indexed GIF and
embedded artwork for the mockups, setup and overlay. The small SMDH
tile is prepacked in RGB565 so the SDK can install it independently of
bannertool's downsampling. The second command needs Inter Regular and
SemiBold TTF. The last builds the 3DS sprite atlas including both marks.
To refresh previews run `node shots.mjs`, `node firstboot/shots.mjs` and
`node ds-shared/test.mjs --shots` in mockups.

With Blender 5.2.2:

```sh
blender -b --factory-startup --python-exit-code 1 -P tools/brand/fold3d/model.py -- /tmp/fold
python3 tools/brand/fold3d/bake.py
```

The first writes an animated fold.blend and home.glb. The rig samples the
SVG face, deck and side gradients. The studio follows marketing 99aadc6
(softboxes, gradient world and material). [HOME](../banner/README.md)
uses a smaller scale and a higher roughness for its frontal light.
The second command bakes 24 opening poses and the wordmark. The image
builder needs only the checked-in PNGs and Pillow. Rebuild the splash,
its compositor library, transition and patches together when updating.

After building `settings-app/3ds`, `settings-app/nds` and `gamescart` with their
`build.sh` scripts, run `python3 tools/brand/check.py` to check both SMDH sizes,
the embedded banner and all four DS and DSi title icons.
