"""Reflection Painter math: pure Python (no bpy, no mathutils) so pytest can check it.

Vectors are 3-tuples. The camera looks along V (camera -> surface point P). A mirror at P
with unit normal N sends that view ray along R = V - 2(V.N)N, so a card centred on
L = P + R * distance and facing back along -R shows up at P in the camera.

A Blender area light emits along its local -Z axis, so the card's local +Z is R. Its local
Y (the length of a strip) follows the product's long axis where possible.
"""

import math

# ------------------------------------------------------------------ vectors
def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def length(a):
    return math.sqrt(dot(a, a))


def normalize(a):
    n = length(a)
    if n < 1e-12:
        raise ValueError("zero-length vector")
    return (a[0] / n, a[1] / n, a[2] / n)


class PlacementError(Exception):
    """A highlight can't be placed here; the message is shown to the artist as is."""


# ------------------------------------------------------------------ reflection
def view_direction(camera_location, point, camera_forward=None, ortho=False):
    """V: from the camera to the surface point (perspective), or the camera's forward axis
    (orthographic, where every view ray is parallel)."""
    if ortho:
        if camera_forward is None:
            raise ValueError("an orthographic camera needs its forward axis")
        return normalize(camera_forward)
    return normalize(sub(point, camera_location))


def reflect(v, n):
    """R = V - 2(V.N)N, with N normalised first."""
    n = normalize(n)
    d = dot(v, n)
    return normalize(sub(v, scale(n, 2.0 * d)))


def facing_normal(v, n):
    """The surface normal as the camera sees it. A normal facing away from the camera
    (V.N > 0) means the click landed on a back face (or flipped normals) and is refused."""
    n = normalize(n)
    if dot(v, n) >= -1e-6:
        raise PlacementError("That spot faces away from the camera. Click a side the camera sees.")
    return n


def basis_from_z(z, up):
    """Columns (x, y, z) of a right-handed rotation whose +Z is z and whose +Y is as close
    to up as possible. Falls back to another up axis when z is (nearly) parallel to up."""
    z = normalize(z)
    for cand in (up, (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)):
        cand = normalize(cand)
        y = sub(cand, scale(z, dot(cand, z)))
        if length(y) > 1e-3:
            y = normalize(y)
            x = cross(y, z)
            return (x, y, z)
    raise ValueError("no usable up axis")  # unreachable: three orthogonal candidates


def card_pose(point, normal, view_dir, distance, up=(0.0, 0.0, 1.0)):
    """Where the card goes for a highlight at point. Returns dict(location, direction,
    columns): direction is R, columns the card's rotation (x, y, z) with z = R so the
    light's -Z aims back at point."""
    if not distance > 0:
        raise PlacementError("Distance must be greater than zero.")
    v = normalize(view_dir)
    n = facing_normal(v, normal)
    r = reflect(v, n)
    loc = add(point, scale(r, distance))
    return dict(location=loc, direction=r, columns=basis_from_z(r, up))


def rows_from_columns(cols):
    """3x3 rotation as rows (what mathutils.Matrix takes) from its columns."""
    return tuple(tuple(cols[c][r] for c in range(3)) for r in range(3))


def mirror_hits_card(origin, direction, card_location, columns, size_x, size_y, shape):
    """Does the ray origin + t*direction (t > 0) hit the card? Returns (hit, (u, v)) where
    u, v are the hit point in card-local units (0, 0 = centre). Used to check placement:
    the camera ray through the clicked pixel, mirrored at the surface, must land on it."""
    x, y, z = columns
    denom = dot(direction, z)
    if abs(denom) < 1e-9:
        return False, None
    t = dot(sub(card_location, origin), z) / denom
    if t <= 0:
        return False, None
    p = add(origin, scale(direction, t))
    d = sub(p, card_location)
    u, v = dot(d, x), dot(d, y)
    hx, hy = size_x / 2.0, size_y / 2.0
    if shape in ("DISK", "ELLIPSE"):
        inside = (u / hx) ** 2 + (v / hy) ** 2 <= 1.0
    else:
        inside = abs(u) <= hx and abs(v) <= hy
    return inside, (u, v)


# ------------------------------------------------------------------ sizes and units
REFERENCE_SIZE_M = 0.15  # a 15 cm product, used when the target has no usable size


def reference_size(dimensions, scale_length=1.0):
    """The product's size in Blender units: its largest dimension. A flat or empty object
    falls back to 15 cm expressed in the scene's units (scale_length = metres per unit)."""
    s = max(abs(float(d)) for d in dimensions) if dimensions else 0.0
    if s > 1e-9:
        return s
    sl = scale_length if scale_length and scale_length > 0 else 1.0
    return REFERENCE_SIZE_M / sl


def long_axis(dimensions):
    """Index (0, 1, 2) of the product's longest local axis; Z wins ties."""
    best = 2
    for i in (0, 1):
        if dimensions[i] > dimensions[best] * 1.001:
            best = i
    return best


def default_distance(size, factor=1.5):
    return max(size * factor, 1e-6)


# id: label, light shape, width and length as a fraction of the product size, spread
# (degrees), gradient, icon, tooltip.
SHAPES = {
    "STRIP": dict(label="Strip", light_shape="RECTANGLE", width=0.12, length=1.2, spread=120.0,
                  gradient=False, icon="ALIGN_JUSTIFY",
                  description="Tall thin rectangle: the classic edge highlight on a can or bottle"),
    "SQUARE": dict(label="Square", light_shape="SQUARE", width=0.6, length=0.6, spread=180.0,
                   gradient=False, icon="MESH_PLANE", description="Square softbox"),
    "ROUND": dict(label="Round", light_shape="DISK", width=0.6, length=0.6, spread=180.0,
                  gradient=False, icon="MESH_CIRCLE", description="Round softbox / octabox"),
    "GRADIENT": dict(label="Gradient", light_shape="RECTANGLE", width=0.25, length=1.2, spread=180.0,
                     gradient=True, icon="NODE_TEXTURE",
                     description="Strip that fades from bright to dark along its length"),
}
SHAPE_ORDER = ("STRIP", "SQUARE", "ROUND", "GRADIENT")


def shape_items():
    """EnumProperty items, in panel order."""
    return [(k, SHAPES[k]["label"], SHAPES[k]["description"], SHAPES[k]["icon"], i)
            for i, k in enumerate(SHAPE_ORDER)]


def card_area(light_shape, size_x, size_y):
    if light_shape == "SQUARE":
        return size_x * size_x
    if light_shape == "DISK":
        return math.pi * (size_x / 2.0) ** 2
    if light_shape == "ELLIPSE":
        return math.pi * (size_x / 2.0) * (size_y / 2.0)
    return size_x * size_y


def card_defaults(shape, size, size_factor=1.0, brightness=10.0):
    """Default light settings for a new card on a product of this size. The light's power
    scales with the card's area, so a card looks equally bright in a scene modelled in
    metres, centimetres or millimetres (Cycles doesn't apply the unit scale to lights)."""
    spec = SHAPES[shape]
    sx = size * spec["width"] * size_factor
    sy = size * spec["length"] * size_factor
    area = card_area(spec["light_shape"], sx, sy)
    return dict(light_shape=spec["light_shape"], size=sx, size_y=sy,
                spread=math.radians(spec["spread"]), energy=brightness * math.pi * area,
                gradient=spec["gradient"])
