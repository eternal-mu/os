"""Reduce the approved GLB to HOME scale. Run inside Blender (see README)."""
import math
import sys
import bpy

source, target = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=source)
scene = bpy.context.scene
scene.render.fps = 60
scene.frame_start, scene.frame_end = 1, 241
pivot = bpy.data.objects.new("Orbit", None)
scene.collection.objects.link(pivot)
for obj in list(scene.objects):
    if obj.type != "MESH":
        continue
    # 80 mm -> 26 units across the 40-unit camera frustum. Centre depth on the pivot.
    obj.data = obj.data.copy()
    obj.data.transform(obj.matrix_world)
    obj.matrix_world.identity()
    for v in obj.data.vertices:
        v.co *= 325
    dec = obj.modifiers.new("HOME", "DECIMATE")
    dec.ratio = 0.047
    obj.parent = pivot
# The source stands on the XY plane. Rotate around its visual centre.
center = sum(fn(v.co.z for child in pivot.children for v in child.data.vertices)
             for fn in (min, max)) / 2
for child in pivot.children:
    for vertex in child.data.vertices:
        vertex.co.z -= center
# pycgfx converts roughness into specular strength. Reduce the strong
# head-on highlight so the lilac controls read against a light HOME theme.
for mat in bpy.data.materials:
    if mat.node_tree:
        for node in mat.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                node.inputs["Roughness"].default_value = .94
for img in bpy.data.images:
    img.scale(128, 128)
    img.pack()

# One continuous, eased rocking turn with a small pitch and rise at each pass.
pivot.rotation_mode = 'QUATERNION'
from mathutils import Euler
for frame in range(1, 242, 6):
    phase = math.tau * (frame - 1) / 240
    pivot.rotation_quaternion = Euler((0.14 * math.cos(phase), 0, 0.55 * math.sin(phase))).to_quaternion()
    pivot.location.z = 1 + 0.45 * math.cos(2 * phase)
    for prop in ('rotation_quaternion', 'location'):
        pivot.keyframe_insert(data_path=prop, frame=frame)
bpy.ops.export_scene.gltf(filepath=target, export_apply=True, export_frame_step=3,
                          export_animation_mode='SCENE', export_image_format='AUTO')
