#!/usr/bin/env python3
"""glTF -> CGFX through pycgfx (PYCGFX = its checkout), then one fix for the title plane so the text stays put on HOME.
  convert.py <home.glb> <home.cgfx> [none|billboard|constant|detached]
none       what pycgfx writes: the title is a plain bone beside deck and lid, with no animation track.
billboard  the title bone always faces HOME's camera (BillboardMode.Screen).
constant   the title bone also gets an explicit animation track that holds its rest pose for the whole loop.
detached   the title bone is not a child of the shared `Scene root` bone the Fold's two bones hang from."""
import os
import sys

sys.path.insert(0, os.environ["PYCGFX"])
import gltflib  # noqa: E402
import main as pycgfx  # noqa: E402
from cgfx.canm import CANMBoneTransform, FloatAnimationCurve, FloatSegment, InterpolationType, QuantizationType, StepLinear64Key  # noqa: E402
from cgfx.sobj import BillboardMode  # noqa: E402

TITLE = "title"
FIXES = ("none", "billboard", "constant", "detached")


def hold(value, start, end):
    """A curve that is `value` from `start` to `end`."""
    c = FloatAnimationCurve()
    s = FloatSegment()
    c.segments.append(s)
    c.start_frame = s.start_frame = start
    c.end_frame = s.end_frame = end
    s.interpolation = InterpolationType.Linear
    s.quantization = QuantizationType.StepLinear64
    s.keys.extend([StepLinear64Key(start, value), StepLinear64Key(end, value)])
    return c


def apply(cgfx, fix):
    model = cgfx.data.models["COMMON"]
    bones = model.skeleton.bones
    bone = bones[TITLE]
    if fix == "billboard":
        bone.billboard_mode = BillboardMode.Screen
    elif fix == "constant":
        anim = cgfx.data.skeletal_animations["COMMON"]
        deck = anim.member_animations_data["deck"]
        start, end = deck.pos_x.start_frame, deck.pos_x.end_frame
        t = CANMBoneTransform()
        t.bone_path = TITLE
        for axis, v in zip("xyz", (bone.position.x, bone.position.y, bone.position.z)):
            setattr(t, "pos_" + axis, hold(v, start, end))
        for axis, v in zip("xyz", (bone.rotation.x, bone.rotation.y, bone.rotation.z)):
            setattr(t, "rot_" + axis, hold(v, start, end))
        anim.member_animations_data.add(TITLE, t)
    elif fix == "detached":
        root = model.skeleton.root_bone
        if bone.previous_sibling is not None:
            bone.previous_sibling.next_sibling = None
        root.next_sibling, bone.previous_sibling = bone, root
        bone.parent, bone.parent_id = None, -1
    return cgfx


def main(argv):
    glb, out = argv[1], argv[2]
    fix = argv[3] if len(argv) > 3 else "none"
    if fix not in FIXES:
        raise SystemExit(f"fix is one of {FIXES}")
    cgfx = apply(pycgfx.convert_gltf(gltflib.GLTF.load(glb, load_file_resources=True)), fix)
    with open(out, "wb") as f:
        f.write(pycgfx.write(cgfx))


if __name__ == "__main__":
    main(sys.argv)
