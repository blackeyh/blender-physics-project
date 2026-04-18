import bpy
import bmesh
import math
from mathutils import Vector
# =========================================================
# Helpers
# =========================================================
def clear_scene():
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    for block_collection in (
        bpy.data.meshes,
        bpy.data.materials,
        bpy.data.curves,
        bpy.data.lights,
        bpy.data.cameras,
    ):
        for block in list(block_collection):
            if block.users == 0:
                block_collection.remove(block)
def set_bsdf_input(bsdf, socket_name, value):
    """Safely set a Principled BSDF input if it exists in this Blender version."""
    if socket_name in bsdf.inputs:
        bsdf.inputs[socket_name].default_value = value
        return True
    return False
def ensure_rigidbody_world():
    scene = bpy.context.scene
    if scene.rigidbody_world is None:
        bpy.ops.rigidbody.world_add()
    rw = scene.rigidbody_world
    scene.frame_start = 1
    scene.frame_end = 500
    scene.gravity = (0.0, 0.0, -9.81)
    # Version-safe solver settings
    if hasattr(rw, "substeps_per_frame"):
        rw.substeps_per_frame = 20
    if hasattr(rw, "solver_iterations"):
        rw.solver_iterations = 40
def make_material_plane():
    mat = bpy.data.materials.new(name="Plane_Material")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    noise = nodes.new("ShaderNodeTexNoise")
    bump = nodes.new("ShaderNodeBump")
    mapping = nodes.new("ShaderNodeMapping")
    texcoord = nodes.new("ShaderNodeTexCoord")
    colorramp = nodes.new("ShaderNodeValToRGB")
    texcoord.location = (-900, 0)
    mapping.location = (-700, 0)
    noise.location = (-500, 0)
    colorramp.location = (-280, 40)
    bump.location = (-280, -160)
    bsdf.location = (0, 0)
    out.location = (220, 0)
    noise.inputs["Scale"].default_value = 18.0
    noise.inputs["Detail"].default_value = 8.0
    noise.inputs["Roughness"].default_value = 0.5
    colorramp.color_ramp.elements[0].color = (0.18, 0.18, 0.18, 1.0)
    colorramp.color_ramp.elements[1].color = (0.42, 0.42, 0.42, 1.0)
    set_bsdf_input(bsdf, "Roughness", 0.9)
    set_bsdf_input(bsdf, "Specular IOR Level", 0.25)
    set_bsdf_input(bsdf, "Specular", 0.25)
    bump.inputs["Strength"].default_value = 0.2
    bump.inputs["Distance"].default_value = 0.03
    links.new(texcoord.outputs["Object"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
    links.new(noise.outputs["Fac"], colorramp.inputs["Fac"])
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(colorramp.outputs["Color"], bsdf.inputs["Base Color"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat
def make_material_ramp():
    mat = bpy.data.materials.new(name="Ramp_Material")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    noise = nodes.new("ShaderNodeTexNoise")
    wave = nodes.new("ShaderNodeTexWave")
    bump = nodes.new("ShaderNodeBump")
    mix = nodes.new("ShaderNodeMixRGB")
    mapping = nodes.new("ShaderNodeMapping")
    texcoord = nodes.new("ShaderNodeTexCoord")
    texcoord.location = (-1100, 0)
    mapping.location = (-900, 0)
    noise.location = (-700, 120)
    wave.location = (-700, -80)
    mix.location = (-450, 40)
    bump.location = (-220, -140)
    bsdf.location = (0, 0)
    out.location = (250, 0)
    noise.inputs["Scale"].default_value = 35.0
    noise.inputs["Detail"].default_value = 10.0
    wave.inputs["Scale"].default_value = 12.0
    wave.inputs["Distortion"].default_value = 2.0
    mix.blend_type = 'MIX'
    mix.inputs["Fac"].default_value = 0.35
    set_bsdf_input(bsdf, "Base Color", (0.62, 0.31, 0.18, 1.0))
    set_bsdf_input(bsdf, "Metallic", 0.85)
    set_bsdf_input(bsdf, "Roughness", 0.35)
    bump.inputs["Strength"].default_value = 0.08
    bump.inputs["Distance"].default_value = 0.02
    links.new(texcoord.outputs["Object"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
    links.new(mapping.outputs["Vector"], wave.inputs["Vector"])
    links.new(noise.outputs["Color"], mix.inputs["Color1"])
    links.new(wave.outputs["Color"], mix.inputs["Color2"])
    links.new(mix.outputs["Color"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat
def make_material_ball():
    mat = bpy.data.materials.new(name="Ball_Material")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    noise = nodes.new("ShaderNodeTexNoise")
    voronoi = nodes.new("ShaderNodeTexVoronoi")
    bump = nodes.new("ShaderNodeBump")
    mix = nodes.new("ShaderNodeMixRGB")
    mapping = nodes.new("ShaderNodeMapping")
    texcoord = nodes.new("ShaderNodeTexCoord")
    colorramp = nodes.new("ShaderNodeValToRGB")
    texcoord.location = (-1100, 0)
    mapping.location = (-900, 0)
    noise.location = (-700, 120)
    voronoi.location = (-700, -100)
    mix.location = (-470, 20)
    colorramp.location = (-250, 80)
    bump.location = (-250, -140)
    bsdf.location = (0, 0)
    out.location = (250, 0)
    noise.inputs["Scale"].default_value = 8.0
    noise.inputs["Detail"].default_value = 12.0
    voronoi.inputs["Scale"].default_value = 18.0
    mix.inputs["Fac"].default_value = 0.45
    colorramp.color_ramp.elements[0].color = (0.04, 0.12, 0.45, 1.0)
    colorramp.color_ramp.elements[1].color = (0.10, 0.70, 0.95, 1.0)
    set_bsdf_input(bsdf, "Metallic", 0.05)
    set_bsdf_input(bsdf, "Roughness", 0.18)
    set_bsdf_input(bsdf, "Specular IOR Level", 0.55)
    set_bsdf_input(bsdf, "Specular", 0.55)
    # Version-safe clearcoat handling
    if not set_bsdf_input(bsdf, "Clearcoat", 0.45):
        set_bsdf_input(bsdf, "Coat Weight", 0.45)
    bump.inputs["Strength"].default_value = 0.06
    bump.inputs["Distance"].default_value = 0.01
    links.new(texcoord.outputs["Object"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
    links.new(mapping.outputs["Vector"], voronoi.inputs["Vector"])
    links.new(noise.outputs["Color"], mix.inputs["Color1"])
    links.new(voronoi.outputs["Distance"], colorramp.inputs["Fac"])
    links.new(colorramp.outputs["Color"], mix.inputs["Color2"])
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(mix.outputs["Color"], bsdf.inputs["Base Color"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat
# =========================================================
# Geometry
# =========================================================
def create_plane(material):
    bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 0, -2.2))
    plane = bpy.context.active_object
    plane.name = "Ground"
    if plane.data.materials:
        plane.data.materials[0] = material
    else:
        plane.data.materials.append(material)
    bpy.ops.rigidbody.object_add()
    plane.rigid_body.type = 'PASSIVE'
    plane.rigid_body.friction = 0.9
    plane.rigid_body.restitution = 0.1
    plane.rigid_body.collision_shape = 'BOX'
    return plane
def create_parabolic_ramp(material):
    a = 0.22
    z_offset = -0.2
    width_y = 3.2
    half_y = width_y / 2.0
    x_min, x_max = -6.0, 6.0
    steps = 120
    thickness = 0.28
    mesh = bpy.data.meshes.new("ParabolicRampMesh")
    obj = bpy.data.objects.new("ParabolicRamp", mesh)
    bpy.context.collection.objects.link(obj)
    bm = bmesh.new()
    top_front = []
    top_back = []
    bottom_front = []
    bottom_back = []
    for i in range(steps + 1):
        t = i / steps
        x = x_min + (x_max - x_min) * t
        z = a * (x ** 2) + z_offset
        dzdx = 2.0 * a * x
        n = Vector((-dzdx, 0.0, 1.0)).normalized()
        top_f = bm.verts.new((x, -half_y, z))
        top_b = bm.verts.new((x,  half_y, z))
        bottom_pos = Vector((x, 0.0, z)) - n * thickness
        bot_f = bm.verts.new((bottom_pos.x, -half_y, bottom_pos.z))
        bot_b = bm.verts.new((bottom_pos.x,  half_y, bottom_pos.z))
        top_front.append(top_f)
        top_back.append(top_b)
        bottom_front.append(bot_f)
        bottom_back.append(bot_b)
    bm.verts.ensure_lookup_table()
    for i in range(steps):
        bm.faces.new((top_front[i], top_front[i+1], top_back[i+1], top_back[i]))
    for i in range(steps):
        bm.faces.new((bottom_front[i], bottom_back[i], bottom_back[i+1], bottom_front[i+1]))
    for i in range(steps):
        bm.faces.new((top_front[i], bottom_front[i], bottom_front[i+1], top_front[i+1]))
        bm.faces.new((top_back[i+1], bottom_back[i+1], bottom_back[i], top_back[i]))
    bm.faces.new((top_front[0], top_back[0], bottom_back[0], bottom_front[0]))
    bm.faces.new((top_front[-1], bottom_front[-1], bottom_back[-1], top_back[-1]))
    bm.to_mesh(mesh)
    bm.free()
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.shade_smooth()
    bpy.ops.object.modifier_add(type='BEVEL')
    obj.modifiers["Bevel"].width = 0.03
    obj.modifiers["Bevel"].segments = 3
    bpy.ops.object.modifier_apply(modifier="Bevel")
    if obj.data.materials:
        obj.data.materials[0] = material
    else:
        obj.data.materials.append(material)
    bpy.ops.rigidbody.object_add()
    obj.rigid_body.type = 'PASSIVE'
    obj.rigid_body.collision_shape = 'MESH'
    obj.rigid_body.friction = 0.25
    obj.rigid_body.restitution = 0.02
    obj.rigid_body.use_margin = True
    obj.rigid_body.collision_margin = 0.002
    return obj
def create_ball(material):
    radius = 0.35
    x0 = -5.0
    a = 0.22
    z_offset = -0.2
    ramp_z = a * (x0 ** 2) + z_offset
    bpy.ops.mesh.primitive_uv_sphere_add(
        radius=radius,
        location=(x0, 0.0, ramp_z + 1.4)
    )
    ball = bpy.context.active_object
    ball.name = "Ball"
    bpy.ops.object.shade_smooth()
    if ball.data.materials:
        ball.data.materials[0] = material
    else:
        ball.data.materials.append(material)
    bpy.ops.rigidbody.object_add()
    ball.rigid_body.type = 'ACTIVE'
    ball.rigid_body.mass = 1.2
    ball.rigid_body.friction = 0.35
    ball.rigid_body.restitution = 0.03
    ball.rigid_body.linear_damping = 0.015
    ball.rigid_body.angular_damping = 0.01
    ball.rigid_body.collision_shape = 'SPHERE'
    ball.rigid_body.use_margin = True
    ball.rigid_body.collision_margin = 0.001
    return ball
def create_lighting():
    bpy.ops.object.light_add(type='SUN', location=(0, 0, 10))
    sun = bpy.context.active_object
    sun.name = "Sun"
    sun.data.energy = 3.0
    sun.rotation_euler = (math.radians(35), math.radians(0), math.radians(25))
    bpy.ops.object.light_add(type='AREA', location=(0, -8, 6))
    area = bpy.context.active_object
    area.name = "AreaKey"
    area.data.energy = 2500
    area.data.shape = 'RECTANGLE'
    area.data.size = 8
    area.data.size_y = 4
    area.rotation_euler = (math.radians(65), 0, 0)
def create_camera():
    bpy.ops.object.camera_add(location=(0, -13, 5.5))
    cam = bpy.context.active_object
    cam.name = "Camera"
    cam.rotation_euler = (math.radians(73), 0, 0)
    bpy.context.scene.camera = cam
# =========================================================
# Main
# =========================================================
clear_scene()
ensure_rigidbody_world()
plane_mat = make_material_plane()
ramp_mat = make_material_ramp()
ball_mat = make_material_ball()
plane = create_plane(plane_mat)
ramp = create_parabolic_ramp(ramp_mat)
ball = create_ball(ball_mat)
create_lighting()
create_camera()
scene = bpy.context.scene
if hasattr(scene.render, "engine"):
    scene.render.engine = 'CYCLES'
if hasattr(scene, "cycles"):
    scene.cycles.samples = 128
    scene.cycles.preview_samples = 32
print("Done. Press Play to run the simulation.")
