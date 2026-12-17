# Fold on HOME

`settings-app/3ds/build.sh` stages `assets/banner/settings.bnr` for makerom; `forwarder/build.sh`
stages `assets/banner/fold.bnr`, the same animation without the title (a game is not "EternalOS
Settings"). The four-second animation is a skeletal CGFX exported from the same two panels as
boot. It starts open so the selected tile reads immediately. In `settings.bnr` the Fold sits
left (`HOME_SHIFT`) and a static plane right of it carries `assets/banner/title.png`: "EternalOS"
(the wordmark, Outfit 585) over "Settings" (Outfit 450), 256 x 128 texels shown one to one on the
400 x 240 top screen (`TITLE_PX`). Rewrite the texture with
`python3 tools/banner/title.py /path/to/Outfit[wght].ttf`.
The title bone is billboarded (`TITLE_FIX=billboard`, the default; `convert.py`): it faces HOME's camera, so the text stays still while the Fold turns (proven on the RG DS, 2026-12-17; `none`, `constant` and `detached` rotate it mirrored mid-loop or are untried). `tests/unit/test_banner_title.py` parses the committed CGFX for it.
A short silent PCM track satisfies bannertool's required audio argument.

Regenerate with Blender 5.2.2, Python 3.12 with gltflib and Pillow,
[pycgfx](https://github.com/skyfloogle/pycgfx/tree/6c2e0cd53a5f4c3265b9aa9a1f30806f8291116e)
at 6c2e0cd and [bannertool](https://github.com/carstene1ns/3ds-bannertool/tree/734d33be79fd3f8c29c6296158f06ac7c5ca9dcb)
with custom CGFX support on PATH or in the settings SDK container.

```sh
PYCGFX=/path/to/pycgfx make banner          # settings.bnr
PYCGFX=/path/to/pycgfx bash tools/banner/build.sh plain   # fold.bnr
```

The build requires CANM animation and a CGFX under the 512 KiB HOME limit.
See [the artwork pipeline](../brand/README.md) for the model and boot renders.
