"""Reflection cards: area lights placed by the reflection math, kept in the "Reflection Painter Cards"
collection. Picking (mouse ray -> surface point and smooth normal) lives here too, so the
modal operator, the re-aim button and the live tests all use the same code."""

import math

import bpy
from mathutils import Matrix, Vector, geometry

from . import rp_math
from .props import COLLECTION, get_settings

BUSY = False  # set while this module writes card data, so property updates don't recurse
GRADIENT_NODE = "Reflection Painter Gradient"


# ------------------------------------------------------------------ cards and the collection
def is_card(obj):
    return obj is not None and obj.type == 'LIGHT' and getattr(obj, "reflection_painter", None) is not None and obj.reflection_painter.is_card


def card_collection(context, create=False):
    coll = bpy.data.collections.get(COLLECTION)
    if coll is None and create:
        coll = bpy.data.collections.new(COLLECTION)
    if coll is not None and create and context.scene.collection.children.get(coll.name) is None \
            and coll not in context.scene.collection.children_recursive:
        context.scene.collection.children.link(coll)
    return coll


def cards_in(context):
    coll = card_collection(context)
    return [o for o in coll.objects if is_card(o)] if coll is not None else []


def active_card(context, scene_data=None):
    """The card selected in the panel's list (None if the list is empty)."""
    coll = bpy.data.collections.get(COLLECTION)
    if coll is None:
        return None
    sd = scene_data if scene_data is not None else context.scene.reflection_painter
    i = sd.active_index
    if 0 <= i < len(coll.objects):
        obj = coll.objects[i]
        return obj if is_card(obj) else None
    return None


def set_active(context, obj):
    coll = card_collection(context)
    if coll is None:
        return
    for i, o in enumerate(coll.objects):
        if o == obj:
            context.scene.reflection_painter.active_index = i
            return


# ------------------------------------------------------------------ light set-up
def _use_light_nodes(light):
    """Light node trees: Blender 4.x needs use_nodes; 5.x always has a tree (use_nodes is
    deprecated there, so it's only touched if the tree is missing)."""
    if bpy.app.version < (5, 0, 0):
        light.use_nodes = True
    elif light.node_tree is None:
        light.use_nodes = True
    return light.node_tree


def build_light_tree(light, gradient):
    """Gradient: emission strength follows a colour ramp over the light's parametric Y
    (0 at one end of the card's length, 1 at the other). Plain: a single Emission node,
    or no node tree at all on 4.x."""
    if not gradient:
        if bpy.app.version < (5, 0, 0):
            light.use_nodes = False
            return None
        nt = light.node_tree
        if nt is None or nt.nodes.get(GRADIENT_NODE) is None:
            return nt
    nt = _use_light_nodes(light)
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputLight')
    out.location = (300, 0)
    em = nt.nodes.new('ShaderNodeEmission')
    em.location = (100, 0)
    em.inputs["Strength"].default_value = 1.0
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    if gradient:
        geo = nt.nodes.new('ShaderNodeNewGeometry')
        geo.location = (-500, 0)
        sep = nt.nodes.new('ShaderNodeSeparateXYZ')
        sep.location = (-320, 0)
        ramp = nt.nodes.new('ShaderNodeValToRGB')
        ramp.name = ramp.label = GRADIENT_NODE
        ramp.location = (-150, 0)
        cr = ramp.color_ramp
        cr.interpolation = 'EASE'
        cr.elements[0].position, cr.elements[0].color = 0.0, (0.0, 0.0, 0.0, 1.0)
        cr.elements[1].position, cr.elements[1].color = 1.0, (1.0, 1.0, 1.0, 1.0)
        nt.links.new(geo.outputs["Parametric"], sep.inputs[0])
        nt.links.new(sep.outputs["Y"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], em.inputs["Strength"])
    return nt


def gradient_ramp(obj):
    """The gradient card's ColorRamp node (to draw in the panel), or None."""
    light = obj.data
    nt = getattr(light, "node_tree", None)
    if nt is None or (bpy.app.version < (5, 0, 0) and not light.use_nodes):
        return None
    return nt.nodes.get(GRADIENT_NODE)


def apply_shape(obj, shape, keep_size=False, size=None):
    """Set the light's shape (and, for a new card, its size, softness and power)."""
    global BUSY
    spec = rp_math.SHAPES[shape]
    light = obj.data
    BUSY = True
    try:
        obj.reflection_painter.shape = shape
        if keep_size:
            w, l = light.size, light.size_y if light.shape in ('RECTANGLE', 'ELLIPSE') else light.size
            light.shape = spec["light_shape"]
            if spec["light_shape"] in ('RECTANGLE', 'ELLIPSE'):
                if l <= w * 1.01:  # coming from a square/round card: give it the shape's proportions
                    l = w * spec["length"] / spec["width"]
                light.size, light.size_y = w, l
        else:
            st = get_settings()
            d = rp_math.card_defaults(shape, size, st.size_factor, st.brightness)
            light.shape = d["light_shape"]
            light.size = d["size"]
            light.size_y = d["size_y"]
            light.spread = d["spread"]
            light.energy = d["energy"]
        build_light_tree(light, spec["gradient"])
    finally:
        BUSY = False


def new_card(context, shape, target):
    """A new card (area light) for target, in the Reflection Painter Cards collection.
    The light is hidden from the camera (it should only show in reflections and light the
    product); set explicitly rather than relying on Blender's default."""
    size = product_size(context, target)
    name = "RP_" + rp_math.SHAPES[shape]["label"]
    light = bpy.data.lights.new(name, 'AREA')
    obj = bpy.data.objects.new(name, light)
    obj.visible_camera = False
    card_collection(context, create=True).objects.link(obj)
    obj.reflection_painter.is_card = True
    obj.reflection_painter.target = target
    apply_shape(obj, shape, size=size)
    global BUSY
    BUSY = True
    try:
        obj.reflection_painter.distance = rp_math.default_distance(size, get_settings().distance_factor)
    finally:
        BUSY = False
    return obj


def delete_card(obj):
    light = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    if light is not None and light.users == 0:
        bpy.data.lights.remove(light)


# ------------------------------------------------------------------ product size and axes
def product_size(context, target):
    dims = tuple(target.dimensions) if target is not None else ()
    us = context.scene.unit_settings
    sl = us.scale_length if us.system != 'NONE' else 1.0
    return rp_math.reference_size(dims, sl)


def up_axis(target):
    """World-space axis the card's length follows: the product's longest local axis."""
    if target is None or not get_settings().align_long_axis:
        return (0.0, 0.0, 1.0)
    dims = tuple(target.dimensions)
    if max(dims) <= 0:
        return (0.0, 0.0, 1.0)
    ax = rp_math.long_axis(dims)
    v = target.matrix_world.to_3x3().col[ax]
    return tuple(v.normalized()) if v.length > 0 else (0.0, 0.0, 1.0)


# ------------------------------------------------------------------ camera
class NoCamera(rp_math.PlacementError):
    pass


def camera_info(scene):
    cam = scene.camera
    if cam is None:
        raise NoCamera("No active camera. Add a camera (or set one active): highlights are placed for the scene camera.")
    mw = cam.matrix_world
    fwd = -(mw.to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()
    ortho = cam.type == 'CAMERA' and cam.data.type == 'ORTHO'
    return cam, mw.translation.copy(), fwd, ortho


def view_dir_for(scene, point):
    cam, loc, fwd, ortho = camera_info(scene)
    return Vector(rp_math.view_direction(tuple(loc), tuple(point), tuple(fwd), ortho))


def camera_ray(scene, u, v):
    """World ray (origin, direction) from the scene camera through a point of the camera
    frame (u, v in 0..1 from the bottom-left), the way the render sees it."""
    cam, loc, fwd, ortho = camera_info(scene)
    tr, br, bl, tl = cam.data.view_frame(scene=scene)
    p = bl + (br - bl) * u + (tl - bl) * v
    mw = cam.matrix_world
    if ortho:
        return mw @ Vector((p.x, p.y, 0.0)), fwd
    return loc, ((mw @ p) - loc).normalized()


# ------------------------------------------------------------------ picking
class Hit:
    __slots__ = ("obj", "location", "normal", "face_normal")

    def __init__(self, obj, location, normal, face_normal):
        self.obj, self.location, self.normal, self.face_normal = obj, location, normal, face_normal


def _smooth_normal(obj_eval, local_point, poly_index):
    """Interpolated (smooth-shaded) normal of the evaluated mesh at a point on a face, in
    local space. Uses the mesh's own triangles for that face (the ones Cycles renders, which
    matters on non-planar quads) and its corner normals, so flat faces, sharp edges and custom
    normals come out the way they shade."""
    me = obj_eval.data
    if not isinstance(me, bpy.types.Mesh) or not (0 <= poly_index < len(me.polygons)):
        return None
    poly = me.polygons[poly_index]
    if not poly.use_smooth and not getattr(me, "has_custom_normals", False):
        return None
    cn = me.corner_normals
    tris = me.loop_triangles
    # A face with n corners has n - 2 triangles, stored in face order.
    first = poly.loop_start - 2 * poly_index
    best, best_d = None, None
    for k in range(first, first + poly.loop_total - 2):
        t = tris[k]
        a, b, c = (me.vertices[v].co for v in t.vertices)
        na, nb, nc = (cn[li].vector for li in t.loops)
        n = geometry.barycentric_transform(local_point, a, b, c, na, nb, nc)
        if geometry.intersect_point_tri(local_point, a, b, c) is not None:
            best = n
            break
        d = (local_point - (a + b + c) / 3.0).length
        if best_d is None or d < best_d:
            best, best_d = n, d
    if best is None or best.length < 1e-9:
        return None
    return best.normalized()


def ray_pick(context, origin, direction, depsgraph=None):
    """First surface along the ray: Hit with world location and smooth world normal, or None."""
    dg = depsgraph or context.evaluated_depsgraph_get()
    ok, loc, fnorm, index, obj, matrix = context.scene.ray_cast(dg, Vector(origin), Vector(direction))
    if not ok or obj is None:
        return None
    orig = obj.original if hasattr(obj, "original") else obj
    n_world = fnorm.normalized()
    try:
        ev = orig.evaluated_get(dg)
        mi = matrix.inverted()
        local = mi @ loc
        n_local = _smooth_normal(ev, local, index)
        if n_local is not None:
            n_world = (matrix.inverted().transposed().to_3x3() @ n_local).normalized()
    except Exception:
        pass
    # Make the normal face the ray (single-sided products with flipped normals still work).
    if n_world.dot(Vector(direction)) > 0 and fnorm.dot(Vector(direction)) > 0:
        n_world = -n_world
        fnorm = -fnorm
    return Hit(orig, loc.copy(), n_world, fnorm.normalized())


def region_ray(region, rv3d, coord):
    from bpy_extras import view3d_utils
    o = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
    d = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
    return o, d.normalized()


def hidden_from_camera(context, point, size):
    """True if something sits between the camera and point (the highlight won't be seen)."""
    try:
        cam, loc, fwd, ortho = camera_info(context.scene)
    except NoCamera:
        return False
    p = Vector(point)
    if ortho:
        d = fwd
        o = p - d * (size * 100.0)
    else:
        o = loc
        d = (p - loc).normalized()
    dist = (p - o).length
    ok, hit, *_ = context.scene.ray_cast(context.evaluated_depsgraph_get(), o, d, distance=dist * (1 - 1e-4))
    return bool(ok) and (hit - p).length > size * 1e-3


# ------------------------------------------------------------------ placement
def place(context, obj, hit):
    """Store the hit on the card and move the card to where it reflects into the camera."""
    global BUSY
    V = view_dir_for(context.scene, hit.location)
    pose = rp_math.card_pose(tuple(hit.location), tuple(hit.normal), tuple(V), obj.reflection_painter.distance,
                             up_axis(hit.obj))
    t = hit.obj
    mi = t.matrix_world.inverted()
    BUSY = True
    try:
        obj.reflection_painter.target = t
        obj.reflection_painter.point = mi @ hit.location
        obj.reflection_painter.normal = (t.matrix_world.to_3x3().transposed() @ hit.normal).normalized()
        obj.reflection_painter.direction = pose["direction"]
    finally:
        BUSY = False
    _set_matrix(obj, pose["location"], pose["columns"])
    return pose


def _set_matrix(obj, location, columns):
    rot = Matrix(rp_math.rows_from_columns(columns))
    obj.rotation_mode = 'XYZ'
    obj.location = location
    obj.rotation_euler = rot.to_euler('XYZ')
    obj.scale = (1.0, 1.0, 1.0)


def surface_point(obj):
    d = obj.reflection_painter
    t = d.target
    if t is None:
        return None, None
    p = t.matrix_world @ Vector(d.point)
    n = (t.matrix_world.inverted().transposed().to_3x3() @ Vector(d.normal)).normalized()
    return p, n


def apply_pose(obj):
    """Move the card along its stored reflection direction to its current distance."""
    p, _ = surface_point(obj)
    if p is None:
        return
    d = obj.reflection_painter
    r = Vector(d.direction).normalized()
    cols = rp_math.basis_from_z(tuple(r), up_axis(d.target))
    _set_matrix(obj, tuple(p + r * d.distance), cols)


def reaim(context, obj):
    """Recompute the reflection from the current camera (after the camera or product moved)."""
    p, n = surface_point(obj)
    if p is None:
        raise rp_math.PlacementError("%s has no product to aim at." % obj.name)
    return place(context, obj, Hit(obj.reflection_painter.target, p, n, n))
