from ufbx_validation.driver import Tool, Context, Stage, ToolOptions, ToolResult
import ufbx
import ufbx_validation.common.dcc_utility as dcc
import math
import json
import os

axis_to_ir = {
    ufbx.CoordinateAxis.POSITIVE_X: dcc.IrAxis.POSITIVE_X,
    ufbx.CoordinateAxis.POSITIVE_Y: dcc.IrAxis.POSITIVE_Y,
    ufbx.CoordinateAxis.POSITIVE_Z: dcc.IrAxis.POSITIVE_Z,
    ufbx.CoordinateAxis.NEGATIVE_X: dcc.IrAxis.NEGATIVE_X,
    ufbx.CoordinateAxis.NEGATIVE_Y: dcc.IrAxis.NEGATIVE_Y,
    ufbx.CoordinateAxis.NEGATIVE_Z: dcc.IrAxis.NEGATIVE_Z,
} 

def axes_to_ir(axes: ufbx.CoordinateAxes) -> dcc.IrAxes:
    return dcc.IrAxes(
        axis_to_ir[axes.right],
        axis_to_ir[axes.up],
        axis_to_ir[axes.front])

def matrix_to_ir(matrix: ufbx.Matrix) -> list:
    return [matrix.c0, matrix.c1, matrix.c2, matrix.c3]

def attrib_name(attrib: ufbx.Element) -> str:
    if attrib.name:
        return attrib.name
    elif attrib.instances:
        return attrib.instances[0].name
    else:
        return ""

def scene_to_ir(scene: ufbx.Scene) -> dcc.IrScene:
    ir_scene = dcc.IrScene()

    ir_scene.set_coordinates(axes_to_ir(scene.settings.axes), scene.settings.unit_meters)

    ir_meshes = {}
    ir_nodes = {}
    ir_bones = {}

    for mesh in scene.meshes:
        min_x = min_y = min_z = +math.inf
        max_x = max_y = max_z = -math.inf
        for vertex in mesh.vertices:
            min_x = min(min_x, vertex.x)
            min_y = min(min_y, vertex.y)
            min_z = min(min_z, vertex.z)
            max_x = max(max_x, vertex.x)
            max_y = max(max_y, vertex.y)
            max_z = max(max_z, vertex.z)

        ir_mesh = ir_scene.add_mesh(attrib_name(mesh))
        if mesh.vertices:
            ir_mesh.set_bounds((min_x, min_y, min_z), (max_x, max_y, max_z))
        else:
            ir_mesh.set_bounds((0, 0, 0), (0, 0, 0))

        ir_meshes[mesh] = ir_mesh

    for bone in scene.bones:
        ir_bone = ir_scene.add_bone(attrib_name(bone))
        ir_bones[bone] = ir_bone

    # Nodes are already in topological order in ufbx
    for node in scene.nodes:
        if node.is_root:
            continue

        ir_node = ir_scene.add_node(node.name)
        ir_nodes[node] = ir_node

        ir_node.set_local_transform(
            tuple(node.local_transform.translation),
            tuple(node.local_transform.rotation),
            tuple(node.local_transform.scale))
        ir_node.set_global_matrix(matrix_to_ir(node.node_to_world))

        if node.mesh:
            ir_node.set_mesh(ir_meshes[node.mesh])
        if node.bone:
            ir_node.set_bone(ir_bones[node.bone])

        if node.parent and not node.parent.is_root:
            ir_node.set_parent(ir_nodes[node.parent])

    for mesh in scene.meshes:
        if not mesh.skin_deformers:
            continue

        for skin in mesh.skin_deformers:
            for cluster in skin.clusters:
                # TODO: Let's let this crash on purpose to find out if we have boneless clusters
                ir_mesh = ir_meshes[mesh]
                ir_bone = ir_bones[cluster.bone_node.bone]
                ir_bone.add_skin(ir_mesh, cluster.geometry_to_bone, cluster.bind_to_world, cluster.num_weights)

    for stack in scene.anim_stacks:
        ir_take = ir_scene.add_take(stack.name)
        ir_take.set_time_range(stack.time_begin, stack.time_end)

    return ir_scene

def ufbx_worker(ctx: Context, stage: Stage, opts: ToolOptions):
    scene: ufbx.Scene = None

    for step in stage.steps:
        if step["type"] == "import":
            assert step["importer"] == "ufbx"
            assert not scene
            path = os.path.join(opts.case_path, step["input"])
            scene = ufbx.load_file(path)
            assert scene
        elif step["type"] == "dump":
            path = os.path.join(opts.stage_path, step["output"])
            ir_scene = scene_to_ir(scene)
            ir_json = ir_scene.json()
            with open(path, "wt", encoding="utf-8") as f:
                json.dump(ir_json, f, indent=2)
        else:
            raise ValueError(f"bad step type: {step["type"]}")

class Ufbx(Tool):
    def __init__(self, config):
        super().__init__(config)

    async def run(self, ctx: Context, stage: Stage, opts: ToolOptions) -> ToolResult:
        await ctx.spawn_thread(ufbx_worker, stage, opts)
        return ToolResult(success=True)

def create_tool(config):
    return Ufbx(config)

