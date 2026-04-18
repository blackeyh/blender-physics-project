import bpy
import bmesh
import math
# ║  CONTROL VARIABLES                                        ║
DOMINO_SPACING = 1.3      # distance between domino centers (meters)
DOMINO_SPAWN_Z = 0.0      # extra height offset for dominos
NUM_DOMINOS    = 10        # how many dominos in the chain
GROUND_PLANE_Z = 0.6      # ground plane height ONLY
# ║  CAMERA ORBIT SETTINGS                                    ║
CAM_ORBIT_RADIUS  = 22.0   # how far the camera stays from the center
CAM_HEIGHT_MIN    = 5.0    # lowest camera height
CAM_HEIGHT_MAX    = 12.0   # highest camera height
CAM_ANGLE_START   = -60.0  # starting orbit angle in degrees (0 = front)
CAM_ANGLE_END     = 60.0   # ending orbit angle in degrees
CAM_HEIGHT_CYCLES = 1.5    # how many up/down bobs over the animation
# ============================================================
# FULL CLEANUP
# ============================================================
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)
for block in bpy.data.meshes:
    if block.users == 0:
        bpy.data.meshes.remove(block)
for block in bpy.data.materials:
    if block.users == 0:
        bpy.data.materials.remove(block)
for block in bpy.data.curves:
    if block.users == 0:
        bpy.data.curves.remove(block)
for block in bpy.data.node_groups:
    if block.users == 0:
        bpy.data.node_groups.remove(block)
bpy.ops.outliner.orphans_purge(do_recursive=True)
# ============================================================
# SCENE SETUP
# ============================================================
scene = bpy.context.scene
scene.use_gravity = True
scene.gravity = (0.0, 0.0, -9.81)
scene.frame_start = 1
scene.frame_end = 300
scene.frame_set(1)
if scene.rigidbody_world is None:
    bpy.ops.rigidbody.world_add()
scene.rigidbody_world.point_cache.frame_start = 1
scene.rigidbody_world.point_cache.frame_end = 300
scene.rigidbody_world.solver_iterations = 20
scene.rigidbody_world.substeps_per_frame = 20
# ============================================================
# MATERIAL HELPERS
# ============================================================
def make_wood_material(name):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    output = nodes.new('ShaderNodeOutputMaterial')
    output.location = (800, 0)
    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (500, 0)
    bsdf.inputs["Roughness"].default_value = 0.55
    bsdf.inputs["Specular IOR Level"].default_value = 0.3
    links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    ramp = nodes.new('ShaderNodeValToRGB')
    ramp.location = (250, 100)
    cr = ramp.color_ramp
    cr.elements[0].position = 0.0
    cr.elements[0].color = (0.15, 0.07, 0.03, 1.0)
    cr.elements[1].position = 1.0
    cr.elements[1].color = (0.45, 0.25, 0.12, 1.0)
    mid = cr.elements.new(0.5)
    mid.color = (0.30, 0.15, 0.07, 1.0)
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    mix = nodes.new('ShaderNodeMixRGB')
    mix.location = (50, 100)
    mix.blend_type = 'OVERLAY'
    mix.inputs["Fac"].default_value = 0.6
    links.new(mix.outputs["Color"], ramp.inputs["Fac"])
    wave = nodes.new('ShaderNodeTexWave')
    wave.location = (-200, 200)
    wave.wave_type = 'BANDS'
    wave.bands_direction = 'X'
    wave.inputs["Scale"].default_value = 3.0
    wave.inputs["Distortion"].default_value = 8.0
    wave.inputs["Detail"].default_value = 3.0
    wave.inputs["Detail Scale"].default_value = 2.0
    links.new(wave.outputs["Fac"], mix.inputs["Color1"])
    noise = nodes.new('ShaderNodeTexNoise')
    noise.location = (-200, -50)
    noise.inputs["Scale"].default_value = 15.0
    noise.inputs["Detail"].default_value = 6.0
    noise.inputs["Roughness"].default_value = 0.7
    links.new(noise.outputs["Fac"], mix.inputs["Color2"])
    coord = nodes.new('ShaderNodeTexCoord')
    coord.location = (-500, 100)
    mapping = nodes.new('ShaderNodeMapping')
    mapping.location = (-350, 100)
    links.new(coord.outputs["Object"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], wave.inputs["Vector"])
    links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
    bump = nodes.new('ShaderNodeBump')
    bump.location = (300, -150)
    bump.inputs["Strength"].default_value = 0.15
    bump.inputs["Distance"].default_value = 0.02
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat
def make_metallic_material(name, r, g, b, roughness=0.25, metallic=0.9):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (r, g, b, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Specular IOR Level"].default_value = 0.8
    bsdf.inputs["Anisotropic"].default_value = 0.2
    return mat
def make_domino_material(name):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = 0.15
    bsdf.inputs["Specular IOR Level"].default_value = 0.5
    noise = nodes.new('ShaderNodeTexNoise')
    noise.location = (-300, 0)
    noise.inputs["Scale"].default_value = 80.0
    noise.inputs["Detail"].default_value = 4.0
    ramp = nodes.new('ShaderNodeValToRGB')
    ramp.location = (-100, 0)
    cr = ramp.color_ramp
    cr.elements[0].position = 0.35
    cr.elements[0].color = (0.88, 0.85, 0.78, 1.0)
    cr.elements[1].position = 0.65
    cr.elements[1].color = (0.95, 0.93, 0.88, 1.0)
    links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    bump = nodes.new('ShaderNodeBump')
    bump.location = (-100, -200)
    bump.inputs["Strength"].default_value = 0.03
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat
def make_concrete_material(name, r, g, b):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = 0.85
    bsdf.inputs["Specular IOR Level"].default_value = 0.1
    noise = nodes.new('ShaderNodeTexNoise')
    noise.location = (-300, 0)
    noise.inputs["Scale"].default_value = 25.0
    noise.inputs["Detail"].default_value = 8.0
    noise.inputs["Roughness"].default_value = 0.8
    ramp = nodes.new('ShaderNodeValToRGB')
    ramp.location = (-100, 0)
    cr = ramp.color_ramp
    cr.elements[0].position = 0.3
    cr.elements[0].color = (r * 0.7, g * 0.7, b * 0.7, 1.0)
    cr.elements[1].position = 0.7
    cr.elements[1].color = (r, g, b, 1.0)
    links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    bump = nodes.new('ShaderNodeBump')
    bump.location = (-100, -200)
    bump.inputs["Strength"].default_value = 0.3
    bump.inputs["Distance"].default_value = 0.02
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    rough_ramp = nodes.new('ShaderNodeValToRGB')
    rough_ramp.location = (-100, -400)
    rcr = rough_ramp.color_ramp
    rcr.elements[0].position = 0.3
    rcr.elements[0].color = (0.7, 0.7, 0.7, 1.0)
    rcr.elements[1].position = 0.7
    rcr.elements[1].color = (0.95, 0.95, 0.95, 1.0)
    links.new(noise.outputs["Fac"], rough_ramp.inputs["Fac"])
    links.new(rough_ramp.outputs["Color"], bsdf.inputs["Roughness"])
    return mat
# ============================================================
# CREATE MATERIALS
# ============================================================
mat_ground = make_wood_material("WoodFloor_Mat")
mat_ramp   = make_concrete_material("Ramp_Mat", 0.22, 0.22, 0.35)
mat_ball   = make_metallic_material("Ball_Mat", 0.8, 0.15, 0.1, roughness=0.2, metallic=0.95)
mat_domino = make_domino_material("Domino_Mat")
mat_walls  = make_concrete_material("Walls_Mat", 0.35, 0.35, 0.38)
# ============================================================
# 1. GROUND PLANE
# ============================================================
bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 0, GROUND_PLANE_Z))
ground = bpy.context.active_object
ground.name = "Ground"
ground.data.materials.append(mat_ground)
bpy.ops.rigidbody.object_add(type='PASSIVE')
ground.rigid_body.collision_shape = 'MESH'
ground.rigid_body.friction = 0.9
ground.rigid_body.restitution = 0.1
# ============================================================
# 2. PARABOLIC RAMP
# ============================================================
RAMP_SEGMENTS = 60
RAMP_WIDTH    = 2.2
RAMP_THICK    = 0.15
RAMP_TOP_Z    = 7.0
RAMP_LENGTH_X = 10.0
RAMP_START_X  = -8.0
RAMP_END_X    = RAMP_START_X + RAMP_LENGTH_X
RAMP_BOTTOM_Z = 0.35
bm = bmesh.new()
half_w = RAMP_WIDTH / 2.0
prev_verts_top = None
prev_verts_bot = None
for i in range(RAMP_SEGMENTS + 1):
    t = i / RAMP_SEGMENTS
    x = RAMP_START_X + RAMP_LENGTH_X * t
    z_top = RAMP_TOP_Z * (1.0 - t) ** 2 + RAMP_BOTTOM_Z
    z_bot = z_top - RAMP_THICK
    tl = bm.verts.new((x, -half_w, z_top))
    tr = bm.verts.new((x,  half_w, z_top))
    br = bm.verts.new((x,  half_w, z_bot))
    bl = bm.verts.new((x, -half_w, z_bot))
    cur_top = [tl, tr]
    cur_bot = [bl, br]
    if prev_verts_top is not None:
        ptl, ptr = prev_verts_top
        pbl, pbr = prev_verts_bot
        bm.faces.new([ptl, ptr, tr, tl])
        bm.faces.new([pbl, bl, br, pbr])
        bm.faces.new([ptl, tl, bl, pbl])
        bm.faces.new([ptr, pbr, br, tr])
    prev_verts_top = cur_top
    prev_verts_bot = cur_bot
bm.normal_update()
bmesh.ops.holes_fill(bm, edges=bm.edges, sides=4)
ramp_mesh = bpy.data.meshes.new("ParabolicRamp_Mesh")
bm.to_mesh(ramp_mesh)
bm.free()
ramp_obj = bpy.data.objects.new("Ramp", ramp_mesh)
bpy.context.collection.objects.link(ramp_obj)
ramp_obj.data.materials.append(mat_ramp)
bpy.context.view_layer.objects.active = ramp_obj
ramp_obj.select_set(True)
bpy.ops.rigidbody.object_add(type='PASSIVE')
ramp_obj.rigid_body.collision_shape = 'MESH'
ramp_obj.rigid_body.friction = 0.35
ramp_obj.rigid_body.restitution = 0.05
ramp_obj.rigid_body.collision_margin = 0.001
# ============================================================
# 2b. RAMP SIDE WALLS
# ============================================================
WALL_HEIGHT = 0.6
WALL_THICK  = 0.1
for side in [-1, 1]:
    wbm = bmesh.new()
    y_inner = side * half_w
    y_outer = side * (half_w + WALL_THICK)
    prev_ib = prev_it = prev_ot = prev_ob = None
    for i in range(RAMP_SEGMENTS + 1):
        t = i / RAMP_SEGMENTS
        x = RAMP_START_X + RAMP_LENGTH_X * t
        z_surface = RAMP_TOP_Z * (1.0 - t) ** 2 + RAMP_BOTTOM_Z
        ib = wbm.verts.new((x, y_inner, z_surface))
        it = wbm.verts.new((x, y_inner, z_surface + WALL_HEIGHT))
        ot = wbm.verts.new((x, y_outer, z_surface + WALL_HEIGHT))
        ob = wbm.verts.new((x, y_outer, z_surface))
        if prev_ib is not None:
            wbm.faces.new([prev_ib, prev_it, it, ib])
            wbm.faces.new([prev_ob, ob, ot, prev_ot])
            wbm.faces.new([prev_it, prev_ot, ot, it])
            wbm.faces.new([prev_ib, ib, ob, prev_ob])
        prev_ib, prev_it, prev_ot, prev_ob = ib, it, ot, ob
    wbm.normal_update()
    bmesh.ops.holes_fill(wbm, edges=wbm.edges, sides=4)
    wall_mesh = bpy.data.meshes.new(f"RampWall_{'L' if side < 0 else 'R'}_Mesh")
    wbm.to_mesh(wall_mesh)
    wbm.free()
    wall_obj = bpy.data.objects.new(f"RampWall_{'L' if side < 0 else 'R'}", wall_mesh)
    bpy.context.collection.objects.link(wall_obj)
    wall_obj.data.materials.append(mat_walls)
    bpy.context.view_layer.objects.active = wall_obj
    wall_obj.select_set(True)
    bpy.ops.rigidbody.object_add(type='PASSIVE')
    wall_obj.rigid_body.collision_shape = 'MESH'
    wall_obj.rigid_body.friction = 0.3
    wall_obj.rigid_body.collision_margin = 0.001
# ============================================================
# 3. BALL
# ============================================================
BALL_RADIUS = 0.5
BALL_MASS   = 8.0
ball_x = RAMP_START_X
ball_z = RAMP_TOP_Z + RAMP_BOTTOM_Z + 4.0
bpy.ops.mesh.primitive_uv_sphere_add(radius=BALL_RADIUS, segments=32, ring_count=16,
                                      location=(ball_x, 0, ball_z))
ball = bpy.context.active_object
ball.name = "Ball"
bpy.ops.object.shade_smooth()
ball.data.materials.append(mat_ball)
bpy.ops.rigidbody.object_add(type='ACTIVE')
ball.rigid_body.mass = BALL_MASS
ball.rigid_body.collision_shape = 'SPHERE'
ball.rigid_body.friction = 0.6
ball.rigid_body.restitution = 0.2
ball.rigid_body.linear_damping = 0.02
ball.rigid_body.angular_damping = 0.05
ball.rigid_body.collision_margin = 0.001
# ============================================================
# 4. DOMINOS
# ============================================================
DOMINO_THICK  = 0.4
DOMINO_DEPTH  = 2.5
DOMINO_HEIGHT = 3.0
DOMINO_MASS   = 1.5
DOMINO_TILT   = math.radians(1.5)
first_domino_x = RAMP_END_X + 1.8
last_domino_x  = first_domino_x + (NUM_DOMINOS - 1) * DOMINO_SPACING
for i in range(NUM_DOMINOS):
    dx = first_domino_x + i * DOMINO_SPACING
    dz = DOMINO_HEIGHT / 2.0 + DOMINO_SPAWN_Z
    bpy.ops.mesh.primitive_cube_add(size=1, location=(dx, 0, dz))
    domino = bpy.context.active_object
    domino.name = f"Domino_{i+1}"
    domino.scale = (DOMINO_THICK / 2.0, DOMINO_DEPTH / 2.0, DOMINO_HEIGHT / 2.0)
    domino.data.materials.append(mat_domino)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    domino.rotation_euler = (0, -DOMINO_TILT, 0)
    bpy.ops.rigidbody.object_add(type='ACTIVE')
    domino.rigid_body.mass = DOMINO_MASS
    domino.rigid_body.collision_shape = 'BOX'
    domino.rigid_body.friction = 0.8
    domino.rigid_body.restitution = 0.02
    domino.rigid_body.linear_damping = 0.04
    domino.rigid_body.angular_damping = 0.05
    domino.rigid_body.collision_margin = 0.001
    print(f"  Domino {i+1}/{NUM_DOMINOS}  x={dx:.2f}  z={dz:.2f}")
# ============================================================
# 5. BACKSTOP
# ============================================================
backstop_x = first_domino_x - DOMINO_THICK / 2.0 - 0.12
bpy.ops.mesh.primitive_cube_add(size=1, location=(backstop_x, 0, 0.2))
backstop = bpy.context.active_object
backstop.name = "Backstop"
backstop.scale = (0.08, DOMINO_DEPTH / 2.0, 0.2)
backstop.data.materials.append(mat_walls)
bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
bpy.ops.rigidbody.object_add(type='PASSIVE')
backstop.rigid_body.collision_shape = 'BOX'
backstop.rigid_body.friction = 0.9
# ============================================================
# 6. ORBITING CAMERA WITH TRACK-TO CONSTRAINT
#
#    - An invisible empty sits at the center of the action
#    - Camera has a "Track To" constraint locked onto it
#    - Camera position is keyframed orbiting around the scene
#    - It sweeps from CAM_ANGLE_START to CAM_ANGLE_END
#    - Height bobs between CAM_HEIGHT_MIN and CAM_HEIGHT_MAX
#    - The camera ALWAYS looks at the scene — guaranteed
# ============================================================
# Scene center point (midpoint of all the action)
scene_center_x = (RAMP_START_X + last_domino_x) / 2.0
scene_center_z = 2.5
# Create an invisible target empty at scene center
bpy.ops.object.empty_add(type='PLAIN_AXES', location=(scene_center_x, 0, scene_center_z))
target = bpy.context.active_object
target.name = "CameraTarget"
target.hide_viewport = False    # visible as a tiny axes helper
target.empty_display_size = 0.5
# Create camera
cam_data = bpy.data.cameras.new("Camera")
cam_data.lens = 32
cam_obj = bpy.data.objects.new("Camera", cam_data)
bpy.context.collection.objects.link(cam_obj)
scene.camera = cam_obj
# Add Track To constraint — camera always faces the target
track = cam_obj.constraints.new(type='TRACK_TO')
track.target = target
track.track_axis = 'TRACK_NEGATIVE_Z'   # camera looks down -Z
track.up_axis = 'UP_Y'
# Keyframe the camera position orbiting around the scene center
num_keyframes = 60   # one every 5 frames for smooth motion
for k in range(num_keyframes + 1):
    t = k / num_keyframes
    frame = int(scene.frame_start + t * (scene.frame_end - scene.frame_start))
    # Orbit angle: sweeps from start to end
    angle = math.radians(CAM_ANGLE_START + (CAM_ANGLE_END - CAM_ANGLE_START) * t)
    # Position on the orbit circle (centered on scene center)
    cam_x = scene_center_x + CAM_ORBIT_RADIUS * math.sin(angle)
    cam_y = -CAM_ORBIT_RADIUS * math.cos(angle)   # negative Y = in front
    # Height: smooth bob using sine wave
    height_t = math.sin(2 * math.pi * CAM_HEIGHT_CYCLES * t)
    cam_z = (CAM_HEIGHT_MIN + CAM_HEIGHT_MAX) / 2.0 + \
            (CAM_HEIGHT_MAX - CAM_HEIGHT_MIN) / 2.0 * height_t
    cam_obj.location = (cam_x, cam_y, cam_z)
    cam_obj.keyframe_insert(data_path="location", frame=frame)
# Smooth all fcurves with Bezier
# Use try/except to handle API differences across Blender versions
if cam_obj.animation_data:
    fcurves = None
    # Blender 4.x: fcurves on the action
    # Blender 5.x: fcurves may be accessed differently
    try:
        action = cam_obj.animation_data.action
        if action and hasattr(action, 'fcurves'):
            fcurves = action.fcurves
    except Exception:
        pass
    # Fallback: try the channelbag / slot API (Blender 5.0+)
    if fcurves is None:
        try:
            action = cam_obj.animation_data.action
            if action:
                # Blender 5.0+ uses action.slots and channelbags
                for slot in action.slots:
                    for channelbag in slot.channelbags:
                        fcurves = channelbag.fcurves
                        break
                    if fcurves is not None:
                        break
        except Exception:
            pass
    if fcurves is not None:
        for fcurve in fcurves:
            for kfp in fcurve.keyframe_points:
                kfp.interpolation = 'BEZIER'
                kfp.easing = 'AUTO'
            fcurve.update()
# ============================================================
# 7. LIGHTING
# ============================================================
light_data = bpy.data.lights.new("Sun", type='SUN')
light_data.energy = 4.0
light_data.color = (1.0, 0.95, 0.88)
light_obj = bpy.data.objects.new("Sun", light_data)
bpy.context.collection.objects.link(light_obj)
light_obj.location = (0, 0, 20)
light_obj.rotation_euler = (math.radians(35), math.radians(15), 0)
fill_data = bpy.data.lights.new("FillLight", type='AREA')
fill_data.energy = 150.0
fill_data.size = 10.0
fill_data.color = (0.8, 0.85, 1.0)
fill_obj = bpy.data.objects.new("FillLight", fill_data)
bpy.context.collection.objects.link(fill_obj)
fill_obj.location = (5, 15, 6)
fill_obj.rotation_euler = (math.radians(110), 0, math.radians(180))
# ============================================================
# 8. WORLD BACKGROUND
# ============================================================
world = bpy.data.worlds.get("World")
if world is None:
    world = bpy.data.worlds.new("World")
scene.world = world
world.use_nodes = True
wnodes = world.node_tree.nodes
wlinks = world.node_tree.links
wnodes.clear()
bg = wnodes.new('ShaderNodeBackground')
bg.location = (300, 0)
bg.inputs["Strength"].default_value = 0.5
output = wnodes.new('ShaderNodeOutputWorld')
output.location = (500, 0)
wlinks.new(bg.outputs["Background"], output.inputs["Surface"])
grad = wnodes.new('ShaderNodeTexGradient')
grad.location = (-100, 0)
ramp = wnodes.new('ShaderNodeValToRGB')
ramp.location = (100, 0)
cr = ramp.color_ramp
cr.elements[0].position = 0.0
cr.elements[0].color = (0.02, 0.02, 0.04, 1.0)
cr.elements[1].position = 1.0
cr.elements[1].color = (0.12, 0.14, 0.2, 1.0)
wlinks.new(grad.outputs["Fac"], ramp.inputs["Fac"])
wlinks.new(ramp.outputs["Color"], bg.inputs["Color"])
# ============================================================
# 9. FREE CACHE & DONE
# ============================================================
bpy.ops.ptcache.free_bake_all()
print()
print("=" * 60)
print("  Done! Press Spacebar / Play to run the simulation.")
print("=" * 60)
print()
print("  CAMERA ORBIT:")
print(f"    Sweeps from {CAM_ANGLE_START}° to {CAM_ANGLE_END}° around the scene")
print(f"    Height bobs between {CAM_HEIGHT_MIN}m and {CAM_HEIGHT_MAX}m")
print(f"    Radius = {CAM_ORBIT_RADIUS}m from center")
print(f"    Track-To constraint → always looks at the action")
print(f"    Target empty at ({scene_center_x:.1f}, 0, {scene_center_z})")
print()
print("  CONTROL VARIABLES:")
print(f"    DOMINO_SPACING = {DOMINO_SPACING}")
print(f"    DOMINO_SPAWN_Z = {DOMINO_SPAWN_Z}")
print(f"    NUM_DOMINOS    = {NUM_DOMINOS}")
print(f"    GROUND_PLANE_Z = {GROUND_PLANE_Z}")
print()
print("  To render as video:")
print("    1. Switch render engine: Eevee (fast) or Cycles (pretty)")
print("    2. Output Properties → Format: FFmpeg → MPEG-4 / H.264")
print("    3. Set output path (e.g. //domino_render.mp4)")
print("    4. Render → Render Animation (Ctrl+F12)")
location
location
location
