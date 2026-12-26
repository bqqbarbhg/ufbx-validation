import numpy as np
from collections import namedtuple
import colorsys
import hashlib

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
