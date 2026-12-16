# Fold on HOME

`settings-app/3ds/build.sh` stages `assets/banner/fold.bnr` for makerom. The
four-second animation is a skeletal CGFX exported from the same two panels
and hinge as boot. It starts open so the selected tile reads immediately.
A short silent PCM track satisfies bannertool's required audio argument.

Regenerate with Blender 5.2.2, Python 3.12 with gltflib and Pillow,
[pycgfx](https://github.com/skyfloogle/pycgfx/tree/6c2e0cd53a5f4c3265b9aa9a1f30806f8291116e)
at 6c2e0cd and [bannertool](https://github.com/carstene1ns/3ds-bannertool/tree/734d33be79fd3f8c29c6296158f06ac7c5ca9dcb)
with custom CGFX support on PATH or in the settings SDK container.

```sh
PYCGFX=/path/to/pycgfx make banner
```

The build requires CANM animation and a CGFX under the 512 KiB HOME limit.
See [the artwork pipeline](../brand/README.md) for the model and boot renders.
