import math
import json
import os
import shutil
import sys
import time
import traceback

import maya.standalone
from maya import cmds
from maya.api import OpenMaya as om

script_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(script_dir, "..", "..", "..", "common")))
import dcc_utility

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

def run_step(step):
    match step["type"]:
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
