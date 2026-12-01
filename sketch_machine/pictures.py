"""Image on a drawing plane: projected from exactly one direction (no triplanar projection), for tracing contours and
as a reference in the 3D view.

The picture is a setting of the plane's object in the core (settings["picture"], read as read.Plane.picture): {"asset":
file name of the image in the scene (read.board_image), "image_aspect": width/height, "matrix": world -> image space
(-1..1), "aspect": width/height of this space, "frame": pose of the plane at projection time, "size": its size then,
"on": visible, "locked": Project locked}. The image is fitted without distortion and moves with the plane (frame).
"""
import numpy as np

from .core import read

FILE_FILTER = "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp"
MAX_TEXTURE = 4096  # the longer image edge is scaled down for display (the file stays as it is)


def _mesh(obj):
    """Triangle corner points (6, 3) of the plane."""
    return obj.corners()[[0, 1, 2, 0, 2, 3]]


def _frame(obj):
    """4x4: pose of the plane (follows move and rotate)."""
    frame = np.eye(4)
    frame[:3, 0], frame[:3, 1], frame[:3, 2], frame[:3, 3] = obj.axis_u, obj.axis_v, obj.normal, obj.origin
    return frame


def _size_scale(obj, pic):
    """Plane scaled since projection: back to the size at that time in plane coordinates (4x4). Older images without
    a stored size: the current one counts (they stay as they are)."""
    d = np.eye(4)
    if "size" not in pic:
        return d
    su, sv = pic["size"]
    d[0, 0] = su / max(float(obj.size_u), 1e-9)
    d[1, 1] = sv / max(float(obj.size_v), 1e-9)
    return d


def _along_normal(obj):
    """(matrix, aspect ratio): projected straight along the plane's normal, filling the plane."""
    u, v = obj.axis_u, obj.axis_v
    p = _mesh(obj)
    a, b = p @ u, p @ v
    half_u, half_v = max(np.ptp(a) / 2, 1e-6), max(np.ptp(b) / 2, 1e-6)
    m = np.eye(4)
    m[0, :3], m[0, 3] = u / half_u, -(a.min() + half_u) / half_u
    m[1, :3], m[1, 3] = v / half_v, -(b.min() + half_v) / half_v
    m[2] = (0.0, 0.0, 0.0, 0.0)
    return m, float(half_u / half_v)


def from_camera(cam, proj, aspect):
    """(matrix, aspect ratio): from the current camera."""
    view = np.eye(4)
    view[:3, :3] = cam.rot.T
    view[:3, 3] = -cam.rot.T @ cam.eye
    return np.asarray(proj, float) @ view, float(aspect)


def created(obj, asset, image_aspect):
    """The picture setting for a new image on the plane obj (read.Plane): projected from the plane's direction."""
    pic = {"asset": asset, "image_aspect": float(image_aspect), "on": True, "locked": False}
    return projected(obj, pic, *_along_normal(obj))


def projected(obj, pic, matrix, aspect):
    """The picture setting pic projected anew (matrix: world -> image space, aspect of that space) – a new dict; the
    pose and size of the plane now are its starting point (the image moves and scales with the plane from here)."""
    return {**pic, "matrix": np.asarray(matrix, float).tolist(), "aspect": float(aspect),
            "frame": _frame(obj).tolist(), "size": [float(obj.size_u), float(obj.size_v)]}


def draw_matrix(obj):
    """World -> image space (-1..1) in the current pose of the object, with the aspect ratio fitted."""
    pic = obj.picture
    fit = np.eye(4)
    if pic["image_aspect"] > pic["aspect"]:
        fit[1, 1] = pic["image_aspect"] / pic["aspect"]
    else:
        fit[0, 0] = pic["aspect"] / pic["image_aspect"]
    return fit @ np.array(pic["matrix"]) @ np.array(pic["frame"]) @ _size_scale(obj, pic) @ np.linalg.inv(_frame(obj))


def draw_list(scene, planes_visible):
    """For the renderer: [(asset, bytes, matrix, corner points, object id)]."""
    if not planes_visible:
        return []
    out = []
    for obj in read.planes(scene.core):
        pic = obj.picture
        if pic and pic.get("on") and not obj.hidden:
            data = read.board_image(scene, pic["asset"])
            if data is not None:
                out.append((pic["asset"], data, draw_matrix(obj), _mesh(obj), obj.id))
    return out

