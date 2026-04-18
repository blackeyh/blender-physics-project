"""
randomize_ghalab.py
===================

Opens ghalab.blend (already passed on the Blender command line), applies a
deterministic random perturbation to a chosen set of scene parameters,
validates the physical / visibility constraints, and saves the result as a
new `.blend` file.

Randomization spec (one draw per scene, not per-object)
-------------------------------------------------------
  * ball start x        : uniform in [RAMP_START_X, RAMP_START_X + 0.5*RAMP_LENGTH_X]
                          (over the ramp, first 50% of its length)
                          hard-clipped to the user's ±1.5 m window
                          around the current value (-8.0).
  * domino spacing      : original * U(0.85, 1.15)           # ±15 %
  * number of dominos   : uniform integer in [8, 14]
  * domino mass         : uniform in [1.0, 2.5]
  * ramp tilt (pitch)   : uniform in [-5°, +5°] about Y at the ramp's start
  * camera orbit radius : original * U(0.75, 1.25)           # ±25 %
  * ramp surface        : drawn from a surface palette; material colour,
                          roughness, metallic and Blender rigid-body
                          friction are all set from the same entry.
  * floor surface       : drawn independently from the same palette.

Constraints
-----------
  * Ball fully visible in frame_start AND frame_end.
    After physics bake, the ball's world position is projected into
    camera NDC and tested against the frustum with a `BALL_VISIBILITY_MARGIN`.
  * Ball starts over the ramp, in its first 50 % (already enforced
    by the sampling window).
  * Ramp and floor friction come from the same palette used to pick
    the texture — no mismatch possible.

Usage
-----
  blender --background ghalab.blend --python randomize_ghalab.py -- \
          --seed 42 --output-dir ./variants

If --output-dir is not provided, variants land next to ghalab.blend.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
from pathlib import Path

import bpy
import mathutils
from bpy_extras.object_utils import world_to_camera_view


# ---------------------------------------------------------------------------
# Surface palette
#
# Each entry holds a kinetic friction coefficient in the typical textbook
# range for the named material (dry), plus PBR surface attributes used to
# dress the Principled BSDF. Sources (kinetic friction, dry contact):
#
#   wood/wood         : 0.2 - 0.5     (engineering toolbox)
#   concrete          : 0.6 - 1.0     (depending on finish)
#   steel polished    : 0.35 - 0.5
#   rubber on hard    : 0.7 - 1.0
#   marble            : 0.45 - 0.6
#   asphalt           : 0.5 - 0.8
#   ice               : 0.02 - 0.09
#   ceramic tile      : 0.3 - 0.5
# ---------------------------------------------------------------------------
SURFACES = [
    # (name, friction, base_color_rgba, roughness, metallic)
    ("polished_wood",   0.28, (0.55, 0.38, 0.22, 1.0), 0.35, 0.0),
    ("rough_wood",      0.45, (0.35, 0.22, 0.12, 1.0), 0.75, 0.0),
    ("smooth_concrete", 0.65, (0.75, 0.75, 0.72, 1.0), 0.70, 0.0),
    ("rough_concrete",  0.85, (0.55, 0.55, 0.52, 1.0), 0.92, 0.0),
    ("polished_metal",  0.40, (0.72, 0.72, 0.75, 1.0), 0.18, 1.0),
    ("brushed_metal",   0.50, (0.62, 0.62, 0.66, 1.0), 0.42, 0.9),
    ("rubber",          0.90, (0.08, 0.08, 0.08, 1.0), 0.85, 0.0),
    ("marble",          0.50, (0.88, 0.86, 0.80, 1.0), 0.20, 0.0),
    ("asphalt",         0.70, (0.12, 0.12, 0.12, 1.0), 0.95, 0.0),
    ("ice",             0.05, (0.80, 0.90, 0.95, 1.0), 0.05, 0.0),
    ("ceramic_tile",    0.40, (0.90, 0.88, 0.82, 1.0), 0.18, 0.0),
]


# ---------------------------------------------------------------------------
# Constants copied from the scene so we don't have to parse the text block.
# These match the baked authoring script in ghalab.blend.
# ---------------------------------------------------------------------------
RAMP_START_X_DEFAULT = -8.0
RAMP_LENGTH_X_DEFAULT = 10.0
BALL_START_X_DEFAULT = -8.0
BALL_START_X_JITTER = 1.5     # user-specified ±1.5 m
DOMINO_SPACING_DEFAULT = 1.3
NUM_DOMINOS_RANGE = (8, 14)
DOMINO_MASS_RANGE = (1.0, 2.5)
RAMP_TILT_DEG_RANGE = (-5.0, 5.0)
CAM_RADIUS_FACTOR_RANGE = (0.75, 1.25)
DOMINO_THICK_DEFAULT = 0.4
DOMINO_DEPTH_DEFAULT = 2.5
DOMINO_HEIGHT_DEFAULT = 3.0
DOMINO_TILT_DEG_DEFAULT = 1.5

# How much slack (in normalized screen coords) the ball must have from the
# image edges and near/far clip planes to count as "fully visible".
BALL_VISIBILITY_MARGIN = 0.03

MAX_ATTEMPTS = 12


# ---------------------------------------------------------------------------
# Parameter sampling
# ---------------------------------------------------------------------------

def sample_params(rng):
    """Draw one set of scene parameters from the randomization distribution."""
    # Ball start x: uniform inside the first half of the ramp, clipped to ±jitter.
    first_half_hi = RAMP_START_X_DEFAULT + 0.5 * RAMP_LENGTH_X_DEFAULT
    lo = max(RAMP_START_X_DEFAULT, BALL_START_X_DEFAULT - BALL_START_X_JITTER)
    hi = min(first_half_hi,       BALL_START_X_DEFAULT + BALL_START_X_JITTER)
    ball_x = rng.uniform(lo, hi)

    spacing = DOMINO_SPACING_DEFAULT * rng.uniform(0.85, 1.15)
    n_dominos = rng.randint(*NUM_DOMINOS_RANGE)
    domino_mass = rng.uniform(*DOMINO_MASS_RANGE)
    ramp_tilt_deg = rng.uniform(*RAMP_TILT_DEG_RANGE)
    cam_radius_factor = rng.uniform(*CAM_RADIUS_FACTOR_RANGE)
    ramp_surface = rng.choice(SURFACES)
    floor_surface = rng.choice(SURFACES)

    return {
        "ball_x": ball_x,
        "domino_spacing": spacing,
        "num_dominos": n_dominos,
        "domino_mass": domino_mass,
        "ramp_tilt_deg": ramp_tilt_deg,
        "cam_radius_factor": cam_radius_factor,
        "ramp_surface": ramp_surface[0],
        "floor_surface": floor_surface[0],
        "_ramp_surface_entry": ramp_surface,
        "_floor_surface_entry": floor_surface,
    }


# ---------------------------------------------------------------------------
# Mutations
# ---------------------------------------------------------------------------

def ensure_object(name):
    obj = bpy.data.objects.get(name)
    if obj is None:
        raise RuntimeError(f"expected '{name}' in scene; not found")
    return obj


def move_ball(ball_x):
    """Move the Ball in X; keep Y=0 and original Z (above the ramp)."""
    ball = ensure_object("Ball")
    ball.location = (ball_x, 0.0, ball.location.z)
    # Zero out any animation data / initial velocity fields
    if ball.rigid_body is not None:
        ball.rigid_body.kinematic = False


def _rotate_object_about_pivot(obj, pivot, axis_euler):
    """Rotate `obj` around `pivot` by `axis_euler` (Euler XYZ rad)."""
    rot = mathutils.Euler(axis_euler, "XYZ").to_matrix().to_4x4()
    t_to = mathutils.Matrix.Translation(pivot)
    t_back = mathutils.Matrix.Translation(-mathutils.Vector(pivot))
    obj.matrix_world = t_to @ rot @ t_back @ obj.matrix_world


def tilt_ramp(tilt_deg):
    """Tilt the ramp + its two side walls about their shared start point."""
    if abs(tilt_deg) < 1e-6:
        return
    pivot = mathutils.Vector((RAMP_START_X_DEFAULT, 0.0, 0.0))
    tilt_rad = math.radians(tilt_deg)
    for name in ("Ramp", "RampWall_L", "RampWall_R"):
        obj = bpy.data.objects.get(name)
        if obj is None:
            continue
        _rotate_object_about_pivot(obj, pivot, (0.0, tilt_rad, 0.0))


def rebuild_dominos(params):
    """Delete all existing Domino_* and Backstop, create new ones."""
    to_delete = [o for o in bpy.data.objects if o.name.startswith("Domino_") or o.name == "Backstop"]
    for obj in to_delete:
        bpy.data.objects.remove(obj, do_unlink=True)

    mat_domino = bpy.data.materials.get("Domino_Mat")
    mat_walls = bpy.data.materials.get("Walls_Mat")

    n = params["num_dominos"]
    spacing = params["domino_spacing"]
    mass = params["domino_mass"]
    ramp_end_x = RAMP_START_X_DEFAULT + RAMP_LENGTH_X_DEFAULT
    first_x = ramp_end_x + 1.8
    last_x = first_x + (n - 1) * spacing
    tilt_rad = math.radians(DOMINO_TILT_DEG_DEFAULT)

    for i in range(n):
        dx = first_x + i * spacing
        dz = DOMINO_HEIGHT_DEFAULT / 2.0
        bpy.ops.mesh.primitive_cube_add(size=1, location=(dx, 0.0, dz))
        d = bpy.context.active_object
        d.name = f"Domino_{i + 1}"
        d.scale = (DOMINO_THICK_DEFAULT / 2.0,
                   DOMINO_DEPTH_DEFAULT / 2.0,
                   DOMINO_HEIGHT_DEFAULT / 2.0)
        if mat_domino is not None:
            d.data.materials.append(mat_domino)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        d.rotation_euler = (0.0, -tilt_rad, 0.0)
        bpy.ops.rigidbody.object_add(type='ACTIVE')
        rb = d.rigid_body
        rb.mass = mass
        rb.collision_shape = 'BOX'
        rb.friction = 0.8
        rb.restitution = 0.02
        rb.linear_damping = 0.04
        rb.angular_damping = 0.05
        rb.collision_margin = 0.001

    # Backstop in front of the first domino
    bs_x = first_x - DOMINO_THICK_DEFAULT / 2.0 - 0.12
    bpy.ops.mesh.primitive_cube_add(size=1, location=(bs_x, 0.0, 0.2))
    bs = bpy.context.active_object
    bs.name = "Backstop"
    bs.scale = (0.08, DOMINO_DEPTH_DEFAULT / 2.0, 0.2)
    if mat_walls is not None:
        bs.data.materials.append(mat_walls)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    bpy.ops.rigidbody.object_add(type='PASSIVE')
    bs.rigid_body.collision_shape = 'BOX'
    bs.rigid_body.friction = 0.9

    return {"first_x": first_x, "last_x": last_x}


def retune_camera(cam_radius_factor, domino_span):
    """Scale camera orbit radius in-place by editing its animated location.

    The camera orbits around CameraTarget. We keep the target where it is
    and scale the (cam_x - center_x, cam_y) horizontal offset by the factor.
    We also shift CameraTarget's X to the midpoint between the ramp start
    and the last domino, so the new orbit stays centered on the action.
    """
    cam = ensure_object("Camera")
    target = ensure_object("CameraTarget")

    scene_center_x = (RAMP_START_X_DEFAULT + domino_span["last_x"]) / 2.0
    target.location.x = scene_center_x
    target.location.y = 0.0

    if cam.animation_data is None or cam.animation_data.action is None:
        # Static camera: scale horizontal offset and return.
        cam.location.x = scene_center_x + (cam.location.x - scene_center_x) * cam_radius_factor
        cam.location.y = cam.location.y * cam_radius_factor
        return

    action = cam.animation_data.action
    fcurves = list(getattr(action, "fcurves", []))
    if not fcurves:
        # Blender 5.x layered action API
        for slot in getattr(action, "slots", []):
            for cb in getattr(slot, "channelbags", []):
                fcurves.extend(cb.fcurves)

    for fc in fcurves:
        if fc.data_path != "location":
            continue
        if fc.array_index == 0:
            for kp in fc.keyframe_points:
                kp.co[1] = scene_center_x + (kp.co[1] - scene_center_x) * cam_radius_factor
                kp.handle_left[1] = scene_center_x + (kp.handle_left[1] - scene_center_x) * cam_radius_factor
                kp.handle_right[1] = scene_center_x + (kp.handle_right[1] - scene_center_x) * cam_radius_factor
            fc.update()
        elif fc.array_index == 1:
            for kp in fc.keyframe_points:
                kp.co[1] *= cam_radius_factor
                kp.handle_left[1] *= cam_radius_factor
                kp.handle_right[1] *= cam_radius_factor
            fc.update()


def dress_surface(obj_name, surface_entry):
    """Retint the object's material and set its rigid-body friction.

    surface_entry = (name, friction, base_color, roughness, metallic)
    """
    obj = bpy.data.objects.get(obj_name)
    if obj is None:
        return
    _name, friction, color, roughness, metallic = surface_entry

    # Update rigid-body friction to match the physical material.
    if obj.rigid_body is not None:
        obj.rigid_body.friction = friction

    if not obj.data or not obj.data.materials:
        return
    mat = obj.data.materials[0]
    if not mat or not mat.use_nodes or not mat.node_tree:
        return
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is None:
        return

    # Override the final BSDF inputs (works even if the upstream procedural
    # graph drives Base Color — we simply overwrite the default_value of
    # the socket, which Blender falls back to when nothing is linked. We
    # therefore also disconnect the input so our colour wins visually.)
    def _set(socket_name, value):
        sock = bsdf.inputs.get(socket_name)
        if sock is None:
            return
        # Disconnect incoming links so our default value is what renders.
        for link in list(sock.links):
            mat.node_tree.links.remove(link)
        try:
            sock.default_value = value
        except Exception:
            pass

    _set("Base Color", color)
    _set("Roughness", roughness)
    _set("Metallic", metallic)


# ---------------------------------------------------------------------------
# Visibility check
# ---------------------------------------------------------------------------

def bake_physics(scene):
    """Bake the rigid-body world so frame_set(k) returns real positions."""
    # Free any prior bake, then bake fresh.
    try:
        bpy.ops.ptcache.free_bake_all()
    except Exception:
        pass
    override = bpy.context.copy()
    override["scene"] = scene
    override["point_cache"] = scene.rigidbody_world.point_cache
    try:
        with bpy.context.temp_override(**override):
            bpy.ops.ptcache.bake_all(bake=True)
    except Exception:
        bpy.ops.ptcache.bake_all(bake=True)


def ball_fully_visible_at_frame(scene, frame):
    """Project the ball center at `frame` and test against the camera frustum."""
    scene.frame_set(frame)
    ball = ensure_object("Ball")
    cam = scene.camera
    if cam is None:
        return False, "no active camera"

    world_pos = ball.matrix_world.translation
    radius = max(ball.dimensions) * 0.5

    # Sample several points on the ball's bounding sphere for robustness.
    samples = [world_pos]
    for dx in (-radius, radius):
        samples.append(world_pos + mathutils.Vector((dx, 0, 0)))
    for dy in (-radius, radius):
        samples.append(world_pos + mathutils.Vector((0, dy, 0)))
    for dz in (-radius, radius):
        samples.append(world_pos + mathutils.Vector((0, 0, dz)))

    margin = BALL_VISIBILITY_MARGIN
    for p in samples:
        ndc = world_to_camera_view(scene, cam, p)
        # ndc.x, ndc.y in [0, 1] means inside the image, ndc.z > 0 means
        # in front of the camera (positive along camera's -Z).
        if ndc.z <= 0:
            return False, f"frame {frame}: ball sample behind camera"
        if not (margin <= ndc.x <= 1.0 - margin and margin <= ndc.y <= 1.0 - margin):
            return False, f"frame {frame}: ball sample outside frame at {tuple(round(v,3) for v in ndc)}"
    return True, None


def validate_visibility(scene):
    bake_physics(scene)
    for frame in (scene.frame_start, scene.frame_end):
        ok, msg = ball_fully_visible_at_frame(scene, frame)
        if not ok:
            return False, msg
    return True, None


# ---------------------------------------------------------------------------
# Snapshot / reset so retries start from a clean scene each attempt
# ---------------------------------------------------------------------------

class SceneSnapshot:
    """Save a copy of the opened .blend file to a temp path, reload on reset."""

    def __init__(self):
        self.tmp_path = bpy.path.abspath("//") + "_snapshot_source.blend"
        bpy.ops.wm.save_as_mainfile(filepath=self.tmp_path, copy=True)

    def reset(self):
        bpy.ops.wm.open_mainfile(filepath=self.tmp_path)

    def cleanup(self):
        try:
            os.remove(self.tmp_path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Orchestration for one variant
# ---------------------------------------------------------------------------

def apply_params(params):
    move_ball(params["ball_x"])
    tilt_ramp(params["ramp_tilt_deg"])
    domino_span = rebuild_dominos(params)
    retune_camera(params["cam_radius_factor"], domino_span)
    dress_surface("Ramp", params["_ramp_surface_entry"])
    dress_surface("Ground", params["_floor_surface_entry"])
    return domino_span


def randomize_once(seed, output_dir, keep_cache=False):
    rng = random.Random(seed)
    snapshot = SceneSnapshot()

    attempt = 0
    params = None
    last_err = None
    while attempt < MAX_ATTEMPTS:
        attempt += 1
        snapshot.reset()
        params = sample_params(rng)
        apply_params(params)
        ok, msg = validate_visibility(bpy.context.scene)
        if ok:
            break
        last_err = msg
        print(f"[seed={seed} attempt={attempt}] reject: {msg}")
    else:
        snapshot.cleanup()
        raise RuntimeError(
            f"could not satisfy constraints after {MAX_ATTEMPTS} attempts; "
            f"last reason: {last_err}"
        )

    if not keep_cache:
        try:
            bpy.ops.ptcache.free_bake_all()
        except Exception:
            pass

    out_path = Path(output_dir) / f"ghalab_rand_{seed:04d}.blend"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_path), copy=False)

    # Drop a sidecar JSON recording the parameters used.
    sidecar = {k: v for k, v in params.items() if not k.startswith("_")}
    sidecar["seed"] = seed
    sidecar["attempts"] = attempt
    (out_path.with_suffix(".json")).write_text(json.dumps(sidecar, indent=2))

    snapshot.cleanup()
    print(f"[seed={seed}] saved {out_path} ({attempt} attempt(s))")
    return out_path, sidecar


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args():
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    else:
        argv = []
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--output-dir", default=None,
                   help="Where to write the variant. Defaults to the folder "
                        "containing the input .blend.")
    p.add_argument("--keep-cache", action="store_true",
                   help="Keep the point-cache bake in the saved file.")
    return p.parse_args(argv)


def main():
    args = parse_args()
    if not bpy.data.filepath:
        raise RuntimeError("Open ghalab.blend via `blender --background "
                           "ghalab.blend --python randomize_ghalab.py -- ...`")
    out_dir = args.output_dir or os.path.dirname(bpy.data.filepath)
    randomize_once(args.seed, out_dir, keep_cache=args.keep_cache)


if __name__ == "__main__":
    main()
