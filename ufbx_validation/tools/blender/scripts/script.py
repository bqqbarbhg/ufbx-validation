import bpy
import json
import numpy as np
import os
import sys
import time
import traceback
from mathutils import Vector

def step_import(step):
    path = step["input"]
    importer = step["importer"]

    start = time.perf_counter()

    if importer == "ufbx":
        status = bpy.ops.wm.fbx_import(filepath=path)
    elif importer == "python-fbx":
        status = bpy.ops.import_scene.fbx(filepath=path, use_image_search=False)
    else:
        raise ValueError(f"Unknown importer: {importer}")

    duration = time.perf_counter() - start

    if "FINISHED" not in status:
        raise RuntimeError(f"Import failed: {status}")

    return {
        "duration": duration,
        "objects": len(bpy.data.objects),
        "meshes": len(bpy.data.meshes),
        "materials": len(bpy.data.materials),
        "armatures": len(bpy.data.armatures),
        "actions": len(bpy.data.actions),
    }

def snapshot_bounds(scene, rotation):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    view_rotation = rotation.transposed().to_4x4()
    minimum = np.full(3, np.inf)
    maximum = np.full(3, -np.inf)

    for obj in scene.objects:
        if obj.type != "MESH":
            continue
        evaluated_obj = obj.evaluated_get(depsgraph)
        vertices = evaluated_obj.data.vertices
        if not vertices:
            continue

        coordinates = np.empty((len(vertices), 3), dtype=np.float32)
        vertices.foreach_get("co", coordinates.ravel())
        transform = view_rotation @ evaluated_obj.matrix_world
        projected = coordinates @ np.asarray(transform.to_3x3(), dtype=np.float32).T
        offset = np.asarray(transform.translation)
        minimum = np.minimum(minimum, projected.min(axis=0) + offset)
        maximum = np.maximum(maximum, projected.max(axis=0) + offset)

    if not np.isfinite(minimum).all():
        raise RuntimeError("Cannot snapshot a scene with no mesh vertices")

    return Vector((minimum + maximum) * 0.5), Vector(maximum - minimum)

def step_snapshot(step):
    scene = bpy.context.scene
    direction = Vector((-1.5, 2.0, -1.5))
    rotation = direction.to_track_quat("-Z", "Y").to_matrix()
    center, size = snapshot_bounds(scene, rotation)
    extent = max(size) or 1.0

    camera_data = bpy.data.cameras.new("SnapshotCamera")
    camera = bpy.data.objects.new("SnapshotCamera", camera_data)
    scene.collection.objects.link(camera)
    center.z += extent * 1.5
    camera.location = rotation @ center
    camera.rotation_euler = rotation.to_euler()
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = (max(size.x, size.y) or extent) * 1.1
    camera_data.clip_start = extent * 0.5
    camera_data.clip_end = extent * 2.5
    scene.camera = camera

    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "RANDOM"
    scene.display.shading.show_shadows = True
    scene.display.shading.show_cavity = True
    scene.render.resolution_x = 1024
    scene.render.resolution_y = 1024
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = os.path.abspath(step["output"])
    bpy.ops.render.render(write_still=True)

    bpy.data.objects.remove(camera, do_unlink=True)
    bpy.data.cameras.remove(camera_data)
    return {"output": step["output"]}

def run_step(step):
    match step["type"]:
        case "import":
            return step_import(step)
        case "snapshot":
            return step_snapshot(step)
        case _:
            raise ValueError(f"Unknown step: {step['type']}")

def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    config = json.loads(args[0])

    result = {
        "steps": [],
    }

    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)

        for step in config["steps"]:
            result["steps"].append(run_step(step))

        result["success"] = True

    except Exception:
        result["success"] = False
        result["error"] = traceback.format_exc()
        raise

    finally:
        with open(config["result"], "w", encoding="utf-8") as f:
            json.dump(result, f)

if __name__ == "__main__":
    main()
