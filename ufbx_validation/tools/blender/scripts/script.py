import bpy
import json
import sys
import time
import traceback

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

def run_step(step):
    match step["type"]:
        case "import":
            return step_import(step)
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
