import math
import json
import os
import shutil
import sys
import time
import traceback
import numpy as np

import maya.standalone
from maya import cmds
from maya.api import OpenMaya as om
from maya.api import OpenMayaAnim as oma

script_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(script_dir, "..", "..", "..", "common")))
import dcc_utility

def dag_leaf(dag):
    return dag.rsplit("|", 1)[-1]

def dag_parent(dag):
    return dag.rsplit("|", 1)[0]

def step_import(step):
    importer = step["importer"]
    if importer != "fbx":
        raise ValueError(f"Unknown importer: {importer}")

    cmds.loadPlugin("fbxmaya", quiet=True)
    start = time.perf_counter()
    nodes = cmds.file(step["input"], i=True, type="FBX", returnNewNodes=True)
    duration = time.perf_counter() - start

    return {
        "duration": duration,
        "objects": len(cmds.ls(nodes, transforms=True)),
        "meshes": len(cmds.ls(nodes, type="mesh", noIntermediate=True)),
        "materials": len(cmds.ls(nodes, materials=True)),
        "joints": len(cmds.ls(nodes, type="joint")),
        "animation_curves": len(cmds.ls(nodes, type="animCurve")),
    }

def snapshot_points():
    points = []
    for shape in cmds.ls(type="mesh", dag=True, long=True, allPaths=True, noIntermediate=True):
        if not cmds.polyEvaluate(shape, vertex=True):
            continue
        selection = om.MSelectionList()
        selection.add(shape)
        mesh = om.MFnMesh(selection.getDagPath(0))
        points.extend((p.x, p.y, p.z) for p in mesh.getPoints(om.MSpace.kWorld))

    return points

def assign_snapshot_colors():
    for shape in cmds.ls(type="mesh", long=True, noIntermediate=True):
        obj = cmds.listRelatives(shape, parent=True)[0]
        color = dcc_utility.object_color(obj)

        material = cmds.shadingNode("lambert", asShader=True, name="SnapshotMaterial")
        cmds.setAttr(material + ".color", *color)
        cmds.setAttr(material + ".diffuse", 0.934434)
        group = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="SnapshotSG")
        cmds.connectAttr(material + ".outColor", group + ".surfaceShader")
        cmds.sets(shape, edit=True, forceElement=group)

def direction_rotation(direction):
    x, y, z = direction
    pitch = math.degrees(math.asin(y))
    yaw = math.degrees(math.atan2(-x, -z))
    return pitch, yaw, 0.0

def step_snapshot(step):
    cmds.colorManagementPrefs(e=True, renderingSpaceName="scene-linear Rec.709-sRGB")
    cmds.colorManagementPrefs(e=True, outputTransformName="Un-tone-mapped (sRGB)")
    cmds.colorManagementPrefs(e=True, outputTransformEnabled=True)

    fit = dcc_utility.fit_camera(snapshot_points(), dcc_utility.axes_y_up)
    direction = dcc_utility.light_direction(dcc_utility.axes_y_up)
    light = cmds.directionalLight(rotation=direction_rotation(direction))
    cmds.setAttr(light + ".useRayTraceShadows", False)
    cmds.setAttr(light + ".useDepthMapShadows", False)
    light_transform = cmds.listRelatives(light, parent=True, fullPath=True)[0]
    camera, shape = cmds.camera(name="SnapshotCamera", orthographic=True)
    try:
        cmds.setAttr(shape + ".renderable", True)
        cmds.setAttr(camera + ".rotate", *direction_rotation(fit.direction))
        cmds.setAttr(camera + ".translate", *fit.origin)
        cmds.setAttr(shape + ".orthographicWidth", fit.extent)
        cmds.setAttr(shape + ".nearClipPlane", fit.near)
        cmds.setAttr(shape + ".farClipPlane", fit.far)

        assign_snapshot_colors()
        cmds.select(light_transform, replace=True)
        cmds.setAttr("hardwareRenderingGlobals.lightingMode", 3)  # Active lights
        cmds.setAttr("defaultRenderGlobals.imageFormat", 32)  # PNG
        cmds.setAttr("defaultRenderGlobals.imageFilePrefix", "snapshot", type="string")
        cmds.workspace(fileRule=["images", os.getcwd()])
        image = cmds.ogsRender(camera=camera, currentFrame=True, width=1024, height=1024)
        output = os.path.abspath(step["output"])
        if os.path.abspath(image) != output:
            shutil.move(image, output)
        if not os.path.isfile(output):
            raise RuntimeError(f"Maya did not render {output}")
    finally:
        cmds.delete(camera, light_transform)

    return {"output": step["output"]}

def matrix_to_ir(matrix):
    values = list(matrix)
    return [
        values[0:3],
        values[4:7],
        values[8:11],
        values[12:15],
    ]

def add_skin(ir_scene, ir_nodes, ir_bones, ir_mesh, skin_name):
    selection = om.MSelectionList()
    selection.add(skin_name)
    skin = oma.MFnSkinCluster(selection.getDependNode(0))
    influences = skin.influenceObjects()
    if not influences:
        return

    geometry = om.MMatrix(cmds.getAttr(skin_name + ".geomMatrix"))
    for influence in influences:
        _, weights = skin.getPointsAffectedByInfluence(influence)
        path = influence.fullPathName()
        if path not in ir_bones:
            ir_bones[path] = ir_scene.add_bone(ir_nodes[path].name)
            ir_nodes[path].set_bone(ir_bones[path])

        index = skin.indexForInfluenceObject(influence)
        inverse_bind = om.MMatrix(cmds.getAttr(f"{skin_name}.bindPreMatrix[{index}]"))
        ir_bones[path].add_skin(ir_mesh, matrix_to_ir(geometry * inverse_bind),
                                matrix_to_ir(inverse_bind.inverse()), len(weights))

def scene_to_ir():
    ir_scene = dcc_utility.IrScene()
    axes = dcc_utility.IrAxes("+X", "+Z", "-Y") if cmds.upAxis(q=True, axis=True) == "z" else dcc_utility.IrAxes("+X", "+Y", "+Z")
    ir_scene.set_coordinates(axes, 0.01)
    ir_nodes = {}
    ir_bones = {}
    ir_meshes = {}

    for path in cmds.ls(dag=True, transforms=True, long=True, allPaths=True):
        ir_nodes[path] = ir_scene.add_node(dag_leaf(path))

    for path, ir_node in ir_nodes.items():
        selection = om.MSelectionList()
        selection.add(path)
        dag = selection.getDagPath(0)
        parent_path = dag_parent(path)
        if parent_path:
            ir_node.set_parent(ir_nodes[parent_path])
        transform = om.MFnTransform(dag)
        translation = [transform.findPlug("translate" + axis, False).asDouble() for axis in "XYZ"]
        angles = [transform.findPlug("rotate" + axis, False).asDouble() for axis in "XYZ"]
        order = transform.findPlug("rotateOrder", False).asInt()
        rotation = om.MEulerRotation(*angles, order).asQuaternion()
        scale = [transform.findPlug("scale" + axis, False).asDouble() for axis in "XYZ"]
        ir_node.set_local_transform(translation, rotation, scale)
        ir_node.set_global_matrix(matrix_to_ir(dag.inclusiveMatrix()))
        if dag.node().hasFn(om.MFn.kJoint):
            ir_bones[path] = ir_scene.add_bone(ir_node.name)
            ir_node.set_bone(ir_bones[path])

    for path in cmds.ls(type="mesh", dag=True, long=True, allPaths=True, noIntermediate=True):
        selection = om.MSelectionList()
        selection.add(path)
        shape = selection.getDagPath(0)
        fn = om.MFnMesh(shape)
        ir_parent = ir_nodes[dag_parent(path)]
        key = fn.uuid().asString()
        if key not in ir_meshes:
            ir_mesh = ir_scene.add_mesh(fn.name())
            ir_meshes[key] = ir_mesh
            if fn.numVertices:
                points = np.asarray(fn.getPoints(om.MSpace.kObject))[:, :3]
                ir_mesh.set_bounds(points.min(axis=0).tolist(), points.max(axis=0).tolist())
            else:
                ir_mesh.set_bounds((0, 0, 0), (0, 0, 0))
            for skin in cmds.ls(cmds.listHistory(path, pruneDagObjects=True), type="skinCluster"):
                add_skin(ir_scene, ir_nodes, ir_bones, ir_mesh, skin)
        ir_parent.set_mesh(ir_meshes[key])

    return ir_scene

def step_dump(step):
    ir_scene = scene_to_ir()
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
        case "snapshot":
            return step_snapshot(step)
        case _:
            raise ValueError(f"Unknown step: {step['type']}")

def main():
    config = json.loads(sys.argv[1])
    result = {
        "steps": [],
    }

    try:
        maya.standalone.initialize(name="python")
        try:
            cmds.file(new=True, force=True)
            for step in config["steps"]:
                result["steps"].append(run_step(step))
        finally:
            maya.standalone.uninitialize()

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
