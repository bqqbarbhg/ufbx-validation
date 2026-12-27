import bpy
import json
import numpy as np
import os
import sys
import time
import traceback
from mathutils import Quaternion, Vector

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

def matrix_to_ir(matrix):
    return [
        matrix.col[0][:3],
        matrix.col[1][:3],
        matrix.col[2][:3],
        matrix.col[3][:3],
    ]

def rotation_to_ir(obj):
    if obj.rotation_mode == "QUATERNION":
        rotation = obj.rotation_quaternion
    elif obj.rotation_mode == "AXIS_ANGLE":
        angle, x, y, z = obj.rotation_axis_angle
        rotation = Quaternion((x, y, z), angle)
    else:
        rotation = obj.rotation_euler.to_quaternion()
    return (rotation.x, rotation.y, rotation.z, rotation.w)

def scene_to_ir(scene):
    ir_scene = dcc_utility.IrScene()
    ir_scene.set_coordinates(dcc_utility.IrAxes("+X", "+Z", "-Y"), scene.unit_settings.scale_length)
    ir_nodes = {obj: ir_scene.add_node(obj.name) for obj in scene.objects}
    ir_bone_nodes = {}
    ir_bones = {}
    ir_meshes = {}

    for obj in scene.objects:
        if obj.type != "ARMATURE":
            continue
        for pose in obj.pose.bones:
            key = (obj, pose.name)
            ir_bone_nodes[key] = ir_scene.add_node(pose.name)
            ir_bones[key] = ir_scene.add_bone(pose.name)
            ir_bone_nodes[key].set_bone(ir_bones[key])

        for pose in obj.pose.bones:
            ir_node = ir_bone_nodes[obj, pose.name]
            if pose.parent:
                ir_node.set_parent(ir_bone_nodes[obj, pose.parent.name])
            else:
                ir_node.set_parent(ir_nodes[obj])
            ir_node.set_local_transform(pose.location, rotation_to_ir(pose), pose.scale)
            ir_node.set_global_matrix(matrix_to_ir(obj.matrix_world @ pose.matrix))

    for obj, ir_node in ir_nodes.items():
        key = (obj.parent, obj.parent_bone)
        if obj.parent_type == "BONE" and key in ir_bone_nodes:
            ir_node.set_parent(ir_bone_nodes[key])
        elif obj.parent in ir_nodes:
            ir_node.set_parent(ir_nodes[obj.parent])
        ir_node.set_local_transform(obj.location, rotation_to_ir(obj), obj.scale)
        ir_node.set_global_matrix(matrix_to_ir(obj.matrix_world))

        if obj.type != "MESH":
            continue
        if obj.data not in ir_meshes:
            ir_mesh = ir_scene.add_mesh(obj.data.name)
            ir_meshes[obj.data] = ir_mesh
            vertices = obj.data.vertices
            if vertices:
                points = np.empty((len(vertices), 3), dtype=np.float32)
                vertices.foreach_get("co", points.ravel())
                ir_mesh.set_bounds(points.min(axis=0).tolist(), points.max(axis=0).tolist())
            else:
                ir_mesh.set_bounds((0, 0, 0), (0, 0, 0))
        ir_mesh = ir_meshes[obj.data]
        ir_node.set_mesh(ir_mesh)

        for modifier in obj.modifiers:
            if modifier.type != "ARMATURE" or not modifier.use_vertex_groups:
                continue
            armature = modifier.object
            if not armature:
                continue
            counts = [0] * len(obj.vertex_groups)
            for vertex in obj.data.vertices:
                for group in vertex.groups:
                    if group.weight != 0:
                        counts[group.group] += 1

            for group in obj.vertex_groups:
                ir_bone = ir_bones.get((armature, group.name))
                if not ir_bone:
                    continue
                rest = armature.data.bones[group.name]
                if not rest.use_deform:
                    continue
                # Blender does not store explicit bind pose data
                bind = armature.matrix_world @ rest.matrix_local
                geometry_to_bone = bind.inverted_safe() @ obj.matrix_world
                ir_bone.add_skin(ir_mesh, matrix_to_ir(geometry_to_bone), matrix_to_ir(bind), counts[group.index])

    seconds_per_frame = scene.render.fps_base / scene.render.fps
    for action in bpy.data.actions:
        ir_take = ir_scene.add_take(action.name)
        begin, end = action.frame_range
        ir_take.set_time_range(begin * seconds_per_frame, end * seconds_per_frame)

    return ir_scene

def step_dump(step):
    bpy.context.view_layer.update()
    ir_scene = scene_to_ir(bpy.context.scene)
    path = step["output"]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(ir_scene.json(), f, indent=2)
    return {"output": path}

def run_step(step):
    match step["type"]:
        case "dump":
            return step_dump(step)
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
