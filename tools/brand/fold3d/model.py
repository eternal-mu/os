"""Blender 5.2, run with -- OUTDIR [render]. Generate the rig, HOME loop and boot poses."""
import math
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import bpy
from mathutils import Matrix, Vector

args = sys.argv[sys.argv.index('--') + 1:]
out = Path(args[0]).resolve()
out.mkdir(parents=True, exist_ok=True)
svg = ET.parse(Path(__file__).resolve().parents[3] / 'assets/brand/fold/fold.svg')
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = 60
scene.frame_start, scene.frame_end = 1, 241


def finish(name):
    # Sample the master gradients into power-of-two HOME textures.
    gradient = svg.find(f'.//*[@id="{name}"]')
    stops = [(float(s.get('offset', 0)), bytes.fromhex(s.get('stop-color')[1:])) for s in gradient]
    pixels = []
    for y in range(64):
        for x in range(64):
            t = (.78 * y + .22 * x) / 63
            for (a, c), (b, d) in zip(stops, stops[1:]):
                if t <= b:
                    pixels.extend((i + (j-i)*(t-a)/(b-a))/255 for i, j in zip(c, d))
                    pixels.append(1)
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


def panel(name, z):
    # Local origin at the hinge. Concentric rings form the soft edge and inset face.
    verts, faces = [], []
    for inset, height in [(1, -1.2), (.25, -.94), (0, -.5), (0, .5), (.25, .94), (1, 1.2)]:
        for k in range(4):
            for step in range(9):
                angle = math.pi/2 * (k + step/8)
                x = (9 if k in (0, 3) else -9) + (2.5-inset)*math.cos(angle)
                y = (-3.5 if k < 2 else -13.5) + (2.5-inset)*math.sin(angle)
                verts.append((x, y, z + height))
    for ring in range(5):
        for i in range(36):
            a, b = 36*ring + i, 36*ring + (i+1)%36
            faces.append((a,b,b+36,a+36))
    faces.extend([tuple(reversed(range(36))), tuple(range(180,216))])
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.materials.append(edge)
    mesh.materials.append(finish(name))
    # The inner face of the lid points down when closed.
    inner = 180 if name == 'face' else 181
    uv = mesh.uv_layers.new()
    for poly in mesh.polygons:
        poly.use_smooth = poly.index < 180
        poly.material_index = int(poly.index == inner or
                                  (poly.index < 36 if name == 'face' else 144 <= poly.index < 180))
        for j in poly.loop_indices:
            x, y, _ = verts[mesh.loops[j].vertex_index]
            v = (-y-1)/15
            uv.data[j].uv = ((x+12)/24, 1-v if name == 'face' else v)
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    return obj


lid, deck = panel('face', 1.65), panel('deck', -1.65)
bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=.88, depth=12, rotation=(0, math.pi/2, 0))
hinge = bpy.context.object
hinge.name = 'Hinge'
bpy.ops.object.transform_apply(rotation=True)
hinge.data.materials.append(edge)


def pose(opening, yaw=0):
    def rot(angle, axis):
        return Matrix.Rotation(math.radians(angle), 3, axis)
    view = rot(-11, 'Y') @ rot(19, 'X') @ rot(-14+yaw, 'Z')
    for obj in (deck, lid, hinge):
        obj.location = (0, 0, -2.5*opening)
        obj.rotation_mode = 'QUATERNION'
        transform = view @ rot(-12-122*opening, 'X') if obj == lid else view
        obj.rotation_quaternion = transform.to_quaternion()


# Leave space for HOME's status and title strips. Bake scale into vertices
# so CGFX only has rigid translation and rotation channels.
HOME_SCALE = .56
for obj in (lid, deck, hinge):
    original = obj.data
    obj.data = original.copy()
    obj.data.transform(Matrix.Scale(HOME_SCALE, 4))
    obj["studio_mesh"] = original.name
for frame in range(1, 242, 3):
    phase = math.tau * (frame-1)/240
    pose(.58 + .42*math.cos(phase), 16*math.sin(phase))
    for obj in (deck, lid, hinge):
        obj.location.z = obj.location.z * HOME_SCALE + .55
        # Project into HOME's 40 x 24 perspective frustum. Retain 3 units
        # above and below the animated geometry for the status strips.
        for v in obj.data.vertices:
            x, y, z = obj.rotation_quaternion @ v.co + obj.location
            assert abs((z - 1) * 44.786 / (44.786 + y)) < 9
        for prop in ('rotation_quaternion', 'location'):
            obj.keyframe_insert(data_path=prop, frame=frame)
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
scene.render.resolution_x = scene.render.resolution_y = 320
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
if 'render' in args:
    scene.camera.location = (0, -60, 0)
    scene.camera.data.type = 'ORTHO'
    scene.camera.data.ortho_scale = 32
    scene.render.resolution_x = scene.render.resolution_y = 320
    for obj in (lid, deck, hinge):
        obj.data = bpy.data.meshes[obj["studio_mesh"]]
        obj.animation_data_clear()
    for i in range(24):
        t = i/23
        pose(1-(1-t)**3, 22*(1-t)**2)
        scene.render.filepath = str(out/f'pose{i:02}.png')
        bpy.ops.render.render(write_still=True)
