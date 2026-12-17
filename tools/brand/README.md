# Fold

The inputs are `assets/brand/fold/fold.svg` (Lift study 01, marketing
0099630) and `wordmark.svg` (Outfit 585 outlines, −0.035 em). The only
parent mark used in the UI is `assets/icon/parent-mark.svg`, for About.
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

`wordmark.svg` is written by `python3 tools/brand/wordmark.py Outfit[wght].ttf`
(Google Fonts, fontTools); it spells EternalOS.

With Blender 5.2.2:

```sh
blender -b --factory-startup --python-exit-code 1 -P tools/brand/fold3d/model.py -- /tmp/fold
python3 tools/brand/fold3d/bake.py
python3 tools/brand/fold3d/overlay.py /tmp/overlay
```

`geometry.py` recovers the model from `fold.svg`. The mark is an oblique drawing,
so the model is a true clamshell (deck and a congruent lid, no hinge) plus the
oblique projection that maps it onto the drawing; every outline is lifted back
through it, so the open pose reproduces the SVG. Every animation moves the drawn
panels as solids in world space: the lid turns about its bottom edge and drops onto
the deck, and the turntable turns both about the deck's normal. No pose skews or
scales a panel; `measure.py` prints each panel's size per frame with the camera and
pose removed. No animation closes the lid: the world deck is the larger oblique slab,
so a lid lying on it would leave the deck showing at the side. Boot, transition and
HOME stay at opening `LIFTED` or above, where the panels are two slabs with a clear
gap; `measure.py` also prints that gap per animation. The first command writes an animated fold.blend and home.glb, whose
CGFX keys each panel's rotation and translation exactly. The
rig samples the SVG face, deck and side gradients. The studio follows marketing
99aadc6 (four emissive softboxes, gradient world and material). [HOME](../banner/README.md)
uses a smaller scale and a higher roughness for its frontal light.
The second command bakes 24 opening poses and the wordmark. The third renders the
drawn pose flat at 512 px over the SVG fills and prints the outline mismatch.
The image builder needs only the checked-in PNGs and Pillow. Rebuild the splash,
its compositor library, transition and patches together when updating.

After building `settings-app/3ds`, `settings-app/nds` and `gamescart` with their
`build.sh` scripts, run `python3 tools/brand/check.py` to check both SMDH sizes,
the embedded banner and all four DS and DSi title icons.
