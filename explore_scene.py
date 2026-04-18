"""
Scene inspection helper for the Blender files in this repo.

Use this first to understand object names, transforms, rigid-body settings,
materials, cameras, lights, and animation hooks before adding randomization.

Examples
--------
    blender --background ghalab.blend --python explore_scene.py
    blender --background pendulum.blend --python explore_scene.py
    blender --background ghalab.blend --python explore_scene.py -- --object Ball
    blender --background pendulum.blend --python explore_scene.py -- --type MESH

On macOS, Blender is often available here if `blender` is not on PATH:
    /Applications/Blender.app/Contents/MacOS/Blender

Outputs
-------
    - Prints a concise summary to stdout.
    - Writes JSON to `<blend_name>.scene_report.json` next to the `.blend`.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import bpy


ROUND_DIGITS = 6
LIKELY_RANDOMIZATION_TOKENS = (
    "ball",
    "sphere",
    "pendulum",
    "bob",
    "ramp",
    "ground",
    "floor",
    "camera",
    "light",
    "wall",
    "domino",
)


def round_float(value, digits=ROUND_DIGITS):
    return round(float(value), digits)


def to_list(values, digits=ROUND_DIGITS):
    return [round_float(v, digits) for v in values]


def euler_to_degrees(euler):
    return [round_float(math.degrees(angle), 4) for angle in euler]


def safe_get(obj, attr, default=None):
    try:
        return getattr(obj, attr)
    except Exception:
        return default


def parse_args():
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    else:
        argv = []

    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument(
        "--object",
        dest="objects",
        action="append",
        default=[],
        help="Restrict the report to this object name. Repeatable.",
    )
    parser.add_argument(
        "--type",
        dest="types",
        action="append",
        default=[],
        help="Restrict the report to this Blender object type (MESH, CAMERA, LIGHT...). Repeatable.",
    )
    parser.add_argument(
        "--include-hidden",
        action="store_true",
        help="Include objects hidden in both viewport and render.",
    )
    parser.add_argument(
        "--output",
        help="Explicit JSON output path. Default: next to the opened .blend file.",
    )
    return parser.parse_args(argv)


def describe_rigidbody(rb):
    if rb is None:
        return None

    data = {
        "type": rb.type,
        "enabled": rb.enabled,
        "kinematic": rb.kinematic,
        "mass": round_float(rb.mass),
        "friction": round_float(rb.friction),
        "restitution": round_float(rb.restitution),
        "linear_damping": round_float(rb.linear_damping),
        "angular_damping": round_float(rb.angular_damping),
        "collision_shape": rb.collision_shape,
        "use_margin": rb.use_margin,
        "collision_margin": round_float(rb.collision_margin),
    }

    for field in (
        "use_deactivation",
        "use_start_deactivated",
        "deactivate_linear_velocity",
        "deactivate_angular_velocity",
        "use_ccd",
        "ccd_radius",
    ):
        value = safe_get(rb, field)
        if value is not None and not callable(value):
            data[field] = value if isinstance(value, bool) else round_float(value)

    return data


def describe_rigidbody_constraint(rbc):
    if rbc is None:
        return None

    data = {
        "type": rbc.type,
        "enabled": rbc.enabled,
        "disable_collisions": rbc.disable_collisions,
        "object1": rbc.object1.name if rbc.object1 else None,
        "object2": rbc.object2.name if rbc.object2 else None,
        "use_breaking": rbc.use_breaking,
        "breaking_threshold": round_float(rbc.breaking_threshold),
    }

    for field in (
        "use_limit_lin_x",
        "use_limit_lin_y",
        "use_limit_lin_z",
        "use_limit_ang_x",
        "use_limit_ang_y",
        "use_limit_ang_z",
        "limit_lin_x_lower",
        "limit_lin_x_upper",
        "limit_lin_y_lower",
        "limit_lin_y_upper",
        "limit_lin_z_lower",
        "limit_lin_z_upper",
        "limit_ang_x_lower",
        "limit_ang_x_upper",
        "limit_ang_y_lower",
        "limit_ang_y_upper",
        "limit_ang_z_lower",
        "limit_ang_z_upper",
    ):
        value = safe_get(rbc, field)
        if value is not None and not callable(value):
            data[field] = value if isinstance(value, bool) else round_float(value)

    return data


def describe_constraint(constraint):
    info = {
        "name": constraint.name,
        "type": constraint.type,
    }

    for field in ("mute", "influence"):
        value = safe_get(constraint, field)
        if value is not None:
            info[field] = value if isinstance(value, bool) else round_float(value)

    target = safe_get(constraint, "target")
    if target is not None:
        info["target"] = target.name

    subtarget = safe_get(constraint, "subtarget")
    if subtarget:
        info["subtarget"] = subtarget

    return info


def describe_modifier(modifier):
    info = {
        "name": modifier.name,
        "type": modifier.type,
        "show_viewport": modifier.show_viewport,
        "show_render": modifier.show_render,
    }

    for field in ("width", "segments", "levels", "render_levels", "thickness"):
        value = safe_get(modifier, field)
        if value is not None:
            info[field] = value if isinstance(value, int) else round_float(value)

    return info


def describe_material(material):
    info = {
        "name": material.name,
        "use_nodes": material.use_nodes,
        "diffuse_color": to_list(material.diffuse_color)
        if hasattr(material, "diffuse_color")
        else None,
        "metallic": round_float(safe_get(material, "metallic", 0.0)),
        "roughness": round_float(safe_get(material, "roughness", 0.0)),
    }

    if material.use_nodes and material.node_tree:
        bsdf = material.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            bsdf_inputs = {}
            for socket in bsdf.inputs:
                try:
                    value = socket.default_value
                except Exception:
                    continue

                if isinstance(value, str):
                    bsdf_inputs[socket.name] = value
                elif hasattr(value, "__iter__"):
                    bsdf_inputs[socket.name] = to_list(value)
                else:
                    bsdf_inputs[socket.name] = round_float(value)

            info["principled_bsdf"] = bsdf_inputs

    return info


def describe_light(light_data):
    info = {
        "type": light_data.type,
        "color": to_list(light_data.color),
        "energy": round_float(light_data.energy),
    }

    for field in ("angle", "size", "size_y", "shape", "spot_size", "spot_blend"):
        value = safe_get(light_data, field)
        if value is not None and not callable(value):
            info[field] = value if isinstance(value, str) else round_float(value)

    return info


def describe_camera(camera_data):
    return {
        "type": camera_data.type,
        "lens": round_float(camera_data.lens),
        "angle_deg": round_float(math.degrees(camera_data.angle), 4),
        "clip_start": round_float(camera_data.clip_start),
        "clip_end": round_float(camera_data.clip_end),
        "sensor_width": round_float(camera_data.sensor_width),
        "sensor_height": round_float(camera_data.sensor_height),
        "shift_x": round_float(camera_data.shift_x),
        "shift_y": round_float(camera_data.shift_y),
    }


def describe_animation(id_data):
    animation = safe_get(id_data, "animation_data")
    if animation is None:
        return None

    action = safe_get(animation, "action")
    nla_tracks = safe_get(animation, "nla_tracks")
    info = {
        "action": action.name if action else None,
        "nla_tracks": [],
        "fcurves": [],
    }

    if action:
        for fcurve in action.fcurves:
            keyframes = []
            for point in fcurve.keyframe_points:
                keyframes.append(
                    {
                        "frame": round_float(point.co[0]),
                        "value": round_float(point.co[1]),
                    }
                )
            info["fcurves"].append(
                {
                    "data_path": fcurve.data_path,
                    "array_index": fcurve.array_index,
                    "keyframes": keyframes,
                }
            )

    if nla_tracks:
        for track in nla_tracks:
            info["nla_tracks"].append(
                {
                    "name": track.name,
                    "mute": track.mute,
                    "strips": [
                        {
                            "name": strip.name,
                            "action": strip.action.name if strip.action else None,
                            "frame_start": round_float(strip.frame_start),
                            "frame_end": round_float(strip.frame_end),
                        }
                        for strip in track.strips
                    ],
                }
            )

    return info


def get_world_rotation_euler(obj):
    location, rotation, scale = obj.matrix_world.decompose()
    return {
        "location": to_list(location),
        "rotation_euler_deg": euler_to_degrees(rotation.to_euler()),
        "scale": to_list(scale),
    }


def get_custom_properties(obj):
    keys = [key for key in obj.keys() if key != "_RNA_UI"]
    return {key: obj[key] for key in keys}


def describe_mesh(obj):
    if obj.type != "MESH" or obj.data is None:
        return None

    bbox_world = [to_list(obj.matrix_world @ corner) for corner in obj.bound_box]
    return {
        "vertex_count": len(obj.data.vertices),
        "polygon_count": len(obj.data.polygons),
        "bounding_box_local": [to_list(corner) for corner in obj.bound_box],
        "bounding_box_world": bbox_world,
    }


def describe_object(obj):
    world_xform = get_world_rotation_euler(obj)
    materials = [material.name for material in getattr(obj.data, "materials", [])]

    info = {
        "name": obj.name,
        "type": obj.type,
        "location_local": to_list(obj.location),
        "rotation_euler_local_deg": euler_to_degrees(obj.rotation_euler),
        "scale_local": to_list(obj.scale),
        "location_world": world_xform["location"],
        "rotation_euler_world_deg": world_xform["rotation_euler_deg"],
        "scale_world": world_xform["scale"],
        "dimensions_world": to_list(obj.dimensions),
        "origin_world": to_list(obj.matrix_world.translation),
        "rotation_mode": obj.rotation_mode,
        "visible_render": not obj.hide_render,
        "visible_viewport": not obj.hide_viewport,
        "parent": obj.parent.name if obj.parent else None,
        "children": [child.name for child in obj.children],
        "collection_names": [collection.name for collection in obj.users_collection],
        "materials": materials,
        "custom_properties": get_custom_properties(obj),
        "constraints": [describe_constraint(c) for c in obj.constraints],
        "modifiers": [describe_modifier(m) for m in obj.modifiers],
        "rigid_body": describe_rigidbody(obj.rigid_body),
        "rigid_body_constraint": describe_rigidbody_constraint(obj.rigid_body_constraint),
        "mesh": describe_mesh(obj),
        "animation": describe_animation(obj),
    }

    if obj.type == "LIGHT":
        info["light"] = describe_light(obj.data)

    if obj.type == "CAMERA":
        info["camera"] = describe_camera(obj.data)

    return info


def describe_world(world):
    if world is None:
        return None

    info = {
        "name": world.name,
        "use_nodes": world.use_nodes,
    }

    if world.use_nodes and world.node_tree:
        background = world.node_tree.nodes.get("Background")
        if background is not None:
            info["background_color"] = to_list(background.inputs["Color"].default_value)
            info["background_strength"] = round_float(
                background.inputs["Strength"].default_value
            )

    return info


def describe_scene(scene):
    rigid_body_world = scene.rigidbody_world
    rigid_body_info = None
    if rigid_body_world is not None:
        rigid_body_info = {
            "enabled": rigid_body_world.enabled,
            "time_scale": round_float(rigid_body_world.time_scale),
            "substeps_per_frame": safe_get(rigid_body_world, "substeps_per_frame"),
            "solver_iterations": safe_get(rigid_body_world, "solver_iterations"),
            "collection": rigid_body_world.collection.name
            if safe_get(rigid_body_world, "collection")
            else None,
            "constraints": rigid_body_world.constraints.name
            if safe_get(rigid_body_world, "constraints")
            else None,
            "cache_frame_start": rigid_body_world.point_cache.frame_start,
            "cache_frame_end": rigid_body_world.point_cache.frame_end,
        }

    render = scene.render
    return {
        "name": scene.name,
        "frame_start": scene.frame_start,
        "frame_end": scene.frame_end,
        "frame_current": scene.frame_current,
        "fps": round_float(render.fps / max(render.fps_base, 1e-6), 3),
        "use_gravity": scene.use_gravity,
        "gravity": to_list(scene.gravity),
        "resolution_x": render.resolution_x,
        "resolution_y": render.resolution_y,
        "resolution_percentage": render.resolution_percentage,
        "render_engine": render.engine,
        "active_camera": scene.camera.name if scene.camera else None,
        "animation": describe_animation(scene),
        "rigid_body_world": rigid_body_info,
    }


def match_filters(obj, args):
    if args.objects and obj.name not in args.objects:
        return False
    if args.types and obj.type not in args.types:
        return False
    if not args.include_hidden and obj.hide_render and obj.hide_viewport:
        return False
    return True


def summarize_objects(objects):
    counts_by_type = {}
    rigid_body_objects = []
    likely_candidates = []

    for obj in objects:
        counts_by_type[obj["type"]] = counts_by_type.get(obj["type"], 0) + 1
        if obj["rigid_body"] is not None:
            rigid_body_objects.append(
                {
                    "name": obj["name"],
                    "type": obj["type"],
                    "rigid_body_type": obj["rigid_body"]["type"],
                }
            )

        lowered = obj["name"].lower()
        if any(token in lowered for token in LIKELY_RANDOMIZATION_TOKENS):
            likely_candidates.append(
                {
                    "name": obj["name"],
                    "type": obj["type"],
                    "location_world": obj["location_world"],
                    "dimensions_world": obj["dimensions_world"],
                }
            )

    return {
        "object_count": len(objects),
        "counts_by_type": counts_by_type,
        "rigid_body_objects": rigid_body_objects,
        "likely_randomization_candidates": likely_candidates,
    }


def default_output_path():
    if bpy.data.filepath:
        blend_path = Path(bpy.data.filepath)
        return blend_path.parent / f"{blend_path.stem}.scene_report.json"

    base_dir = Path(bpy.path.abspath("//")) if bpy.path.abspath("//") else Path.cwd()
    return base_dir / "unsaved.scene_report.json"


def collect_report(args):
    scene = bpy.context.scene
    objects = [describe_object(obj) for obj in scene.objects if match_filters(obj, args)]

    report = {
        "blend_filepath": bpy.data.filepath,
        "blender_version": bpy.app.version_string,
        "filters": {
            "objects": args.objects,
            "types": args.types,
            "include_hidden": args.include_hidden,
        },
        "scene": describe_scene(scene),
        "world": describe_world(scene.world),
        "summary": summarize_objects(objects),
        "objects": objects,
        "materials": [describe_material(material) for material in bpy.data.materials],
        "text_blocks": [text_block.name for text_block in bpy.data.texts],
    }
    return report


def print_summary(report):
    print("=" * 78)
    print(f"Blender   : {report['blender_version']}")
    print(f"Blend file: {report['blend_filepath'] or '(unsaved)'}")
    print("=" * 78)

    scene = report["scene"]
    summary = report["summary"]

    print("\n[Scene]")
    print(
        f"  frames {scene['frame_start']}..{scene['frame_end']} @ {scene['fps']:.3f} fps"
        f"  engine={scene['render_engine']}  camera={scene['active_camera']}"
    )
    print(f"  gravity={scene['gravity']}  use_gravity={scene['use_gravity']}")
    print(
        f"  resolution={scene['resolution_x']}x{scene['resolution_y']}"
        f" @ {scene['resolution_percentage']}%"
    )

    if scene["rigid_body_world"]:
        rb = scene["rigid_body_world"]
        print(
            "  rigidbody_world:"
            f" substeps={rb['substeps_per_frame']}"
            f" solver_iterations={rb['solver_iterations']}"
            f" time_scale={rb['time_scale']}"
        )

    print("\n[Object Counts]")
    for obj_type, count in sorted(summary["counts_by_type"].items()):
        print(f"  {obj_type:<10} {count}")

    print("\n[Likely Randomization Candidates]")
    if summary["likely_randomization_candidates"]:
        for obj in summary["likely_randomization_candidates"]:
            print(
                f"  {obj['name']:<22} {obj['type']:<8}"
                f" loc={obj['location_world']} dim={obj['dimensions_world']}"
            )
    else:
        print("  none matched the heuristic name filter")

    print("\n[Objects]")
    for obj in report["objects"]:
        rb = obj["rigid_body"]
        rb_desc = f"{rb['type']} m={rb['mass']}" if rb else "-"
        print(
            f"  {obj['name']:<22} {obj['type']:<8}"
            f" loc={obj['location_world']}"
            f" dim={obj['dimensions_world']}"
            f" rb={rb_desc}"
        )

    print("\n[Materials]")
    for material in report["materials"]:
        print(f"  {material['name']}  nodes={material['use_nodes']}")

    print("\n[Embedded Text Blocks]")
    if report["text_blocks"]:
        for name in report["text_blocks"]:
            print(f"  {name}")
    else:
        print("  none")


def write_report(report, args):
    out_path = Path(args.output) if args.output else default_output_path()
    out_path.write_text(json.dumps(report, indent=2, default=str))
    return out_path


def main():
    args = parse_args()
    report = collect_report(args)
    print_summary(report)
    out_path = write_report(report, args)
    print(f"\nWrote JSON report to {out_path}")


if __name__ == "__main__":
    main()
