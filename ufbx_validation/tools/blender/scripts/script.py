import bpy
import json
import numpy as np
import os
import sys
import time
import traceback
from mathutils import Vector

script_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(script_dir, "..", "..", "..", "common")))
import dcc_utility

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

def step_export(step):
    exporter = step["exporter"]
    path = step["output"]

    start = time.perf_counter()

    if exporter == "ufbx":
        status = bpy.ops.wm.fbx_export(filepath=path)
    elif exporter == "python-fbx":
        status = bpy.ops.export_scene.fbx(filepath=path)
    else:
        raise ValueError(f"Unknown exporter: {exporter}")

    duration = time.perf_counter() - start

    if "FINISHED" not in status:
        raise RuntimeError(f"Export failed: {status}")

    return {"duration": duration, "output": path}

def snapshot_points(scene):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    points = []

    for obj in scene.objects:
        if obj.type != "MESH":
            continue
        evaluated_obj = obj.evaluated_get(depsgraph)
        vertices = evaluated_obj.data.vertices
        if not vertices:
            continue

        coordinates = np.empty((len(vertices), 3), dtype=np.float32)
        vertices.foreach_get("co", coordinates.ravel())
        transform = evaluated_obj.matrix_world
        world = coordinates @ np.asarray(transform.to_3x3()).T
        world += np.asarray(transform.translation)
        points.append(world)

    return np.concatenate(points) if points else np.empty((0, 3))

def step_snapshot(step):
    scene = bpy.context.scene
    fit = dcc_utility.fit_camera(snapshot_points(scene), dcc_utility.axes_z_up)

    camera_data = bpy.data.cameras.new("SnapshotCamera")
    camera = bpy.data.objects.new("SnapshotCamera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = Vector(fit.origin)
    camera.rotation_euler = Vector(fit.direction).to_track_quat("-Z", "Y").to_euler()
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = fit.extent
    camera_data.clip_start = fit.near
    camera_data.clip_end = fit.far
    scene.camera = camera

    for obj in scene.objects:
        if obj.type == "MESH":
            color = dcc_utility.object_color(obj.name)
            obj.color = (*color, 1.0)

    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "OBJECT"
    scene.view_settings.view_transform = "Standard"
    scene.display.shading.show_shadows = False
    scene.display.shading.show_cavity = False
    scene.display.shading.show_specular_highlight = False

    direction = Vector(dcc_utility.light_direction(dcc_utility.axes_z_up))
    studio = bpy.context.preferences.system
    studio.use_studio_light_edit = True
    for i, light in enumerate(studio.solid_lights):
        light.use = i == 0

    # Studio lights are in camera space
    light = studio.solid_lights[0]
    light.direction = camera.rotation_euler.to_matrix().transposed() @ -direction
    light.diffuse_color = (1, 1, 1)
    light.smooth = 0.0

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
        case "export":
            return step_export(step)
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
