import numpy as np
from collections import namedtuple
import colorsys
import hashlib
from enum import Enum

# -- Utilities shared for DCC tools

# Basic math

norm = np.linalg.norm
cross = np.cross
dot = np.dot

def vec3(x, y, z):
    return np.array((x, y, z))

def matrix_columns(x, y, z):
    return np.column_stack((x, y, z))

def normalize(v):
    len = norm(v)
    if len > 0:
        return v / len
    else:
        return np.asarray((0, 0, 0))

def mul_point(points, mat):
    return points @ mat.T

# Canonical right, up, front axes
axes_y_up = matrix_columns((1, 0, 0), (0, 1, 0), (0, 0, 1))
axes_z_up = matrix_columns((1, 0, 0), (0, 0, 1), (0, -1, 0))

CameraFit = namedtuple("CameraFit", "origin direction extent near far")

def fit_camera(points, axes):
    """Fit camera to content to snapshot
    
    points: Iterable of 3D world-space points to fit to
    axes: DCC axes, use either `axes_y_up` or `axes_z_up`
    """

    up = vec3(0, 1, 0)
    dir = normalize(vec3(-1.5, -1.5, -2.0))
    right = normalize(cross(up, dir))
    up = normalize(cross(dir, right))
    view_to_world = matrix_columns(right, up, dir)
    world_to_view = view_to_world.T

    world_to_dcc = axes
    dcc_to_world = world_to_dcc.T

    if len(points) > 0:
        points_norm = mul_point(points, world_to_view @ dcc_to_world)
        bounds_min = points_norm.min(axis=0)
        bounds_max = points_norm.max(axis=0)
    else:
        # Keep the camera and clipping planes valid for empty scenes.
        bounds_min = vec3(-0.5, -0.5, -0.5)
        bounds_max = vec3(0.5, 0.5, 0.5)

    epsilon = 1e-8
    bounds_center = (bounds_min + bounds_max) / 2
    bounds_extent = np.maximum(bounds_max - bounds_min, epsilon)

    near = 0.25 * bounds_extent[2]
    far = 4.0 * bounds_extent[2]
    view_camera_pos = vec3(bounds_center[0], bounds_center[1], bounds_center[2] - bounds_extent[2])
    view_camera_dir = vec3(0, 0, 1)

    zoom_factor = 1.15
    camera_extent = max(bounds_extent[0], bounds_extent[1]) * zoom_factor

    view_to_dcc = world_to_dcc @ view_to_world
    return CameraFit(
        origin=mul_point(view_camera_pos, view_to_dcc),
        direction=mul_point(view_camera_dir, view_to_dcc), 
        extent=camera_extent,
        near = near,
        far = far)

def light_direction(axes):
    """Get a direction for the snapshot light.
    
    axes: DCC axes, use either `axes_y_up` or `axes_z_up`
    """

    light_dir = normalize(vec3(-1, -1, -1))
    world_to_dcc = axes
    return mul_point(light_dir, world_to_dcc)

def object_color(name):
    """Determine a color for an object given its name.
    
    Returns the color in linear sRGB.
    """

    hue = hashlib.md5(name.encode("utf-8")).digest()[0] / 255.0
    return colorsys.hsv_to_rgb(hue, 0.4, 0.65)

# Scene intermediate representation for diagnosing issues

IrAxes = namedtuple("IrAxes", "right up front")
IrSkin = namedtuple("IrSkin", "mesh geometry_to_bone bind_to_world weight_count")

class IrAxis(str, Enum):
    POSITIVE_X = "+X"
    POSITIVE_Y = "+Y"
    POSITIVE_Z = "+Z"
    NEGATIVE_X = "-X"
    NEGATIVE_Y = "-Y"
    NEGATIVE_Z = "-Z"

def vec3_json(vec):
    return { "x": vec[0], "y": vec[1], "z": vec[2] }

def quat_json(vec):
    return { "x": vec[0], "y": vec[1], "z": vec[2], "w": vec[3] }

def dict_json(dict):
    return { k: dict[k].json() for k in sorted(dict.keys()) }

class IrNode:
    def __init__(self, id, name):
        self.id = id
        self.name = name
        self.parent_id = None
        self.mesh_id = None
        self.bone_id = None

    def set_parent(self, node):
        self.parent_id = node.id

    def set_local_transform(self, translation, rotation, scale):
        self.translation = translation
        self.rotation = rotation
        self.scale = scale

    # Array of 4 3D columns
    def set_global_matrix(self, matrix):
        self.world_matrix = matrix

    def set_mesh(self, mesh):
        self.mesh_id = mesh.id

    def set_bone(self, bone):
        self.bone_id = bone.id

    def json(self):
        json = {
            "name": self.name,
            "parent": self.parent_id,
            "local_translation": vec3_json(self.translation),
            "local_rotation": quat_json(self.rotation),
            "local_scale": vec3_json(self.scale),
            "world_matrix": self.world_matrix,
        }

        if self.mesh_id:
            json["mesh"] = self.mesh_id
        if self.bone_id:
            json["bone"] = self.bone_id

        return json

class IrMesh:
    # Local bounds
    def __init__(self, id):
        self.id = id

    def set_bounds(self, bounds_min, bounds_max):
        self.bounds_min = bounds_min
        self.bounds_max = bounds_max

    def json(self):
        return {
            "min": vec3_json(self.bounds_min),
            "max": vec3_json(self.bounds_max),
        }

class IrBone:
    def __init__(self, id):
        self.id = id
        self.skins = []

    def add_skin(self, mesh, geometry_to_bone, bind_to_world, weight_count):
        self.skins.append(IrSkin(mesh.id, geometry_to_bone, bind_to_world, weight_count))

    def json(self):
        return {
            "skins": [skin._asdict() for skin in self.skins],
        }

class IrTake:
    def __init__(self, id, name):
        self.id = id
        self.name = name

    def set_time_range(self, time_begin, time_end):
        self.time_begin = time_begin
        self.time_end = time_end

    def json(self):
        return {
            "name": self.name,
            "time_begin": self.time_begin,
            "time_end": self.time_end,
        }

class IrScene:
    def __init__(self):
        self.nodes = {}
        self.meshes = {}
        self.bones = {}
        self.takes = {}

    def set_coordinates(self, axes, unit_meters):
        self.axes = axes
        self.unit_meters = unit_meters

    def add_node(self, name):
        if not name:
            name = "node"

        n = 0
        id = name
        while id in self.nodes:
            n += 1
            id = f"{name}-{n}"
        node = IrNode(id, name)
        self.nodes[id] = node
        return node

    def add_bone(self, name):
        if not name:
            name = "bone"

        n = 0
        id = name
        while id in self.bones:
            n += 1
            id = f"{name}-{n}"
        bone = IrBone(id)
        self.bones[id] = bone
        return bone

    def add_mesh(self, name):
        if not name:
            name = "mesh"

        n = 0
        id = name
        while id in self.meshes:
            n += 1
            id = f"{name}-{n}"
        mesh = IrMesh(id)
        self.meshes[id] = mesh
        return mesh

    def add_take(self, name):
        if not name:
            name = "take"

        n = 0
        id = name
        while id in self.takes:
            n += 1
            id = f"{name}-{n}"
        take = IrTake(id, name)
        self.takes[id] = take
        return take

    def json(self):
        return {
            "settings": {
                "axes": self.axes._asdict(),
                "unit_meters": self.unit_meters,
            },
            "nodes": dict_json(self.nodes),
            "meshes": dict_json(self.meshes),
            "bones": dict_json(self.bones),
            "takes": dict_json(self.takes),
        }

