"""
Randomized domino/ramp scene generator for `ghalab.blend`.

This script rebuilds the scene from scratch using the structure in
`ghalab_embedded_script.py`, then applies the requested randomization:

- ball start x: +/- 1.5 m, additionally constrained to the first 50% of the ramp
- domino spacing: +/- 15%
- number of dominos: 8..14
- domino mass: 1.0..2.5 kg, shared by all dominos in a run
- ramp tilt: +/- 5 degrees
- camera orbit radius: +/- 25%
- ramp and floor texture/friction presets

Hard constraints:
- the ball must start above the ramp
- the ball start x must be inside the first half of the ramp
- the ball must be fully visible in frame 1 and the final frame

Usage examples
--------------
Run inside Blender on an empty scene or on `ghalab.blend`:

    blender --background --python randomize_ghalab_scene.py
    blender --background ghalab.blend --python randomize_ghalab_scene.py
    blender --background --python randomize_ghalab_scene.py -- --seed 17

Optional outputs:

    blender --background --python randomize_ghalab_scene.py -- \
      --seed 17 \
      --manifest //ghalab_randomization.json \
      --save-blend //ghalab_randomized.blend

Notes on friction presets
-------------------------
These Blender rigid-body friction values are a pragmatic mapping from measured
material friction ranges to Blender's surface-response control.

Reference points used for the presets:
- Wood on steel: US Forest Service abstract reports kinetic coefficients for
  spruce pine on steel ranging from 0.165 to 0.263.
  https://research.fs.usda.gov/treesearch/24133
- Steel on concrete/grout: Rabbat and Russell (1985), as quoted in the
  ResearchGate abstract for a later review, reports average effective static
  coefficients ranging from 0.57 to 0.70 and recommends 0.57 for dry and 0.65
  for wet conditions.
  https://www.researchgate.net/publication/269063384_DETERMINATION_OF_FRICTIONAL_BEHAVIOUR_BETWEEN_CONCRETE_AND_STEEL_TUBE_INTERACTION

Because Blender's rigid-body friction is not a full tribology model, the
selected values should be treated as approximate and visually plausible rather
than physically exact.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import shutil
import subprocess
import sys
from pathlib import Path

import bmesh
import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector


# ---------------------------------------------------------------------------
# Scene baseline
# ---------------------------------------------------------------------------

FRAME_START = 1
FPS = 24
VIDEO_DURATION_SECONDS = 5
FRAME_END = FPS * VIDEO_DURATION_SECONDS
GRAVITY = (0.0, 0.0, -9.81)

GROUND_PLANE_Z = 0.0

RAMP_SEGMENTS = 60
RAMP_WIDTH = 0.4
RAMP_THICK = 0.03
RAMP_TOP_Z = 0.68
RAMP_LENGTH_X = 1.1
RAMP_START_X = -0.75
RAMP_END_X = RAMP_START_X + RAMP_LENGTH_X
RAMP_BOTTOM_Z = 0.03
RAMP_WALL_HEIGHT = 0.17
RAMP_WALL_THICK = 0.018

BALL_RADIUS = 0.105
BALL_MASS_BASE = 0.5
BALL_BASE_START_X = RAMP_START_X
BALL_CLEARANCE = 0.04
BALL_DROP_HEIGHT = 0.12

DOMINO_DIM_MODE = "sorted"
DOMINO_DIM_RANGE = (0.1, 0.3)
DOMINO_THICKNESS_RANGE = DOMINO_DIM_RANGE
DOMINO_DEPTH_RANGE = DOMINO_DIM_RANGE
DOMINO_HEIGHT_RANGE = DOMINO_DIM_RANGE
DOMINO_SPAWN_Z = 0.0
DOMINO_TILT_DEG = 0.0
DOMINO_SPACING_TO_THICKNESS_RATIO = 3.25

CAM_BASE_RADIUS = 2.8
CAM_HEIGHT_MIN = 5.0
CAM_HEIGHT_MAX = 12.0
CAM_ANGLE_START = -60.0
CAM_ANGLE_END = 60.0
CAM_HEIGHT_CYCLES = 1.5
CAMERA_LENS = 22.0
CAM_STATIC_ANGLE_DEG = -22.0
CAM_STATIC_HEIGHT = 1.1
BALL_MATERIAL_STYLE = "painted_metal"
BALL_RESTITUTION = 0.2
DOMINO_RUNOUT_DISTANCE = 0.0
BALL_SURFACE_CLEARANCE = 0.0005
SETUP_NAME = "macro_domino"

BOWLING_INCH = 0.0254
BOWLING_PIN_CENTER_SPACING = 12.0 * BOWLING_INCH
BOWLING_PIN_CG_HEIGHT = 5.781 * BOWLING_INCH
BOWLING_PIN_PROFILE = [
    (0.0, 0.0),
    (2.031 * 0.5 * BOWLING_INCH, 0.0),
    (2.828 * 0.5 * BOWLING_INCH, 0.75 * BOWLING_INCH),
    (3.906 * 0.5 * BOWLING_INCH, 2.25 * BOWLING_INCH),
    (4.510 * 0.5 * BOWLING_INCH, 3.375 * BOWLING_INCH),
    (4.766 * 0.5 * BOWLING_INCH, 4.5 * BOWLING_INCH),
    (4.563 * 0.5 * BOWLING_INCH, 5.875 * BOWLING_INCH),
    (3.703 * 0.5 * BOWLING_INCH, 7.25 * BOWLING_INCH),
    (2.472 * 0.5 * BOWLING_INCH, 8.625 * BOWLING_INCH),
    (1.965 * 0.5 * BOWLING_INCH, 9.375 * BOWLING_INCH),
    (1.797 * 0.5 * BOWLING_INCH, 10.0 * BOWLING_INCH),
    (1.870 * 0.5 * BOWLING_INCH, 10.875 * BOWLING_INCH),
    (2.094 * 0.5 * BOWLING_INCH, 11.75 * BOWLING_INCH),
    (2.406 * 0.5 * BOWLING_INCH, 12.625 * BOWLING_INCH),
    (2.547 * 0.5 * BOWLING_INCH, 13.5 * BOWLING_INCH),
    (1.8 * 0.5 * BOWLING_INCH, 14.35 * BOWLING_INCH),
    (0.0, 15.0 * BOWLING_INCH),
]


# ---------------------------------------------------------------------------
# Randomization ranges
# ---------------------------------------------------------------------------

BALL_START_X_DELTA = 1.5
BALL_START_FIRST_HALF_RATIO = 0.5
DOMINO_SPACING_SCALE_RANGE = (0.85, 1.15)
NUM_DOMINOS_RANGE = (8, 14)
DOMINO_MASS_RANGE = (0.015, 0.05)
RAMP_TILT_DEG_RANGE = (-5.0, 5.0)
CAMERA_RADIUS_SCALE_RANGE = (0.75, 1.25)
BALL_MASS_SCALE_RANGE = (0.5, 1.5)
MAX_SAMPLE_ATTEMPTS = 30


SETUP_PROFILES = {
    "macro_domino": {
        "RAMP_WIDTH": 0.4,
        "RAMP_THICK": 0.03,
        "RAMP_TOP_Z": 0.68,
        "RAMP_LENGTH_X": 1.1,
        "RAMP_START_X": -0.75,
        "RAMP_BOTTOM_Z": 0.03,
        "RAMP_WALL_HEIGHT": 0.17,
        "RAMP_WALL_THICK": 0.018,
        "BALL_RADIUS": 0.105,
        "BALL_MASS_BASE": 0.5,
        "BALL_DROP_HEIGHT": 0.12,
        "DOMINO_DIM_MODE": "sorted",
        "DOMINO_DIM_RANGE": (0.1, 0.3),
        "DOMINO_THICKNESS_RANGE": (0.1, 0.3),
        "DOMINO_DEPTH_RANGE": (0.1, 0.3),
        "DOMINO_HEIGHT_RANGE": (0.1, 0.3),
        "DOMINO_MASS_RANGE": (0.015, 0.05),
        "CAM_BASE_RADIUS": 2.8,
        "CAMERA_LENS": 22.0,
        "CAM_STATIC_ANGLE_DEG": -22.0,
        "CAM_STATIC_HEIGHT": 1.1,
        "BALL_MATERIAL_STYLE": "painted_metal",
        "BALL_RESTITUTION": 0.2,
        "DOMINO_RUNOUT_DISTANCE": 0.0,
    },
    "tennis_domino": {
        "RAMP_WIDTH": 0.14,
        "RAMP_THICK": 0.012,
        "RAMP_TOP_Z": 0.18,
        "RAMP_LENGTH_X": 0.48,
        "RAMP_START_X": -0.34,
        "RAMP_BOTTOM_Z": 0.012,
        "RAMP_WALL_HEIGHT": 0.055,
        "RAMP_WALL_THICK": 0.006,
        "BALL_RADIUS": 0.0335,
        "BALL_MASS_BASE": 0.057,
        "BALL_DROP_HEIGHT": 0.045,
        "DOMINO_DIM_MODE": "explicit",
        "DOMINO_DIM_RANGE": (0.007, 0.05),
        "DOMINO_THICKNESS_RANGE": (0.007, 0.010),
        "DOMINO_DEPTH_RANGE": (0.022, 0.026),
        "DOMINO_HEIGHT_RANGE": (0.043, 0.050),
        "DOMINO_MASS_RANGE": (0.008, 0.015),
        "DOMINO_SPACING_TO_THICKNESS_RATIO": 3.25,
        "CAM_BASE_RADIUS": 1.25,
        "CAMERA_LENS": 30.0,
        "CAM_STATIC_ANGLE_DEG": -20.0,
        "CAM_STATIC_HEIGHT": 0.42,
        "BALL_MATERIAL_STYLE": "tennis_ball",
        "BALL_RESTITUTION": 0.74,
        "DOMINO_RUNOUT_DISTANCE": 0.11,
    },
    "tennis_domino_big_ramp": {
        "RAMP_WIDTH": 0.21,
        "RAMP_THICK": 0.014,
        "RAMP_TOP_Z": 0.29,
        "RAMP_LENGTH_X": 0.76,
        "RAMP_START_X": -0.5,
        "RAMP_BOTTOM_Z": 0.014,
        "RAMP_WALL_HEIGHT": 0.065,
        "RAMP_WALL_THICK": 0.007,
        "BALL_RADIUS": 0.0335,
        "BALL_MASS_BASE": 0.057,
        "BALL_DROP_HEIGHT": 0.05,
        "DOMINO_DIM_MODE": "explicit",
        "DOMINO_DIM_RANGE": (0.007, 0.05),
        "DOMINO_THICKNESS_RANGE": (0.007, 0.010),
        "DOMINO_DEPTH_RANGE": (0.022, 0.026),
        "DOMINO_HEIGHT_RANGE": (0.043, 0.050),
        "DOMINO_MASS_RANGE": (0.008, 0.015),
        "DOMINO_SPACING_TO_THICKNESS_RATIO": 4.4,
        "CAM_BASE_RADIUS": 1.9,
        "CAMERA_LENS": 26.0,
        "CAM_STATIC_ANGLE_DEG": -20.0,
        "CAM_STATIC_HEIGHT": 0.62,
        "BALL_MATERIAL_STYLE": "tennis_ball",
        "BALL_RESTITUTION": 0.74,
        "DOMINO_RUNOUT_DISTANCE": 0.18,
    },
    "bowling_pins_big_ramp": {
        "RAMP_WIDTH": 0.72,
        "RAMP_THICK": 0.028,
        "RAMP_TOP_Z": 0.92,
        "RAMP_LENGTH_X": 2.1,
        "RAMP_START_X": -1.75,
        "RAMP_BOTTOM_Z": 0.0,
        "RAMP_WALL_HEIGHT": 0.0,
        "RAMP_WALL_THICK": 0.0,
        "BALL_RADIUS": 8.595 * 0.5 * BOWLING_INCH,
        "BALL_MASS_BASE": 7.257,
        "BALL_MASS_SCALE_RANGE": (1.0, 1.0),
        "DOMINO_DIM_MODE": "bowling_pin",
        "DOMINO_DIM_RANGE": (0.0, 0.0),
        "DOMINO_THICKNESS_RANGE": (0.0, 0.0),
        "DOMINO_DEPTH_RANGE": (0.0, 0.0),
        "DOMINO_HEIGHT_RANGE": (0.0, 0.0),
        "DOMINO_MASS_RANGE": (1.588, 1.588),
        "DOMINO_SPACING_SCALE_RANGE": (1.0, 1.0),
        "NUM_DOMINOS_RANGE": (10, 10),
        "DOMINO_SPACING_TO_THICKNESS_RATIO": 1.0,
        "CAM_BASE_RADIUS": 5.6,
        "CAMERA_LENS": 30.0,
        "CAM_STATIC_ANGLE_DEG": -18.0,
        "CAM_STATIC_HEIGHT": 1.35,
        "BALL_MATERIAL_STYLE": "bowling_ball",
        "BALL_RESTITUTION": 0.08,
        "DOMINO_RUNOUT_DISTANCE": 0.95,
    },
}


SURFACE_PRESETS = {
    "wood_low_friction": {
        "family": "wood",
        "label": "wood_low_friction",
        "friction": 0.18,
        "base_color": (0.58, 0.37, 0.19),
        "accent_color": (0.35, 0.18, 0.08),
        "roughness": 0.45,
    },
    "wood_mid_friction": {
        "family": "wood",
        "label": "wood_mid_friction",
        "friction": 0.24,
        "base_color": (0.50, 0.30, 0.14),
        "accent_color": (0.26, 0.13, 0.05),
        "roughness": 0.55,
    },
    "concrete_dry": {
        "family": "concrete",
        "label": "concrete_dry",
        "friction": 0.57,
        "base_color": (0.34, 0.35, 0.37),
        "accent_color": (0.25, 0.26, 0.28),
        "roughness": 0.82,
    },
    "concrete_grippy": {
        "family": "concrete",
        "label": "concrete_grippy",
        "friction": 0.65,
        "base_color": (0.40, 0.40, 0.42),
        "accent_color": (0.29, 0.29, 0.31),
        "roughness": 0.9,
    },
}

GROUND_SURFACE_CHOICES = (
    "wood_low_friction",
    "wood_mid_friction",
    "concrete_dry",
    "concrete_grippy",
)

RAMP_SURFACE_CHOICES = (
    "wood_mid_friction",
    "concrete_dry",
    "concrete_grippy",
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def parse_args():
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--setup",
        choices=sorted(SETUP_PROFILES.keys()),
        default=SETUP_NAME,
        help="Named scale/material setup to generate.",
    )
    parser.add_argument("--seed", type=int, help="Random seed for reproducible sampling.")
    parser.add_argument(
        "--attempts",
        type=int,
        default=MAX_SAMPLE_ATTEMPTS,
        help="Maximum rejection-sampling attempts.",
    )
    parser.add_argument(
        "--manifest",
        help="Optional JSON file for sampled parameters. Defaults next to the blend or script.",
    )
    parser.add_argument(
        "--save-blend",
        help="Optional .blend output path. Useful for saving one accepted random draw.",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=1,
        help="Number of accepted scenes to generate.",
    )
    parser.add_argument(
        "--output-dir",
        default="dominoes_experiment",
        help="Directory for rendered videos, JSON manifests, and optional blend files.",
    )
    parser.add_argument(
        "--render",
        action="store_true",
        help="Render the generated scene or batch as MP4 videos.",
    )
    parser.add_argument(
        "--save-all-blends",
        action="store_true",
        help="Save each accepted scene as an individual .blend file.",
    )
    return parser.parse_args(argv)


def clamp(value, low, high):
    return max(low, min(high, value))


def round_float(value, digits=6):
    return round(float(value), digits)


def vector_list(vector):
    return [round_float(vector.x), round_float(vector.y), round_float(vector.z)]


def set_input(node, socket_name, value):
    if socket_name in node.inputs:
        node.inputs[socket_name].default_value = value


def apply_setup_profile(profile_name):
    global SETUP_NAME
    global RAMP_WIDTH, RAMP_THICK, RAMP_TOP_Z, RAMP_LENGTH_X, RAMP_START_X, RAMP_END_X
    global RAMP_BOTTOM_Z, RAMP_WALL_HEIGHT, RAMP_WALL_THICK
    global BALL_RADIUS, BALL_MASS_BASE, BALL_BASE_START_X, BALL_DROP_HEIGHT
    global DOMINO_DIM_MODE, DOMINO_DIM_RANGE, DOMINO_THICKNESS_RANGE
    global DOMINO_DEPTH_RANGE, DOMINO_HEIGHT_RANGE, DOMINO_MASS_RANGE, DOMINO_RUNOUT_DISTANCE
    global CAM_BASE_RADIUS, CAMERA_LENS, CAM_STATIC_ANGLE_DEG, CAM_STATIC_HEIGHT
    global BALL_MATERIAL_STYLE, BALL_RESTITUTION

    profile = SETUP_PROFILES[profile_name]
    SETUP_NAME = profile_name

    for key, value in profile.items():
        globals()[key] = value

    BALL_BASE_START_X = RAMP_START_X
    RAMP_END_X = RAMP_START_X + RAMP_LENGTH_X


def clear_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)

    for block_collection in (
        bpy.data.meshes,
        bpy.data.materials,
        bpy.data.curves,
        bpy.data.node_groups,
        bpy.data.lights,
        bpy.data.cameras,
    ):
        for block in list(block_collection):
            if block.users == 0:
                block_collection.remove(block)

    bpy.ops.outliner.orphans_purge(do_recursive=True)


def setup_scene():
    scene = bpy.context.scene
    scene.use_gravity = True
    scene.gravity = GRAVITY
    scene.frame_start = FRAME_START
    scene.frame_end = FRAME_END
    scene.frame_set(FRAME_START)
    scene.render.fps = FPS
    scene.render.fps_base = 1.0
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 720
    scene.render.resolution_percentage = 100

    if scene.rigidbody_world is None:
        bpy.ops.rigidbody.world_add()

    rbw = scene.rigidbody_world
    rbw.point_cache.frame_start = FRAME_START
    rbw.point_cache.frame_end = FRAME_END
    if hasattr(rbw, "substeps_per_frame"):
        rbw.substeps_per_frame = 30
    if hasattr(rbw, "solver_iterations"):
        rbw.solver_iterations = 60

    return scene


def configure_render_output(scene, frames_dir):
    render = scene.render
    render.image_settings.file_format = "PNG"
    render.filepath = str(frames_dir / "frame_")


def local_ramp_surface_z(x_coord):
    t = (x_coord - RAMP_START_X) / RAMP_LENGTH_X
    return RAMP_TOP_Z * (1.0 - t) ** 2 + RAMP_BOTTOM_Z


def local_ramp_surface_normal(x_coord):
    t = (x_coord - RAMP_START_X) / RAMP_LENGTH_X
    dz_dt = -2.0 * RAMP_TOP_Z * (1.0 - t)
    dz_dx = dz_dt / RAMP_LENGTH_X
    return Vector((-dz_dx, 0.0, 1.0)).normalized()


def local_ramp_surface_point(x_coord, y_coord=0.0):
    return Vector((x_coord, y_coord, local_ramp_surface_z(x_coord)))


def local_ramp_root_space_point(x_coord, y_coord=0.0):
    surface = local_ramp_surface_point(x_coord, y_coord)
    return Vector((surface.x - RAMP_END_X, surface.y, surface.z - RAMP_BOTTOM_Z))


def parent_apply_transform(obj, parent):
    obj.parent = parent
    obj.matrix_parent_inverse = Matrix.Identity(4)


def world_ramp_surface_point(ramp_root, x_coord, y_coord=0.0):
    return ramp_root.matrix_world @ local_ramp_root_space_point(x_coord, y_coord)


def world_ramp_surface_normal(ramp_root, x_coord):
    return (ramp_root.matrix_world.to_3x3() @ local_ramp_surface_normal(x_coord)).normalized()


def ensure_material_slot(obj, material):
    if obj.data.materials:
        obj.data.materials[0] = material
    else:
        obj.data.materials.append(material)


def iter_action_fcurves(action):
    if action is None:
        return []

    if hasattr(action, "fcurves"):
        return list(action.fcurves)

    collected = []
    for slot in getattr(action, "slots", []):
        for channelbag in getattr(slot, "channelbags", []):
            collected.extend(list(getattr(channelbag, "fcurves", [])))
    return collected


def make_wood_material(name, rng, preset):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    out = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    wave = nodes.new("ShaderNodeTexWave")
    noise = nodes.new("ShaderNodeTexNoise")
    mix = nodes.new("ShaderNodeMixRGB")
    ramp = nodes.new("ShaderNodeValToRGB")
    coord = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    bump = nodes.new("ShaderNodeBump")

    out.location = (850, 0)
    bsdf.location = (550, 0)
    ramp.location = (260, 90)
    mix.location = (50, 100)
    wave.location = (-250, 200)
    noise.location = (-250, -50)
    coord.location = (-600, 100)
    mapping.location = (-420, 100)
    bump.location = (330, -160)

    set_input(bsdf, "Roughness", preset["roughness"])
    set_input(bsdf, "Specular IOR Level", 0.3)
    set_input(bsdf, "Metallic", 0.0)

    wave.wave_type = "BANDS"
    wave.bands_direction = "X"
    wave.inputs["Scale"].default_value = rng.uniform(2.0, 5.5)
    wave.inputs["Distortion"].default_value = rng.uniform(3.0, 9.0)
    wave.inputs["Detail"].default_value = rng.uniform(2.0, 4.0)
    wave.inputs["Detail Scale"].default_value = rng.uniform(1.5, 2.5)

    noise.inputs["Scale"].default_value = rng.uniform(12.0, 22.0)
    noise.inputs["Detail"].default_value = rng.uniform(5.0, 8.0)
    noise.inputs["Roughness"].default_value = rng.uniform(0.55, 0.78)

    mix.blend_type = "OVERLAY"
    mix.inputs["Fac"].default_value = rng.uniform(0.45, 0.72)

    color_ramp = ramp.color_ramp
    color_ramp.elements[0].position = 0.0
    color_ramp.elements[0].color = (*preset["accent_color"], 1.0)
    color_ramp.elements[1].position = 1.0
    color_ramp.elements[1].color = (*preset["base_color"], 1.0)
    mid = color_ramp.elements.new(0.5)
    mid.color = (
        (preset["base_color"][0] + preset["accent_color"][0]) * 0.5,
        (preset["base_color"][1] + preset["accent_color"][1]) * 0.5,
        (preset["base_color"][2] + preset["accent_color"][2]) * 0.5,
        1.0,
    )

    bump.inputs["Strength"].default_value = rng.uniform(0.08, 0.18)
    bump.inputs["Distance"].default_value = rng.uniform(0.015, 0.025)

    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    links.new(mix.outputs["Color"], ramp.inputs["Fac"])
    links.new(coord.outputs["Object"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], wave.inputs["Vector"])
    links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
    links.new(wave.outputs["Fac"], mix.inputs["Color1"])
    links.new(noise.outputs["Fac"], mix.inputs["Color2"])
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    return mat


def make_concrete_material(name, rng, preset):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    out = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    noise = nodes.new("ShaderNodeTexNoise")
    ramp = nodes.new("ShaderNodeValToRGB")
    bump = nodes.new("ShaderNodeBump")
    rough_ramp = nodes.new("ShaderNodeValToRGB")
    coord = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")

    out.location = (700, 0)
    bsdf.location = (430, 0)
    ramp.location = (120, 40)
    bump.location = (130, -180)
    rough_ramp.location = (120, -360)
    noise.location = (-230, 0)
    coord.location = (-600, 0)
    mapping.location = (-420, 0)

    set_input(bsdf, "Roughness", preset["roughness"])
    set_input(bsdf, "Specular IOR Level", 0.08)

    noise.inputs["Scale"].default_value = rng.uniform(16.0, 32.0)
    noise.inputs["Detail"].default_value = rng.uniform(6.0, 10.0)
    noise.inputs["Roughness"].default_value = rng.uniform(0.65, 0.88)

    color_ramp = ramp.color_ramp
    color_ramp.elements[0].position = 0.28
    color_ramp.elements[0].color = (
        preset["accent_color"][0],
        preset["accent_color"][1],
        preset["accent_color"][2],
        1.0,
    )
    color_ramp.elements[1].position = 0.74
    color_ramp.elements[1].color = (
        preset["base_color"][0],
        preset["base_color"][1],
        preset["base_color"][2],
        1.0,
    )

    rough_colors = rough_ramp.color_ramp
    rough_colors.elements[0].position = 0.3
    rough_colors.elements[0].color = (0.72, 0.72, 0.72, 1.0)
    rough_colors.elements[1].position = 0.72
    rough_colors.elements[1].color = (0.95, 0.95, 0.95, 1.0)

    bump.inputs["Strength"].default_value = rng.uniform(0.18, 0.34)
    bump.inputs["Distance"].default_value = rng.uniform(0.012, 0.022)

    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    links.new(coord.outputs["Object"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
    links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    links.new(noise.outputs["Fac"], rough_ramp.inputs["Fac"])
    links.new(rough_ramp.outputs["Color"], bsdf.inputs["Roughness"])

    return mat


def make_tennis_ball_material():
    mat = bpy.data.materials.new("Ball_Mat")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    out = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    coord = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    felt_noise = nodes.new("ShaderNodeTexNoise")
    color_noise = nodes.new("ShaderNodeTexNoise")
    seam_wave = nodes.new("ShaderNodeTexWave")
    seam_ramp = nodes.new("ShaderNodeValToRGB")
    color_mix = nodes.new("ShaderNodeMixRGB")
    seam_mix = nodes.new("ShaderNodeMixRGB")
    bump = nodes.new("ShaderNodeBump")

    out.location = (760, 0)
    bsdf.location = (520, 0)
    color_mix.location = (300, 80)
    seam_mix.location = (500, 110)
    seam_ramp.location = (110, 180)
    seam_wave.location = (-120, 180)
    felt_noise.location = (-120, -20)
    color_noise.location = (-120, -200)
    mapping.location = (-360, 0)
    coord.location = (-580, 0)
    bump.location = (290, -180)

    set_input(bsdf, "Base Color", (0.72, 0.82, 0.18, 1.0))
    set_input(bsdf, "Roughness", 0.92)
    set_input(bsdf, "Specular IOR Level", 0.18)
    set_input(bsdf, "Sheen Weight", 0.45)

    mapping.inputs["Rotation"].default_value[0] = math.radians(90.0)

    felt_noise.inputs["Scale"].default_value = 180.0
    felt_noise.inputs["Detail"].default_value = 12.0
    felt_noise.inputs["Roughness"].default_value = 0.7

    color_noise.inputs["Scale"].default_value = 12.0
    color_noise.inputs["Detail"].default_value = 5.0
    color_noise.inputs["Roughness"].default_value = 0.55

    seam_wave.wave_type = "BANDS"
    seam_wave.bands_direction = "Z"
    seam_wave.inputs["Scale"].default_value = 2.4
    seam_wave.inputs["Distortion"].default_value = 6.0
    seam_wave.inputs["Detail"].default_value = 3.0
    seam_wave.inputs["Detail Scale"].default_value = 1.7

    seam_colors = seam_ramp.color_ramp
    seam_colors.elements[0].position = 0.47
    seam_colors.elements[0].color = (0.0, 0.0, 0.0, 1.0)
    seam_colors.elements[1].position = 0.53
    seam_colors.elements[1].color = (1.0, 1.0, 1.0, 1.0)
    seam_mid = seam_colors.elements.new(0.50)
    seam_mid.color = (1.0, 1.0, 1.0, 1.0)

    color_mix.blend_type = "MULTIPLY"
    color_mix.inputs["Fac"].default_value = 0.22
    color_mix.inputs["Color1"].default_value = (0.74, 0.84, 0.20, 1.0)
    seam_mix.inputs["Color2"].default_value = (0.98, 0.98, 0.95, 1.0)

    bump.inputs["Strength"].default_value = 0.028
    bump.inputs["Distance"].default_value = 0.003

    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    links.new(coord.outputs["Object"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], felt_noise.inputs["Vector"])
    links.new(mapping.outputs["Vector"], color_noise.inputs["Vector"])
    links.new(mapping.outputs["Vector"], seam_wave.inputs["Vector"])
    links.new(color_noise.outputs["Color"], color_mix.inputs["Color2"])
    links.new(seam_wave.outputs["Color"], seam_ramp.inputs["Fac"])
    links.new(color_mix.outputs["Color"], seam_mix.inputs["Color1"])
    links.new(seam_ramp.outputs["Color"], seam_mix.inputs["Fac"])
    links.new(seam_mix.outputs["Color"], bsdf.inputs["Base Color"])
    links.new(felt_noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    return mat


def make_bowling_ball_material():
    mat = bpy.data.materials.new("Ball_Mat")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    out = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    coord = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    noise = nodes.new("ShaderNodeTexNoise")
    ramp = nodes.new("ShaderNodeValToRGB")
    bump = nodes.new("ShaderNodeBump")

    out.location = (680, 0)
    bsdf.location = (420, 0)
    ramp.location = (140, 80)
    bump.location = (140, -140)
    noise.location = (-140, 0)
    mapping.location = (-360, 0)
    coord.location = (-560, 0)

    set_input(bsdf, "Base Color", (0.10, 0.10, 0.12, 1.0))
    set_input(bsdf, "Roughness", 0.16)
    set_input(bsdf, "Specular IOR Level", 0.62)
    set_input(bsdf, "Coat Weight", 0.38)
    set_input(bsdf, "Coat Roughness", 0.08)

    noise.inputs["Scale"].default_value = 18.0
    noise.inputs["Detail"].default_value = 5.0
    noise.inputs["Roughness"].default_value = 0.42

    colors = ramp.color_ramp
    colors.elements[0].position = 0.22
    colors.elements[0].color = (0.03, 0.03, 0.035, 1.0)
    colors.elements[1].position = 0.88
    colors.elements[1].color = (0.18, 0.18, 0.22, 1.0)

    bump.inputs["Strength"].default_value = 0.01
    bump.inputs["Distance"].default_value = 0.001

    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    links.new(coord.outputs["Object"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
    links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    links.new(noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    return mat


def make_bowling_pin_material():
    mat = bpy.data.materials.new("Pin_Mat")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    out = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    coord = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    stripe_gradient = nodes.new("ShaderNodeTexGradient")
    stripe_ramp = nodes.new("ShaderNodeValToRGB")
    body_noise = nodes.new("ShaderNodeTexNoise")
    body_mix = nodes.new("ShaderNodeMixRGB")
    bump = nodes.new("ShaderNodeBump")

    out.location = (760, 0)
    bsdf.location = (520, 0)
    body_mix.location = (290, 80)
    stripe_ramp.location = (80, 80)
    stripe_gradient.location = (-160, 120)
    body_noise.location = (-160, -120)
    mapping.location = (-400, 0)
    coord.location = (-600, 0)
    bump.location = (300, -160)

    set_input(bsdf, "Roughness", 0.24)
    set_input(bsdf, "Specular IOR Level", 0.55)
    set_input(bsdf, "Coat Weight", 0.2)

    stripe_gradient.gradient_type = "LINEAR"
    mapping.inputs["Rotation"].default_value[1] = math.radians(90.0)

    colors = stripe_ramp.color_ramp
    colors.elements[0].position = 0.0
    colors.elements[0].color = (0.97, 0.97, 0.95, 1.0)
    colors.elements[1].position = 1.0
    colors.elements[1].color = (0.97, 0.97, 0.95, 1.0)
    stripe_a = colors.elements.new(0.77)
    stripe_a.color = (0.66, 0.08, 0.08, 1.0)
    stripe_b = colors.elements.new(0.83)
    stripe_b.color = (0.97, 0.97, 0.95, 1.0)
    stripe_c = colors.elements.new(0.87)
    stripe_c.color = (0.66, 0.08, 0.08, 1.0)
    stripe_d = colors.elements.new(0.93)
    stripe_d.color = (0.97, 0.97, 0.95, 1.0)

    body_noise.inputs["Scale"].default_value = 40.0
    body_noise.inputs["Detail"].default_value = 5.0
    body_noise.inputs["Roughness"].default_value = 0.45

    body_mix.blend_type = "MULTIPLY"
    body_mix.inputs["Fac"].default_value = 0.08
    body_mix.inputs["Color2"].default_value = (0.95, 0.95, 0.93, 1.0)

    bump.inputs["Strength"].default_value = 0.008
    bump.inputs["Distance"].default_value = 0.001

    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    links.new(coord.outputs["Object"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], stripe_gradient.inputs["Vector"])
    links.new(mapping.outputs["Vector"], body_noise.inputs["Vector"])
    links.new(stripe_gradient.outputs["Fac"], stripe_ramp.inputs["Fac"])
    links.new(stripe_ramp.outputs["Color"], body_mix.inputs["Color1"])
    links.new(body_noise.outputs["Color"], body_mix.inputs["Color2"])
    links.new(body_mix.outputs["Color"], bsdf.inputs["Base Color"])
    links.new(body_noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    return mat


def make_ball_material():
    if BALL_MATERIAL_STYLE == "tennis_ball":
        return make_tennis_ball_material()
    if BALL_MATERIAL_STYLE == "bowling_ball":
        return make_bowling_ball_material()

    mat = bpy.data.materials.new("Ball_Mat")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    set_input(bsdf, "Base Color", (0.8, 0.15, 0.1, 1.0))
    set_input(bsdf, "Metallic", 0.95)
    set_input(bsdf, "Roughness", 0.2)
    set_input(bsdf, "Specular IOR Level", 0.8)
    set_input(bsdf, "Anisotropic", 0.2)
    return mat


def make_domino_material():
    if DOMINO_DIM_MODE == "bowling_pin":
        return make_bowling_pin_material()

    mat = bpy.data.materials.new("Domino_Mat")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    out = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    coord = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    gradient = nodes.new("ShaderNodeTexGradient")
    side_ramp = nodes.new("ShaderNodeValToRGB")
    body_noise = nodes.new("ShaderNodeTexNoise")
    speckle_noise = nodes.new("ShaderNodeTexNoise")
    body_mix = nodes.new("ShaderNodeMixRGB")
    final_mix = nodes.new("ShaderNodeMixRGB")
    bump = nodes.new("ShaderNodeBump")

    out.location = (780, 0)
    bsdf.location = (560, 0)
    final_mix.location = (320, 80)
    body_mix.location = (80, 120)
    side_ramp.location = (80, -80)
    gradient.location = (-160, -80)
    body_noise.location = (-180, 130)
    speckle_noise.location = (-180, -260)
    mapping.location = (-420, 0)
    coord.location = (-620, 0)
    bump.location = (310, -180)

    set_input(bsdf, "Roughness", 0.15)
    set_input(bsdf, "Specular IOR Level", 0.5)

    mapping.inputs["Rotation"].default_value[1] = math.radians(90.0)

    gradient.gradient_type = "LINEAR"

    body_noise.inputs["Scale"].default_value = 55.0
    body_noise.inputs["Detail"].default_value = 7.0
    body_noise.inputs["Roughness"].default_value = 0.5

    speckle_noise.inputs["Scale"].default_value = 260.0
    speckle_noise.inputs["Detail"].default_value = 3.0
    speckle_noise.inputs["Roughness"].default_value = 0.35

    side_colors = side_ramp.color_ramp
    side_colors.elements[0].position = 0.34
    side_colors.elements[0].color = (0.02, 0.02, 0.025, 1.0)
    side_colors.elements[1].position = 0.66
    side_colors.elements[1].color = (0.98, 0.96, 0.91, 1.0)
    side_edge = side_colors.elements.new(0.46)
    side_edge.color = (0.98, 0.96, 0.91, 1.0)
    side_inner = side_colors.elements.new(0.54)
    side_inner.color = (0.98, 0.96, 0.91, 1.0)

    body_mix.blend_type = "MULTIPLY"
    body_mix.inputs["Fac"].default_value = 0.18
    body_mix.inputs["Color1"].default_value = (0.96, 0.94, 0.89, 1.0)
    final_mix.blend_type = "MIX"

    bump.inputs["Strength"].default_value = 0.02
    bump.inputs["Distance"].default_value = 0.0015

    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    links.new(coord.outputs["Object"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], gradient.inputs["Vector"])
    links.new(mapping.outputs["Vector"], body_noise.inputs["Vector"])
    links.new(mapping.outputs["Vector"], speckle_noise.inputs["Vector"])
    links.new(body_noise.outputs["Color"], body_mix.inputs["Color2"])
    links.new(gradient.outputs["Fac"], side_ramp.inputs["Fac"])
    links.new(body_mix.outputs["Color"], final_mix.inputs["Color1"])
    links.new(side_ramp.outputs["Color"], final_mix.inputs["Color2"])
    links.new(speckle_noise.outputs["Fac"], final_mix.inputs["Fac"])
    links.new(final_mix.outputs["Color"], bsdf.inputs["Base Color"])
    links.new(body_noise.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    return mat


def build_surface_material(name, rng, preset_name):
    preset = SURFACE_PRESETS[preset_name]
    if preset["family"] == "wood":
        return make_wood_material(name, rng, preset)
    return make_concrete_material(name, rng, preset)


def create_ground(material, friction):
    slab_thickness = 0.04
    bpy.ops.mesh.primitive_cube_add(
        size=2.0,
        location=(0.0, 0.0, GROUND_PLANE_Z - slab_thickness / 2.0),
    )
    ground = bpy.context.active_object
    ground.name = "Ground"
    ground.scale = (20.0, 20.0, slab_thickness / 2.0)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    ensure_material_slot(ground, material)
    bpy.ops.rigidbody.object_add(type="PASSIVE")
    ground.rigid_body.collision_shape = "BOX"
    ground.rigid_body.friction = friction
    ground.rigid_body.restitution = 0.1
    return ground


def create_ramp_root(tilt_deg):
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(RAMP_END_X, 0.0, RAMP_BOTTOM_Z))
    root = bpy.context.active_object
    root.name = "RampRig"
    root.rotation_euler = (0.0, math.radians(tilt_deg), 0.0)
    root.empty_display_size = 0.6
    return root


def create_ramp_mesh(material, friction):
    bm = bmesh.new()
    half_width = RAMP_WIDTH / 2.0
    prev_top = None
    prev_bottom = None

    for index in range(RAMP_SEGMENTS + 1):
        t = index / RAMP_SEGMENTS
        x_coord = RAMP_START_X + RAMP_LENGTH_X * t
        root_space = local_ramp_root_space_point(x_coord)
        x_local = root_space.x
        z_top = root_space.z
        z_bottom = z_top - RAMP_THICK
        top_left = bm.verts.new((x_local, -half_width, z_top))
        top_right = bm.verts.new((x_local, half_width, z_top))
        bottom_right = bm.verts.new((x_local, half_width, z_bottom))
        bottom_left = bm.verts.new((x_local, -half_width, z_bottom))

        if prev_top is not None:
            prev_top_left, prev_top_right = prev_top
            prev_bottom_left, prev_bottom_right = prev_bottom
            bm.faces.new([prev_top_left, prev_top_right, top_right, top_left])
            bm.faces.new([prev_bottom_left, bottom_left, bottom_right, prev_bottom_right])
            bm.faces.new([prev_top_left, top_left, bottom_left, prev_bottom_left])
            bm.faces.new([prev_top_right, prev_bottom_right, bottom_right, top_right])

        prev_top = (top_left, top_right)
        prev_bottom = (bottom_left, bottom_right)

    bm.normal_update()
    bmesh.ops.holes_fill(bm, edges=bm.edges, sides=4)
    mesh = bpy.data.meshes.new("ParabolicRamp_Mesh")
    bm.to_mesh(mesh)
    bm.free()

    ramp = bpy.data.objects.new("Ramp", mesh)
    bpy.context.collection.objects.link(ramp)
    ensure_material_slot(ramp, material)
    bpy.context.view_layer.objects.active = ramp
    ramp.select_set(True)
    bpy.ops.rigidbody.object_add(type="PASSIVE")
    ramp.rigid_body.collision_shape = "MESH"
    ramp.rigid_body.friction = friction
    ramp.rigid_body.restitution = 0.05
    ramp.rigid_body.collision_margin = 0.001
    return ramp


def create_ramp_walls(material, friction):
    return []


def create_ball(material, ramp_root, ball_start_x, ball_mass):
    world_surface = world_ramp_surface_point(ramp_root, ball_start_x)
    world_normal = world_ramp_surface_normal(ramp_root, ball_start_x)
    world_center = world_surface + world_normal * (BALL_RADIUS + BALL_SURFACE_CLEARANCE)

    bpy.ops.mesh.primitive_uv_sphere_add(
        radius=BALL_RADIUS,
        segments=32,
        ring_count=16,
        location=world_center,
    )
    ball = bpy.context.active_object
    ball.name = "Ball"
    bpy.ops.object.shade_smooth()
    ensure_material_slot(ball, material)
    bpy.ops.rigidbody.object_add(type="ACTIVE")
    ball.rigid_body.mass = ball_mass
    ball.rigid_body.collision_shape = "SPHERE"
    ball.rigid_body.friction = 0.6
    ball.rigid_body.restitution = BALL_RESTITUTION
    ball.rigid_body.linear_damping = 0.02
    ball.rigid_body.angular_damping = 0.05
    ball.rigid_body.collision_margin = 0.001
    if hasattr(ball.rigid_body, "use_deactivation"):
        ball.rigid_body.use_deactivation = False
    return ball, world_surface, world_center


def create_bowling_pin_object(name, material, location, mass):
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    verts = []
    faces = []
    segments = 32
    rings = []

    for radius, z_coord in BOWLING_PIN_PROFILE:
        shifted_z = z_coord - BOWLING_PIN_CG_HEIGHT
        if radius <= 1e-6:
            rings.append(("pole", len(verts)))
            verts.append((0.0, 0.0, shifted_z))
            continue

        start_index = len(verts)
        for segment in range(segments):
            angle = (2.0 * math.pi * segment) / segments
            verts.append((radius * math.cos(angle), radius * math.sin(angle), shifted_z))
        rings.append(("ring", start_index))

    for ring_index in range(len(rings) - 1):
        current_type, current_index = rings[ring_index]
        next_type, next_index = rings[ring_index + 1]

        if current_type == "pole" and next_type == "ring":
            for segment in range(segments):
                next_segment = (segment + 1) % segments
                faces.append((current_index, next_index + next_segment, next_index + segment))
        elif current_type == "ring" and next_type == "pole":
            for segment in range(segments):
                next_segment = (segment + 1) % segments
                faces.append((current_index + segment, current_index + next_segment, next_index))
        else:
            for segment in range(segments):
                next_segment = (segment + 1) % segments
                faces.append(
                    (
                        current_index + segment,
                        current_index + next_segment,
                        next_index + next_segment,
                        next_index + segment,
                    )
                )

    mesh.from_pydata(verts, [], faces)
    mesh.update()
    mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))

    pin = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(pin)
    pin.location = location
    ensure_material_slot(pin, material)
    bpy.context.view_layer.objects.active = pin
    bpy.ops.rigidbody.object_add(type="ACTIVE")
    pin.rigid_body.mass = mass
    pin.rigid_body.collision_shape = "CONVEX_HULL"
    pin.rigid_body.friction = 0.32
    pin.rigid_body.restitution = 0.02
    pin.rigid_body.linear_damping = 0.04
    pin.rigid_body.angular_damping = 0.08
    if hasattr(pin.rigid_body, "use_margin"):
        pin.rigid_body.use_margin = False
    pin.rigid_body.collision_margin = 0.0
    if hasattr(pin.rigid_body, "use_deactivation"):
        pin.rigid_body.use_deactivation = True
    return pin


def create_dominos(material, ramp_root, num_dominos, spacing, domino_mass, domino_dims):
    if DOMINO_DIM_MODE == "bowling_pin":
        dominos = []
        ramp_exit_world = world_ramp_surface_point(ramp_root, RAMP_END_X)
        first_domino_x = ramp_exit_world.x + max(
            DOMINO_RUNOUT_DISTANCE,
            BALL_RADIUS * 2.8,
        )
        row_step = spacing * math.sqrt(3.0) * 0.5
        last_domino_x = first_domino_x + 3.0 * row_step

        pin_index = 1
        for row in range(4):
            row_x = first_domino_x + row * row_step
            row_y_offset = -0.5 * row * spacing
            for col in range(row + 1):
                row_y = row_y_offset + col * spacing
                pin = create_bowling_pin_object(
                    f"Pin_{pin_index}",
                    material,
                    (row_x, row_y, GROUND_PLANE_Z + BOWLING_PIN_CG_HEIGHT),
                    domino_mass,
                )
                dominos.append(pin)
                pin_index += 1

        return dominos, None, first_domino_x, last_domino_x

    dominos = []
    domino_thickness = domino_dims["thickness"]
    domino_depth = domino_dims["depth"]
    domino_height = domino_dims["height"]
    rotated_half_height = domino_height * 0.5
    ramp_exit_world = world_ramp_surface_point(ramp_root, RAMP_END_X)
    first_domino_x = ramp_exit_world.x + max(
        DOMINO_RUNOUT_DISTANCE,
        BALL_RADIUS * 2.2,
        spacing * 1.5,
    )
    last_domino_x = first_domino_x + (num_dominos - 1) * spacing

    for index in range(num_dominos):
        dx = first_domino_x + index * spacing
        dz = GROUND_PLANE_Z + rotated_half_height + DOMINO_SPAWN_Z
        bpy.ops.mesh.primitive_cube_add(size=2.0, location=(dx, 0.0, dz))
        domino = bpy.context.active_object
        domino.name = "Domino_%d" % (index + 1)
        domino.scale = (domino_thickness / 2.0, domino_depth / 2.0, domino_height / 2.0)
        ensure_material_slot(domino, material)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        domino.rotation_euler = (0.0, -math.radians(DOMINO_TILT_DEG), 0.0)
        bpy.ops.rigidbody.object_add(type="ACTIVE")
        domino.rigid_body.mass = domino_mass
        domino.rigid_body.collision_shape = "BOX"
        domino.rigid_body.friction = 0.8
        domino.rigid_body.restitution = 0.0
        domino.rigid_body.linear_damping = 0.0
        domino.rigid_body.angular_damping = 0.0
        if hasattr(domino.rigid_body, "use_margin"):
            domino.rigid_body.use_margin = False
        domino.rigid_body.collision_margin = 0.0
        if hasattr(domino.rigid_body, "use_deactivation"):
            domino.rigid_body.use_deactivation = True
        if hasattr(domino.rigid_body, "deactivate_linear_velocity"):
            domino.rigid_body.deactivate_linear_velocity = 0.05
        if hasattr(domino.rigid_body, "deactivate_angular_velocity"):
            domino.rigid_body.deactivate_angular_velocity = 0.05
        dominos.append(domino)
    return dominos, None, first_domino_x, last_domino_x


def create_camera(scene, ramp_root, last_domino_x, orbit_radius, ball_start_center, domino_height):
    ramp_start_world = world_ramp_surface_point(ramp_root, RAMP_START_X)
    scene_center_x = (ramp_start_world.x + last_domino_x) / 2.0
    scene_center_z = max(
        domino_height,
        (ramp_start_world.z + 2.0 * ball_start_center.z + domino_height) / 4.0,
    )

    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(scene_center_x, 0.0, scene_center_z))
    target = bpy.context.active_object
    target.name = "CameraTarget"
    target.empty_display_size = 0.5

    cam_data = bpy.data.cameras.new("Camera")
    cam_data.lens = CAMERA_LENS
    cam_obj = bpy.data.objects.new("Camera", cam_data)
    bpy.context.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    track = cam_obj.constraints.new(type="TRACK_TO")
    track.target = target
    track.track_axis = "TRACK_NEGATIVE_Z"
    track.up_axis = "UP_Y"

    angle = math.radians(CAM_STATIC_ANGLE_DEG)
    cam_x = scene_center_x + orbit_radius * math.sin(angle)
    cam_y = -orbit_radius * math.cos(angle)
    cam_obj.location = (cam_x, cam_y, CAM_STATIC_HEIGHT)

    return cam_obj, target


def create_lights():
    sun_data = bpy.data.lights.new("Sun", type="SUN")
    sun_data.energy = 4.0
    sun_data.color = (1.0, 0.95, 0.88)
    sun = bpy.data.objects.new("Sun", sun_data)
    bpy.context.collection.objects.link(sun)
    sun.location = (0.0, 0.0, 20.0)
    sun.rotation_euler = (math.radians(35.0), math.radians(15.0), 0.0)

    fill_data = bpy.data.lights.new("FillLight", type="AREA")
    fill_data.energy = 150.0
    fill_data.size = 10.0
    fill_data.color = (0.8, 0.85, 1.0)
    fill = bpy.data.objects.new("FillLight", fill_data)
    bpy.context.collection.objects.link(fill)
    fill.location = (5.0, 15.0, 6.0)
    fill.rotation_euler = (math.radians(110.0), 0.0, math.radians(180.0))
    return sun, fill


def create_world():
    scene = bpy.context.scene
    world = bpy.data.worlds.get("World")
    if world is None:
        world = bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True

    nodes = world.node_tree.nodes
    links = world.node_tree.links
    nodes.clear()

    bg = nodes.new("ShaderNodeBackground")
    grad = nodes.new("ShaderNodeTexGradient")
    ramp = nodes.new("ShaderNodeValToRGB")
    out = nodes.new("ShaderNodeOutputWorld")

    grad.location = (-120, 0)
    ramp.location = (120, 0)
    bg.location = (340, 0)
    out.location = (560, 0)

    bg.inputs["Strength"].default_value = 0.5
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (0.02, 0.02, 0.04, 1.0)
    ramp.color_ramp.elements[1].position = 1.0
    ramp.color_ramp.elements[1].color = (0.12, 0.14, 0.2, 1.0)

    links.new(grad.outputs["Fac"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bg.inputs["Color"])
    links.new(bg.outputs["Background"], out.inputs["Surface"])
    return world


def sample_ball_start_x(rng):
    requested_min = BALL_BASE_START_X - BALL_START_X_DELTA
    requested_max = BALL_BASE_START_X + BALL_START_X_DELTA
    first_half_min = RAMP_START_X
    first_half_max = RAMP_START_X + RAMP_LENGTH_X * BALL_START_FIRST_HALF_RATIO
    valid_min = max(requested_min, first_half_min)
    valid_max = min(requested_max, first_half_max)
    if valid_min > valid_max:
        raise RuntimeError("No valid ball start range remains after applying constraints.")
    return rng.uniform(valid_min, valid_max), (valid_min, valid_max)


def sample_surface_preset(rng, choices):
    return rng.choice(choices)


def sample_domino_dimensions(rng):
    if DOMINO_DIM_MODE == "bowling_pin":
        max_diameter = 4.766 * BOWLING_INCH
        return {
            "thickness": max_diameter,
            "depth": max_diameter,
            "height": 15.0 * BOWLING_INCH,
            "center_spacing": BOWLING_PIN_CENTER_SPACING,
        }

    if DOMINO_DIM_MODE == "sorted":
        dims = sorted(
            [
                rng.uniform(*DOMINO_DIM_RANGE),
                rng.uniform(*DOMINO_DIM_RANGE),
                rng.uniform(*DOMINO_DIM_RANGE),
            ]
        )
        return {
            "thickness": dims[0],
            "depth": dims[1],
            "height": dims[2],
        }

    return {
        "thickness": rng.uniform(*DOMINO_THICKNESS_RANGE),
        "depth": rng.uniform(*DOMINO_DEPTH_RANGE),
        "height": rng.uniform(*DOMINO_HEIGHT_RANGE),
    }


def sample_parameters(seed):
    rng = random.Random(seed)
    ball_start_x, effective_ball_range = sample_ball_start_x(rng)
    domino_dims = sample_domino_dimensions(rng)
    if DOMINO_DIM_MODE == "bowling_pin":
        domino_spacing = domino_dims["center_spacing"] * rng.uniform(*DOMINO_SPACING_SCALE_RANGE)
        num_dominos = 10
        domino_mass = rng.uniform(*DOMINO_MASS_RANGE)
    else:
        domino_spacing = (
            domino_dims["thickness"]
            * DOMINO_SPACING_TO_THICKNESS_RATIO
            * rng.uniform(*DOMINO_SPACING_SCALE_RANGE)
        )
        num_dominos = rng.randint(*NUM_DOMINOS_RANGE)
        domino_mass = rng.uniform(*DOMINO_MASS_RANGE)

    sample = {
        "attempt_seed": seed,
        "ball_start_x": ball_start_x,
        "ball_mass": BALL_MASS_BASE * rng.uniform(*BALL_MASS_SCALE_RANGE),
        "effective_ball_start_x_range": effective_ball_range,
        "domino_dims": domino_dims,
        "domino_spacing": domino_spacing,
        "num_dominos": num_dominos,
        "domino_mass": domino_mass,
        "ramp_tilt_deg": rng.uniform(*RAMP_TILT_DEG_RANGE),
        "camera_radius": CAM_BASE_RADIUS * rng.uniform(*CAMERA_RADIUS_SCALE_RANGE),
        "ground_surface": sample_surface_preset(rng, GROUND_SURFACE_CHOICES),
        "ramp_surface": sample_surface_preset(rng, RAMP_SURFACE_CHOICES),
    }
    return sample


def build_scene_from_sample(sample):
    clear_scene()
    scene = setup_scene()
    rng = random.Random(sample["attempt_seed"])

    ground_material = build_surface_material("Ground_Mat", rng, sample["ground_surface"])
    ramp_material = build_surface_material("Ramp_Mat", rng, sample["ramp_surface"])
    ball_material = make_ball_material()
    domino_material = make_domino_material()

    ground_preset = SURFACE_PRESETS[sample["ground_surface"]]
    ramp_preset = SURFACE_PRESETS[sample["ramp_surface"]]

    ground = create_ground(ground_material, ground_preset["friction"])
    ramp_root = create_ramp_root(sample["ramp_tilt_deg"])
    ramp = create_ramp_mesh(ramp_material, ramp_preset["friction"])
    walls = []
    parent_apply_transform(ramp, ramp_root)
    for wall in walls:
        parent_apply_transform(wall, ramp_root)

    ball, ball_surface_world, ball_center_world = create_ball(
        ball_material,
        ramp_root,
        sample["ball_start_x"],
        sample["ball_mass"],
    )

    dominos, backstop, first_domino_x, last_domino_x = create_dominos(
        domino_material,
        ramp_root,
        sample["num_dominos"],
        sample["domino_spacing"],
        sample["domino_mass"],
        sample["domino_dims"],
    )
    if backstop is not None:
        ensure_material_slot(backstop, wall_material)

    camera, camera_target = create_camera(
        scene,
        ramp_root,
        last_domino_x,
        sample["camera_radius"],
        ball_center_world,
        sample["domino_dims"]["height"],
    )

    create_lights()
    create_world()

    bpy.ops.ptcache.free_bake_all()

    metadata = {
        "ground_friction": ground_preset["friction"],
        "ramp_friction": ramp_preset["friction"],
        "ball_surface_world": vector_list(ball_surface_world),
        "ball_center_world_frame1": vector_list(ball_center_world),
        "ball_drop_height": round_float(0.0),
        "ball_surface_clearance": round_float(BALL_SURFACE_CLEARANCE),
        "ball_mass": round_float(sample["ball_mass"]),
        "ball_restitution": round_float(BALL_RESTITUTION),
        "domino_dims": {
            "thickness": round_float(sample["domino_dims"]["thickness"]),
            "depth": round_float(sample["domino_dims"]["depth"]),
            "height": round_float(sample["domino_dims"]["height"]),
        },
        "ramp_start_world": vector_list(world_ramp_surface_point(ramp_root, RAMP_START_X)),
        "ramp_end_world": vector_list(world_ramp_surface_point(ramp_root, RAMP_END_X)),
        "first_domino_x": round_float(first_domino_x),
        "last_domino_x": round_float(last_domino_x),
    }

    return {
        "scene": scene,
        "ground": ground,
        "ramp_root": ramp_root,
        "ramp": ramp,
        "walls": walls,
        "ball": ball,
        "dominos": dominos,
        "backstop": backstop,
        "camera": camera,
        "camera_target": camera_target,
        "metadata": metadata,
    }


def object_fully_visible(scene, camera, obj, margin=0.01):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    obj_eval = obj.evaluated_get(depsgraph)
    bbox_corners = [obj_eval.matrix_world @ Vector(corner) for corner in obj_eval.bound_box]

    for corner in bbox_corners:
        view = world_to_camera_view(scene, camera, corner)
        if view.z <= 0.0:
            return False
        if view.x < margin or view.x > 1.0 - margin:
            return False
        if view.y < margin or view.y > 1.0 - margin:
            return False

    return True


def validate_ball_visibility(scene, camera, ball):
    for frame in (scene.frame_start, scene.frame_end):
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        if not object_fully_visible(scene, camera, ball):
            return False, frame
    return True, None


def default_manifest_path():
    if bpy.data.filepath:
        blend_path = Path(bpy.data.filepath)
        return blend_path.parent / ("%s.randomization.json" % blend_path.stem)
    return Path.cwd() / "ghalab.randomization.json"


def write_manifest(path_string, payload):
    path = Path(path_string) if path_string else default_manifest_path()
    resolved = Path(bpy.path.abspath(str(path)))
    resolved.write_text(json.dumps(payload, indent=2, default=str))
    return resolved


def save_blend(filepath):
    resolved = bpy.path.abspath(filepath)
    bpy.ops.wm.save_as_mainfile(filepath=resolved)
    return resolved


def ensure_output_dir(path_string):
    path = Path(bpy.path.abspath(path_string))
    path.mkdir(parents=True, exist_ok=True)
    return path


def resolve_ffmpeg():
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required for video encoding but was not found on PATH.")
    return ffmpeg


def generate_accepted_scene(base_seed, max_attempts):
    seed_rng = random.Random(base_seed)

    for attempt_index in range(1, max_attempts + 1):
        attempt_seed = seed_rng.randrange(0, 2**31 - 1)
        sample = sample_parameters(attempt_seed)
        scene_objects = build_scene_from_sample(sample)
        ok, failed_frame = validate_ball_visibility(
            scene_objects["scene"],
            scene_objects["camera"],
            scene_objects["ball"],
        )
        if ok:
            sample["accepted_attempt"] = attempt_index
            sample["validation"] = {
                "ball_visible_frame_start": True,
                "ball_visible_frame_end": True,
            }
            sample["resolved"] = scene_objects["metadata"]
            return sample, scene_objects

        print(
            "Rejected sample attempt %d (seed=%d): ball not fully visible at frame %d"
            % (attempt_index, attempt_seed, failed_frame)
        )

    raise RuntimeError(
        "Could not find a valid sample in %d attempts. Increase --attempts or relax constraints."
        % max_attempts
    )


def print_summary(sample):
    print("=" * 72)
    print("Accepted randomized ghalab scene")
    print("=" * 72)
    print("setup               :", SETUP_NAME)
    print("seed                :", sample["attempt_seed"])
    print("accepted attempt    :", sample["accepted_attempt"])
    print(
        "ball start x        : %.4f m (effective allowed range %.4f .. %.4f)"
        % (
            sample["ball_start_x"],
            sample["effective_ball_start_x_range"][0],
            sample["effective_ball_start_x_range"][1],
        )
    )
    print("domino spacing      : %.4f m" % sample["domino_spacing"])
    print("num dominos         :", sample["num_dominos"])
    print("domino mass         : %.4f kg (shared)" % sample["domino_mass"])
    print("ramp tilt           : %.4f deg" % sample["ramp_tilt_deg"])
    print("camera radius       : %.4f m" % sample["camera_radius"])
    print(
        "ground preset       : %s (friction %.3f)"
        % (sample["ground_surface"], sample["resolved"]["ground_friction"])
    )
    print(
        "ramp preset         : %s (friction %.3f)"
        % (sample["ramp_surface"], sample["resolved"]["ramp_friction"])
    )
    print("ball center frame 1 : %s" % sample["resolved"]["ball_center_world_frame1"])
    print("ramp start world    : %s" % sample["resolved"]["ramp_start_world"])
    print("ramp end world      : %s" % sample["resolved"]["ramp_end_world"])


def build_scene_metadata(sample, scene_index):
    return {
        "scene_id": "scene_%03d" % scene_index,
        "setup": SETUP_NAME,
        "seed": sample["attempt_seed"],
        "accepted_attempt": sample["accepted_attempt"],
        "render": {
            "resolution": [1280, 720],
            "fps": FPS,
            "duration_seconds": VIDEO_DURATION_SECONDS,
            "frame_start": FRAME_START,
            "frame_end": FRAME_END,
        },
        "materials": {
            "ground": {
                "preset": sample["ground_surface"],
                "family": SURFACE_PRESETS[sample["ground_surface"]]["family"],
                "friction": sample["resolved"]["ground_friction"],
            },
            "ramp": {
                "preset": sample["ramp_surface"],
                "family": SURFACE_PRESETS[sample["ramp_surface"]]["family"],
                "friction": sample["resolved"]["ramp_friction"],
            },
            "ball": {
                "type": BALL_MATERIAL_STYLE,
                "radius_m": BALL_RADIUS,
                "restitution": sample["resolved"]["ball_restitution"],
            },
            "domino": {
                "type": "painted_domino",
            },
        },
        "ball": {
            "radius_m": BALL_RADIUS,
            "mass_kg": sample["resolved"]["ball_mass"],
            "start_x_m": sample["ball_start_x"],
            "drop_height_m": sample["resolved"]["ball_drop_height"],
            "surface_clearance_m": sample["resolved"]["ball_surface_clearance"],
            "restitution": sample["resolved"]["ball_restitution"],
            "center_world_frame1": sample["resolved"]["ball_center_world_frame1"],
        },
        "dominos": {
            "count": sample["num_dominos"],
            "spacing_m": sample["domino_spacing"],
            "mass_kg_each": sample["domino_mass"],
            "dimensions_m": sample["resolved"]["domino_dims"],
        },
        "camera": {
            "orbit_radius_m": sample["camera_radius"],
        },
        "ramp": {
            "tilt_deg": sample["ramp_tilt_deg"],
            "start_world": sample["resolved"]["ramp_start_world"],
            "end_world": sample["resolved"]["ramp_end_world"],
        },
        "validation": sample["validation"],
    }


def encode_video_from_frames(frames_dir, video_path):
    ffmpeg = resolve_ffmpeg()
    pattern = str(frames_dir / "frame_%04d.png")
    command = [
        ffmpeg,
        "-y",
        "-framerate",
        str(FPS),
        "-i",
        pattern,
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(video_path),
    ]
    subprocess.run(command, check=True)


def bake_simulation(scene):
    scene.frame_set(scene.frame_start)
    bpy.context.view_layer.update()
    bpy.ops.ptcache.free_bake_all()
    bpy.ops.ptcache.bake_all(bake=True)


def render_scene(scene, scene_id, output_dir):
    frames_dir = output_dir / ("%s_frames" % scene_id)
    frames_dir.mkdir(parents=True, exist_ok=True)
    bake_simulation(scene)
    configure_render_output(scene, frames_dir)
    bpy.ops.render.render(animation=True, write_still=False)
    video_path = output_dir / ("%s.mp4" % scene_id)
    encode_video_from_frames(frames_dir, video_path)
    shutil.rmtree(frames_dir, ignore_errors=True)
    return video_path


def generate_batch(args):
    output_dir = ensure_output_dir(args.output_dir)
    base_seed = args.seed if args.seed is not None else random.randrange(0, 2**31 - 1)
    batch_rng = random.Random(base_seed)
    produced = []

    for scene_index in range(1, args.count + 1):
        scene_seed = batch_rng.randrange(0, 2**31 - 1)
        sample, scene_objects = generate_accepted_scene(scene_seed, args.attempts)
        scene_id = "scene_%03d" % scene_index
        metadata = build_scene_metadata(sample, scene_index)

        json_path = output_dir / ("%s.json" % scene_id)
        json_path.write_text(json.dumps(metadata, indent=2, default=str))

        video_path = output_dir / ("%s.mp4" % scene_id)
        if args.render:
            video_path = render_scene(scene_objects["scene"], scene_id, output_dir)

        blend_path = None
        if args.save_all_blends:
            blend_path = output_dir / ("%s.blend" % scene_id)
            save_blend(str(blend_path))

        produced.append(
            {
                "scene_id": scene_id,
                "json": str(json_path),
                "video": str(video_path) if args.render else None,
                "blend": str(blend_path) if blend_path else None,
                "seed": sample["attempt_seed"],
            }
        )
        print(
            "Finished %s: json=%s%s%s"
            % (
                scene_id,
                json_path,
                " video=%s" % video_path if args.render else "",
                " blend=%s" % blend_path if blend_path else "",
            )
        )

    batch_manifest = {
        "batch_seed": base_seed,
        "setup": SETUP_NAME,
        "scene_count": args.count,
        "output_dir": str(output_dir),
        "rendered_videos": args.render,
        "saved_blends": args.save_all_blends,
        "scenes": produced,
    }
    batch_manifest_path = output_dir / "batch_manifest.json"
    batch_manifest_path.write_text(json.dumps(batch_manifest, indent=2, default=str))
    return output_dir, batch_manifest_path, batch_manifest


def main():
    args = parse_args()
    apply_setup_profile(args.setup)
    if args.count > 1 or args.render or args.save_all_blends:
        output_dir, batch_manifest_path, batch_manifest = generate_batch(args)
        print("=" * 72)
        print("Batch generation complete")
        print("=" * 72)
        print("output dir          :", output_dir)
        print("scene count         :", batch_manifest["scene_count"])
        print("batch manifest      :", batch_manifest_path)
        return

    base_seed = args.seed if args.seed is not None else random.randrange(0, 2**31 - 1)
    sample, _scene_objects = generate_accepted_scene(base_seed, args.attempts)
    print_summary(sample)

    manifest_path = write_manifest(args.manifest, sample)
    print("manifest            :", manifest_path)

    if args.save_blend:
        saved_blend = save_blend(args.save_blend)
        print("saved blend         :", saved_blend)


if __name__ == "__main__":
    main()
