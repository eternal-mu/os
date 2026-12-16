# settings banner

The checked-in `assets/banner/upstream.bnr` is ready for makerom. In
`settings-app/3ds/build.sh`, just before the SDK container runs make, add

```sh
install -Dm644 "$REPO/assets/banner/upstream.bnr" "$HERE/out/banner.bnr"
```

This stages the target inside the container's existing mount, newer than
`assets/banner.png`. The existing CIA recipe already passes `-banner $(OUT)/banner.bnr`.
A clean rebuild through build.sh repeats the install. Running the applet's make
directly after cleaning would still select its PNG recipe.

## Regenerate from the approved model

Use Blender 5.2.2, Python 3.12 with gltflib and Pillow, and these open tools.

* [pycgfx](https://github.com/skyfloogle/pycgfx/tree/6c2e0cd53a5f4c3265b9aa9a1f30806f8291116e)
  converts glTF node animation into the CGFX COMMON skeletal animation.
* [bannertool](https://github.com/carstene1ns/3ds-bannertool/tree/734d33be79fd3f8c29c6296158f06ac7c5ca9dcb)
  on PATH, with the `-ci` option, packages the custom CGFX and stereo WAV
  as a CBMD with a CWAV. The PNG mode would discard the animated model.

From the repo root run

```sh
PYCGFX=/path/to/pycgfx MARKETING="$HOME/GitHub/marketing" make banner
```

The build reads the approved GLB directly from marketing commit
`99aadc6`. Blender reduces its six meshes to about 3,200 triangles, resizes
the textures to 128 square and keys a four-second rocking loop. The build
checks for CANM and the 512 KiB uncompressed CGFX limit. The jingle is an
original 2.6-second phrase synthesized from sine partials at 32 kHz.
No donor title or system banner is used.
