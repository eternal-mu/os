"""Blender 5.2, run with -- OUTDIR [render|mask|home|home-video|plain]. Build the Fold from fold.svg, the HOME
loop and the boot poses. The open pose reproduces the SVG; see geometry.py."""
import math
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import geometry  # noqa: E402

args = sys.argv[sys.argv.index('--') + 1:]
out = Path(args[0]).resolve()
out.mkdir(parents=True, exist_ok=True)
PLAIN = 'plain' in args          # the HOME banner without the title (the forwarders'): Fold centred, no title plane
fold = geometry.Fold()
GRADIENTS = geometry.gradients()
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = 60
scene.frame_start, scene.frame_end = 1, 241

UNIT = geometry.UNIT
world = fold.world


def finish(name):
    # Sample the master gradient (objectBoundingBox units) into a HOME-sized texture.
    x1, y1, x2, y2, stops = GRADIENTS[name]
    pixels = []
    for row in range(64):
        for col in range(64):
            u, v = col / 63, 1 - row / 63
            t = ((u-x1)*(x2-x1) + (v-y1)*(y2-y1)) / ((x2-x1)**2 + (y2-y1)**2)
            t = min(max(t, stops[0][0]), stops[-1][0])
            for (a, c), (b, d) in zip(stops, stops[1:]):
                if t <= b:
                    k = (t-a) / (b-a) if b > a else 0
                    pixels.extend([(i + (j-i)*k) / 255 for i, j in zip(c, d)] + [1])
                    break
    # A byte-backed Blender image stores sRGB samples directly.
    image = bpy.data.images.new(name, 64, 64)
    image.pixels.foreach_set(pixels)
    image.pack()
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    tree = mat.node_tree
    tex = tree.nodes.new('ShaderNodeTexImage')
    tex.image = image
    bsdf = tree.nodes['Principled BSDF']
    tree.links.new(tex.outputs[0], bsdf.inputs['Base Color'])
    bsdf.inputs['Metallic'].default_value = .06
    bsdf.inputs['Roughness'].default_value = .35
    return mat


edge = finish('side')
BEVEL = .12  # world units: 1.2 px of the 320 px boot render, 6 % of the thickness
MODEL = fold.meshes()


def panel(name, face):
    verts, faces, mats, uvs = MODEL[name]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(world(verts).tolist(), [], faces)
    mesh.materials.append(edge)
    mesh.materials.append(finish(face))
    uv = mesh.uv_layers.new()
    for poly, mat, corners in zip(mesh.polygons, mats, uvs):
        poly.material_index = mat
        poly.use_smooth = len(poly.vertices) == 4      # soft sides, flat caps
        for j, (u, v) in zip(poly.loop_indices, corners):
            uv.data[j].uv = (u, 1 - v)
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    # A small even bevel round the face and back edges; the side wall stays straight.
    bevel = obj.modifiers.new('bevel', 'BEVEL')
    bevel.limit_method, bevel.width, bevel.segments = 'ANGLE', BEVEL, 3
    return obj


deck, lid = panel('deck', 'deck'), panel('lid', 'face')
PANELS = (deck, lid)
REST = {obj: world(MODEL[obj.name][0]) for obj in PANELS}


def posed(opening, yaw):
    """World vertices per panel. opening 1 and yaw 0 is the drawing."""
    verts = fold.posed(opening, yaw)
    return {obj: verts[obj.name] for obj in PANELS}


def set_pose(opening, yaw):
    for obj, verts in posed(opening, yaw).items():
        obj.data.vertices.foreach_set('co', verts.ravel())
        obj.data.update()


rigid = geometry.rigid


# HOME: CGFX carries only rigid channels, so each panel's oblique pose is fitted with
# a rotation and translation about the drawn (rest) mesh. Scale is baked into vertices.
HOME_SCALE, HOME_LIFT = geometry.HOME_SCALE, geometry.HOME_LIFT
for obj in PANELS:
    original = obj.data
    obj.data = original.copy()
    obj.data.transform(Matrix.Scale(HOME_SCALE, 4))
    obj.modifiers['bevel'].width = BEVEL * HOME_SCALE
    obj["studio_mesh"] = original.name
    obj.rotation_mode = 'QUATERNION'
worst = 0
for frame in geometry.HOME_FRAMES:
    for obj, verts in posed(*geometry.home_pose(frame)).items():
        R, t = rigid(REST[obj], verts)
        worst = max(worst, np.abs(REST[obj] @ R.T + t - verts).max() / UNIT)
        obj.rotation_quaternion = Matrix(R.tolist()).to_quaternion()
        obj.location = Vector(t * HOME_SCALE) + Vector((0 if PLAIN else geometry.HOME_SHIFT, 0, HOME_LIFT))
        # Project into HOME's 40 x 24 perspective frustum. Retain 3 units
        # above and below the animated geometry for the status strips.
        for v in obj.data.vertices:
            x, y, z = obj.rotation_quaternion @ v.co + obj.location
            assert abs((z - 1) * 44.786 / (44.786 + y)) < 9, (frame, z)
            assert abs(x * 44.786 / (44.786 + y)) < 19, (frame, x)
        for prop in ('rotation_quaternion', 'location'):
            obj.keyframe_insert(data_path=prop, frame=frame)
print(f'HOME rigid fit: worst vertex {worst:.2f} SVG units')


def title_plane():
    """assets/banner/title.png ("EternalOS Settings") on a plane facing HOME's camera, one texel per screen pixel,
    right of the Fold. Alpha-blended; the glTF carries it as a static node beside the two animated panels."""
    left, width, centre = geometry.TITLE_PX
    px = geometry.HOME_PX
    image = bpy.data.images.load(str(Path(__file__).resolve().parents[3] / 'assets/banner/title.png'))
    image.pack()
    tex_w, tex_h = image.size
    mesh = bpy.data.meshes.new('title')
    x0, x1 = (left - 200) / px, (left + width - 200) / px            # the plane covers `width` texels of the texture
    z0, z1 = 1 - (centre + tex_h / 2 - 120) / px, 1 - (centre - tex_h / 2 - 120) / px
    mesh.from_pydata([(x0, 0, z0), (x1, 0, z0), (x1, 0, z1), (x0, 0, z1)], [], [(0, 1, 2, 3)])
    uv = mesh.uv_layers.new()
    for j, (u, v) in zip(mesh.polygons[0].loop_indices, ((0, 0), (width / tex_w, 0), (width / tex_w, 1), (0, 1))):
        uv.data[j].uv = (u, v)
    mat = bpy.data.materials.new('title')
    mat.use_nodes = True
    mat.surface_render_method = 'BLENDED'
    tree = mat.node_tree
    tex = tree.nodes.new('ShaderNodeTexImage')
    tex.image = image
    bsdf = tree.nodes['Principled BSDF']
    tree.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    tree.links.new(tex.outputs['Alpha'], bsdf.inputs['Alpha'])
    bsdf.inputs['Metallic'].default_value = 0
    mesh.materials.append(mat)
    obj = bpy.data.objects.new('title', mesh)
    scene.collection.objects.link(obj)
    return obj


TITLE = None if PLAIN else title_plane()
# HOME's frontal specular light clips the violet at studio roughness.
for mat in bpy.data.materials:
    mat.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = .94
bpy.ops.export_scene.gltf(filepath=str(out/'home.glb'), export_apply=True, export_frame_step=3,
                          export_animation_mode='SCENE')
for mat in bpy.data.materials:
    mat.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value = .35

# our four emissive softboxes and gradient world (marketing 99aadc6),
# scaled from the 80 mm studio to HOME units.
scene.render.engine = 'CYCLES'
scene.cycles.samples = 12
scene.cycles.max_bounces = 4
scene.cycles.use_denoising = True
scene.cycles.sample_clamp_indirect = 3
scene.render.use_persistent_data = True
scene.render.film_transparent = True
scene.view_settings.view_transform = 'Khronos PBR Neutral'
scene.world = bpy.data.worlds.new('Studio')
scene.world.use_nodes = True
tree = scene.world.node_tree
sep = tree.nodes.new('ShaderNodeSeparateXYZ')
tree.links.new(tree.nodes.new('ShaderNodeTexCoord').outputs['Generated'], sep.inputs[0])
mr = tree.nodes.new('ShaderNodeMapRange')
mr.inputs['From Min'].default_value = -1
tree.links.new(sep.outputs['Z'], mr.inputs[0])
ramp = tree.nodes.new('ShaderNodeValToRGB')
for stop, pos, color in zip(ramp.color_ramp.elements, (.35,.9), ((.08,.08,.085,1),(.9,.9,.92,1))):
    stop.position, stop.color = pos, color
tree.links.new(mr.outputs[0], ramp.inputs[0])
tree.links.new(ramp.outputs[0], tree.nodes['Background'].inputs[0])
tree.nodes['Background'].inputs[1].default_value = .6
for name, xyz, size, power in [('Top ribbon', (-35,-48,100),68,11.5), ('Soft fill',(90,-65,44),66,5),
                               ('Edge',(45,65,85),48,12), ('Bounce',(-50,-15,-75),55,2.3)]:
    bpy.ops.mesh.primitive_plane_add(size=size*.325, location=Vector(xyz)*.325)
    box = bpy.context.object
    box.name = name
    box.rotation_euler = (-box.location).to_track_quat('Z','Y').to_euler()
    box.visible_camera = False
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    em = mat.node_tree.nodes.new('ShaderNodeEmission')
    em.inputs['Strength'].default_value = power
    mat.node_tree.links.new(em.outputs[0], mat.node_tree.nodes['Material Output'].inputs[0])
    box.data.materials.append(mat)
bpy.ops.object.camera_add(location=(0,-60,0), rotation=(math.pi/2,0,0))
scene.camera = bpy.context.object
scene.camera.location = (0, -44.786, 1)
scene.camera.data.type = 'PERSP'
scene.camera.data.lens = scene.camera.data.sensor_width * 44.786 / 40
scene.render.resolution_x, scene.render.resolution_y = 400, 240
scene.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=str(out/'fold.blend'))
if 'home' in args or 'home-video' in args:
    # HOME preview stills at the loop's open, mid and most-closed frames, or every key.
    for frame in (geometry.HOME_FRAMES if 'home-video' in args else (1, 61, 121)):
        scene.frame_set(frame)
        scene.render.filepath = str(out/f'home{frame:03}.png')
        bpy.ops.render.render(write_still=True)
if 'render' in args or 'mask' in args:
    if TITLE:
        TITLE.hide_render = True
    scene.camera.location = (0, -60, 0)
    scene.camera.data.type = 'ORTHO'
    scene.camera.data.ortho_scale = 32
    scene.camera.data.clip_end = 200
    for obj in PANELS:
        obj.data = bpy.data.meshes[obj["studio_mesh"]]
        obj.modifiers['bevel'].width = BEVEL
        obj.animation_data_clear()
        obj.location, obj.rotation_quaternion = (0, 0, 0), Quaternion()
if 'mask' in args:
    # Flat, unlit silhouette of the drawn pose for the overlay check.
    scene.render.engine = 'BLENDER_WORKBENCH'
    scene.display.shading.light = 'FLAT'
    scene.display.shading.color_type = 'SINGLE'
    scene.display.shading.single_color = (1, 1, 1)
    scene.view_settings.view_transform = 'Standard'
    scene.render.resolution_x = scene.render.resolution_y = 512
    set_pose(1, 0)
    scene.render.filepath = str(out/'mask.png')
    bpy.ops.render.render(write_still=True)
elif 'render' in args:
    scene.render.resolution_x = scene.render.resolution_y = 320
    for i, pose in enumerate(geometry.boot_poses()):
        set_pose(*pose)
        scene.render.filepath = str(out/f'pose{i:02}.png')
        bpy.ops.render.render(write_still=True)
