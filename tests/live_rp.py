"""Live checks for the standalone Reflection Painter, run inside Blender by tests/live_harness.py.
h is the live_harness module.

Placement is checked three independent ways:
  * mirror: the camera ray through the clicked pixel hits the product at P; mirrored about the
    product's analytic normal there (cylinder: radial, sphere: from the centre), it must land
    on the card, close to its centre, and the card must face P.
  * render: a small Cycles render with only that card lit: the highlight sits on the clicked
    pixel (brightest blob for square/round cards, the strip's column for strips).
  * UI: the real modal operator driven with xdotool in the camera view: the stored point
    projects back to the clicked pixel.
Renders go to $RP_RENDERS (default <out>/../renders).

Phases: steps_rp, steps_persist, steps_coexist, steps_removed.
"""

import importlib
import json
import math
import os
import subprocess
import sys

import bpy
import numpy as np
import faulthandler
faulthandler.enable()
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

M = "bl_ext.user_default.reflection_painter"
MTK = "bl_ext.user_default.marks_toolkit"
COLL = "Reflection Painter Cards"
RP_OUT = None
h = None


def rp(sub=""):
    return importlib.import_module(M + ("." + sub if sub else ""))


def lt():
    return h


# ------------------------------------------------------------------ scene
UNIT = {1.0: (1.0, "METERS"), 100.0: (0.01, "CENTIMETERS"), 1000.0: (0.001, "MILLIMETERS")}
CAN_R, CAN_H = 0.033, 0.12
SPH_R = 0.05


def _material(name, color, rough):
    mat = bpy.data.materials.new(name)
    if bpy.app.version < (5, 0, 0):
        mat.use_nodes = True
    bsdf = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Roughness"].default_value = rough
    return mat


def build_scene(k=1.0, product="CAN", res=(240, 180), samples=16, pretty=False):
    import bmesh
    bpy.ops.wm.read_homefile(use_empty=True)
    sc = bpy.context.scene
    us = sc.unit_settings
    us.system = 'METRIC'
    us.scale_length, us.length_unit = UNIT[k]
    sc.render.engine = 'CYCLES'
    sc.cycles.device = 'CPU'
    sc.cycles.samples = samples
    sc.cycles.use_denoising = bool(pretty)
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.render.resolution_percentage = 100
    sc.view_settings.view_transform = 'AgX' if pretty else 'Standard'
    world = bpy.data.worlds.new("RP_Test_World")
    sc.world = world
    bg = 0.03 if pretty else 0.0
    world.color = (bg, bg, bg)
    if world.node_tree is not None:
        for n in world.node_tree.nodes:
            if n.type == 'BACKGROUND':
                n.inputs["Color"].default_value = (bg, bg, bg, 1.0)
    bm = bmesh.new()
    if product == "CAN":
        bmesh.ops.create_cone(bm, cap_ends=True, segments=64, radius1=CAN_R * k, radius2=CAN_R * k, depth=CAN_H * k)
        for f in bm.faces:
            f.smooth = abs(f.normal.z) < 0.5
        for e in bm.edges:  # sharp rims, as Shade Auto Smooth / Smooth by Angle would mark them
            if len(e.link_faces) == 2 and e.link_faces[0].smooth != e.link_faces[1].smooth:
                e.smooth = False
        loc = (0.0, 0.0, CAN_H * k / 2)
    else:
        bmesh.ops.create_uvsphere(bm, u_segments=64, v_segments=32, radius=SPH_R * k)
        for f in bm.faces:
            f.smooth = True
        loc = (0.0, 0.0, SPH_R * k)
    me = bpy.data.meshes.new(product.title())
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(product.title(), me)
    ob.location = loc
    sc.collection.objects.link(ob)
    color = (0.25, 0.01, 0.015, 1.0) if pretty else (0.01, 0.01, 0.01, 1.0)
    me.materials.append(_material("Gloss", color, 0.12 if pretty else 0.04))
    if pretty:
        floor = bpy.data.objects.new("Floor", bpy.data.meshes.new("Floor"))
        bm = bmesh.new()
        bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.6 * k)
        bm.to_mesh(floor.data)
        bm.free()
        floor.data.materials.append(_material("Floor", (0.05, 0.05, 0.055, 1.0), 0.5))
        sc.collection.objects.link(floor)
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    cam.data.lens = 50
    cam.data.clip_start, cam.data.clip_end = 0.01 * k, 100 * k
    cam.location = (0.0, -0.40 * k, 0.07 * k)
    aim = Vector((0.0, 0.0, 0.06 * k)) - cam.location
    cam.rotation_euler = aim.to_track_quat('-Z', 'Y').to_euler()
    sc.collection.objects.link(cam)
    sc.camera = cam
    bpy.context.view_layer.update()
    return sc, ob, cam


def surface_point(product, k, deg, z_or_elev):
    """A point on the product at an angle from the camera-facing side."""
    a = math.radians(deg)
    if product == "CAN":
        return Vector((CAN_R * k * math.sin(a), -CAN_R * k * math.cos(a), z_or_elev * k))
    e = math.radians(z_or_elev)
    c = Vector((0.0, 0.0, SPH_R * k))
    return c + SPH_R * k * Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))


def analytic_normal(product, k, p):
    if product == "CAN":
        return Vector((p.x, p.y, 0.0)).normalized()
    return (p - Vector((0.0, 0.0, SPH_R * k))).normalized()


def click_uv(sc, p):
    co = world_to_camera_view(sc, sc.camera, p)
    return co.x, co.y


def place_at(sc, uv, shape, card=None):
    C = rp("cards")
    o, d = C.camera_ray(sc, *uv)
    return rp("operators").pick_and_place(bpy.context, o, d, card, shape)


def mirror_check(sc, card, product, k, uv=None):
    """Independent of the tool's own maths: raycast the camera ray, mirror it about the analytic
    normal with mathutils' reflect, intersect the card's plane."""
    cam = sc.camera
    dg = bpy.context.evaluated_depsgraph_get()
    if uv is None:
        p_card = card.reflection_painter.target.matrix_world @ Vector(card.reflection_painter.point)
        uv = click_uv(sc, p_card)
    tr, br, bl, tl = cam.data.view_frame(scene=sc)
    f = bl + (br - bl) * uv[0] + (tl - bl) * uv[1]
    origin = cam.matrix_world.translation
    d = ((cam.matrix_world @ f) - origin).normalized()
    ok, P, _, _, _, _ = sc.ray_cast(dg, origin, d)
    if not ok:
        return dict(hit=False, why="camera ray missed")
    N = analytic_normal(product, k, P)
    R = d.reflect(N)  # mirror of d about the plane with normal N
    mw = card.matrix_world
    L = mw.translation
    z = (mw.to_3x3() @ Vector((0, 0, 1))).normalized()
    x = (mw.to_3x3() @ Vector((1, 0, 0))).normalized()
    y = (mw.to_3x3() @ Vector((0, 1, 0))).normalized()
    t = (L - P).dot(z) / R.dot(z)
    Q = P + R * t
    u, v = (Q - L).dot(x), (Q - L).dot(y)
    l = card.data
    sx = l.size
    sy = l.size_y if l.shape in ('RECTANGLE', 'ELLIPSE') else l.size
    off = math.hypot(u, v) / min(sx, sy)
    aim = math.degrees((-z).angle(P - L))
    inside = (abs(u) <= sx / 2 and abs(v) <= sy / 2) if l.shape in ('RECTANGLE', 'SQUARE') \
        else (u / (sx / 2)) ** 2 + (v / (sy / 2)) ** 2 <= 1
    return dict(hit=bool(t > 0 and inside and off < 0.02 and aim < 0.05), t=t, offset_frac=round(off, 5),
                aim_err_deg=round(aim, 5), uv=[round(uv[0], 4), round(uv[1], 4)])


def render_lum(sc, name):
    path = os.path.join(RP_OUT, "check_%s_%s.exr" % (h.TAG, name))
    s = sc.render.image_settings
    s.file_format = 'OPEN_EXR'
    s.color_depth = '32'
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(path)
    W, H = sc.render.resolution_x, sc.render.resolution_y
    a = np.array(img.pixels[:], dtype=np.float32).reshape(H, W, 4)
    bpy.data.images.remove(img)
    return 0.2126 * a[:, :, 0] + 0.7152 * a[:, :, 1] + 0.0722 * a[:, :, 2]


def blob(lum, frac=0.5):
    m = float(lum.max())
    if m <= 0:
        return None
    ys, xs = np.nonzero(lum >= frac * m)
    w = lum[ys, xs]
    return dict(peak=m, cx=float((xs * w).sum() / w.sum()), cy=float((ys * w).sum() / w.sum()),
                x0=int(xs.min()), x1=int(xs.max()), y0=int(ys.min()), y1=int(ys.max()),
                width=int(xs.max() - xs.min() + 1), mean=float(w.mean()))


def render_check(sc, lum, uv, strip, frac=0.5):
    W, H = sc.render.resolution_x, sc.render.resolution_y
    px, py = uv[0] * W, uv[1] * H  # image rows run bottom-up in Blender's pixel buffer
    b = blob(lum, frac)
    if b is None:
        return dict(hit=False, why="black render")
    if strip:
        ok = abs(b["cx"] - px) < 0.03 * W and b["y0"] - 2 <= py <= b["y1"] + 2
    else:
        ok = math.hypot(b["cx"] - px, b["cy"] - py) < 0.02 * math.hypot(W, H)
    return dict(hit=bool(ok), click_px=[round(px, 1), round(py, 1)],
                highlight_centroid=[round(b["cx"], 1), round(b["cy"], 1)], bbox=[b["x0"], b["y0"], b["x1"], b["y1"]],
                peak=round(b["peak"], 3))


def mark_png(src, dst, points, label=""):
    """Copy of a render with the click point(s) marked (PIL, outside Blender)."""
    code = ("from PIL import Image, ImageDraw\n"
            "im=Image.open(%r).convert('RGB'); d=ImageDraw.Draw(im)\n"
            "for (x,y,c) in %r:\n"
            "    y=im.height-y\n"
            "    d.ellipse((x-9,y-9,x+9,y+9), outline=c, width=2); d.line((x-16,y,x-5,y), fill=c, width=2)\n"
            "    d.line((x+5,y,x+16,y), fill=c, width=2); d.line((x,y-16,x,y-5), fill=c, width=2); d.line((x,y+5,x,y+16), fill=c, width=2)\n"
            "d.text((10,10), %r, fill=(255,255,255))\n"
            "im.save(%r)\n") % (src, points, label, dst)
    subprocess.run(["/usr/bin/python3", "-c", code], capture_output=True, text=True)


def render_png(sc, name):
    path = os.path.join(RP_OUT, "%s_%s.png" % (name, h.TAG))
    s = sc.render.image_settings
    s.file_format = 'PNG'
    s.color_depth = '8'
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)
    return path


# ------------------------------------------------------------------ helpers for the UI part
def cam_view_setup():
    """Viewport looking through the scene camera, framed."""
    ctx = lt().win_ctx()
    a = ctx["area"]
    rv3d = a.spaces.active.region_3d
    with bpy.context.temp_override(**ctx):
        if rv3d.view_perspective != 'CAMERA':
            bpy.ops.view3d.view_camera()
        bpy.ops.view3d.view_center_camera()
    a.spaces.active.shading.type = 'SOLID'


def region_px(p):
    from bpy_extras import view3d_utils
    ctx = lt().win_ctx()
    reg = ctx["region"]
    rv3d = ctx["area"].spaces.active.region_3d
    co = view3d_utils.location_3d_to_region_2d(reg, rv3d, p)
    win = h.main_window()
    return co, (int(round(reg.x + co.x)), int(round(win.height - (reg.y + co.y))))


def card_region_px(card):
    p = card.reflection_painter.target.matrix_world @ Vector(card.reflection_painter.point)
    co, _ = region_px(p)
    return co


def xdo(*args):
    subprocess.run(["xdotool"] + [str(a) for a in args])


def invoke_paint(edit=False):
    with bpy.context.temp_override(**lt().win_ctx()):
        return bpy.ops.reflection_painter.paint('INVOKE_DEFAULT', edit=edit)


def addon_classes():
    return list(rp().CLASSES)


def snap_rp():
    op = rp("operators")
    return dict(
        enabled=M in bpy.context.preferences.addons,
        classes_registered=sum(1 for c in addon_classes() if getattr(c, "is_registered", False)),
        classes_total=len(addon_classes()),
        modal_sessions=op.session_count(),
        draw_handlers=op.draw_handle_count(),
        object_prop=bpy.types.Object.bl_rna.properties.get("reflection_painter") is not None,
        scene_prop=bpy.types.Scene.bl_rna.properties.get("reflection_painter") is not None,
        main_panel=bool(getattr(bpy.types, "REFLECTIONPAINTER_PT_main", None)),
        ops=hasattr(bpy.types, "REFLECTION_PAINTER_OT_paint"),
        prefs=(M in bpy.context.preferences.addons
               and bpy.context.preferences.addons[M].preferences is not None),
    )


def toggle(on):
    """Enable/disable the add-on the way the Preferences checkbox does."""
    with bpy.context.temp_override(window=h.main_window()):
        if on:
            bpy.ops.preferences.addon_enable(module=M)
        else:
            bpy.ops.preferences.addon_disable(module=M)


def open_all_subpanels_for_screenshots():
    """Before the tab is first drawn: re-register the sub-panels open, so screenshots show
    Controls and Settings (Blender keeps a panel's open state per region once drawn)."""
    for c in rp("ui").SUB_PANELS:
        bpy.utils.unregister_class(c)
        c.bl_options = set(c.bl_options) - {"DEFAULT_CLOSED"}
        bpy.utils.register_class(c)


def shot_panel(name="panel"):
    """Screenshot the Reflection Painter tab, then scroll for the rest of it."""
    yield 0.4
    yield from h.open_tab()
    yield 0.6
    h.grab(name, h.sidebar_rect())
    a = h.view3d()
    reg = h.ui_region(a)
    with bpy.context.temp_override(window=h.main_window(), area=a, region=reg):
        for _ in range(3):
            bpy.ops.view2d.scroll_down(page=True)
    yield 0.5
    h.grab(name + "_lower", h.sidebar_rect())
    with bpy.context.temp_override(window=h.main_window(), area=a, region=reg):
        for _ in range(6):
            bpy.ops.view2d.scroll_up(page=True)
    yield 0.3


def camera_visibility_check():
    """Cards are hidden from the camera: a camera on the card's emitting side, looking straight
    at it, sees black; the same card with visible_camera turned on renders bright."""
    sc, ob, cam = build_scene(1.0, "CAN")
    card, _, _ = place_at(sc, click_uv(sc, surface_point("CAN", 1.0, 10, 0.06)), "SQUARE")
    bpy.context.view_layer.update()
    mw = card.matrix_world
    z = (mw.to_3x3() @ Vector((0, 0, 1))).normalized()
    look = bpy.data.objects.new("LookAtCard", bpy.data.cameras.new("LookAtCard"))
    look.data.lens = 50
    look.data.clip_start = 0.001
    # The light emits along its -Z: put the camera 0.12 m out on that side, looking back at it
    # (+Z), so the product sits behind the card and only the card is in frame.
    look.location = mw.translation - z * 0.12
    look.rotation_euler = z.to_track_quat('-Z', 'Y').to_euler()
    sc.collection.objects.link(look)
    sc.camera = look
    ob.hide_render = True
    bpy.context.view_layer.update()
    flag_off = card.visible_camera
    off = float(render_lum(sc, "camvis_off").max())
    card.visible_camera = True
    on = float(render_lum(sc, "camvis_on").max())
    card.visible_camera = False
    # what a bare light object defaults to (why we set it explicitly)
    tmp = bpy.data.objects.new("tmp_default", bpy.data.lights.new("tmp_default", 'AREA'))
    default = tmp.visible_camera
    light = tmp.data
    bpy.data.objects.remove(tmp)
    bpy.data.lights.remove(light)
    return dict(card_visible_camera=flag_off, peak_off=round(off, 5), peak_on=round(on, 3),
                blender_default_for_new_light_object=default)

def n_cards():
    coll = bpy.data.collections.get(COLL)
    return sum(1 for o in coll.objects if o.type == 'LIGHT') if coll else 0


# ===================================================================== rp phase
def steps_rp(hmod):
    global h, RP_OUT
    h = hmod
    rec = h.rec
    RP_OUT = os.environ.get("RP_RENDERS") or os.path.join(os.path.dirname(h.OUT), "renders")
    os.makedirs(RP_OUT, exist_ok=True)
    L = lt()
    yield 1.5
    open_all_subpanels_for_screenshots()  # Controls and Settings open in the panel screenshots
    s = snap_rp()
    main = getattr(bpy.types, "REFLECTIONPAINTER_PT_main", None)
    others = sorted(k for k in bpy.context.preferences.addons.keys() if k.startswith("bl_ext."))
    rec("RP1_registers_cleanly",
        s["enabled"] and s["classes_registered"] == s["classes_total"] and s["object_prop"] and s["scene_prop"]
        and s["ops"] and s["prefs"] and others == [M]
        and isinstance(bpy.context.preferences.addons[M].preferences, bpy.types.AddonPreferences),
        snap=s, extensions=others)
    ops = sorted(n for n in dir(bpy.ops.reflection_painter) if not n.startswith("_"))
    rec("RP2_own_tab_and_ids",
        main is not None and main.bl_category == "Reflection Painter" and main.bl_space_type == "VIEW_3D"
        and ops == ["delete", "paint", "reaim_all", "solo", "use_cycles"]
        and not hasattr(bpy.types, "MTK_RP_PT_main") and "mtk_rp" not in dir(bpy.ops),
        category=getattr(main, "bl_category", None), operators=ops)

    # ---------------------------------------------------------- placement: four shapes on a can
    shape_res = {}
    for shape, deg, z in (("STRIP", 28, 0.06), ("SQUARE", -20, 0.075), ("ROUND", 15, 0.05), ("GRADIENT", 32, 0.06)):
        sc, ob, cam = build_scene(1.0, "CAN")
        uv = click_uv(sc, surface_point("CAN", 1.0, deg, z))
        card, pose, hit = place_at(sc, uv, shape)
        bpy.context.view_layer.update()
        mc = mirror_check(sc, card, "CAN", 1.0, uv)
        lum = render_lum(sc, "can_%s" % shape.lower())
        strip = shape in ("STRIP", "GRADIENT")
        rc = render_check(sc, lum, uv, strip, 0.15 if shape == "GRADIENT" else 0.5)
        l = card.data
        spec = rp("rp_math").SHAPES[shape]
        grad = rp("cards").gradient_ramp(card)
        shape_ok = (l.type == 'AREA' and l.shape == spec["light_shape"] and card.reflection_painter.shape == shape
                    and (grad is not None) == spec["gradient"] and card.users_collection[0].name == COLL
                    and card.reflection_painter.target == ob and abs(card.reflection_painter.distance - 0.18) < 1e-6)
        extra = {}
        if shape == "GRADIENT":
            b = blob(lum, 0.05)
            col = lum[:, max(0, int(b["cx"]) - 2):int(b["cx"]) + 3]
            rows = col.max(axis=1)
            lit = np.nonzero(rows > 0.05 * rows.max())[0]
            top = float(rows[lit[len(lit) * 3 // 4:]].mean())
            bottom = float(rows[lit[:len(lit) // 4]].mean())
            extra = dict(top=round(top, 4), bottom=round(bottom, 4))
            shape_ok = shape_ok and top > 2.0 * bottom  # bright at the top, fading down
        shape_res[shape] = dict(mirror=mc, render=rc, shape_ok=shape_ok, light_shape=l.shape, size=[l.size, l.size_y],
                                spread_deg=round(math.degrees(l.spread), 1), energy=l.energy, **extra)
        rec("RP3_place_%s_mirror" % shape.lower(), mc["hit"], **mc)
        rec("RP4_place_%s_render" % shape.lower(), rc["hit"], **rc)
        rec("RP5_shape_%s_created" % shape.lower(), shape_ok, **{k: v for k, v in shape_res[shape].items()
                                                                  if k not in ("mirror", "render")})
        yield 0.1

    # ---------------------------------------------------------- sphere
    sc, ob, cam = build_scene(1.0, "SPHERE")
    uv = click_uv(sc, surface_point("SPHERE", 1.0, 25, 20))
    card, pose, hit = place_at(sc, uv, "ROUND")
    bpy.context.view_layer.update()
    mc = mirror_check(sc, card, "SPHERE", 1.0, uv)
    rc = render_check(sc, render_lum(sc, "sphere_round"), uv, False)
    rec("RP6_sphere_mirror_and_render", mc["hit"] and rc["hit"], mirror=mc, render=rc)
    yield 0.1

    # ---------------------------------------------------------- subdivided product: normals come from the evaluated mesh
    # (a low-poly sphere with a Subdivision modifier: the ray hits the subdivided surface, and
    # the normal must be the evaluated mesh's, close to the sphere's radial direction)
    import bmesh
    sc, ob, cam = build_scene(1.0, "SPHERE")
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=8, radius=SPH_R)
    for f in bm.faces:
        f.smooth = True
    bm.to_mesh(ob.data)
    bm.free()
    sub = ob.modifiers.new("Subdivision", 'SUBSURF')
    sub.levels = sub.render_levels = 3
    bpy.context.view_layer.update()
    uv = click_uv(sc, surface_point("SPHERE", 1.0, 20, 15))
    card, pose, hit = place_at(sc, uv, "ROUND")
    radial = (hit.location - ob.matrix_world.translation).normalized()
    ang = math.degrees(hit.normal.angle(radial))
    rc = render_check(sc, render_lum(sc, "sphere_subsurf"), uv, False)
    rec("RP6b_modifier_stack_smooth_normal", ang < 1.0 and rc["hit"], normal_vs_radial_deg=round(ang, 4), render=rc)
    # a click from any viewport angle still aims for the scene camera (V comes from the camera, not the view)
    sc, ob, cam = build_scene(1.0, "CAN")
    card, pose, hit = place_at(sc, click_uv(sc, surface_point("CAN", 1.0, 20, 0.06)), "SQUARE")
    P = hit.location.copy()
    loc_cam = card.location.copy()
    side = Vector((0.5, -0.2, 0.3)).normalized()
    c2, _, h2 = rp("operators").pick_and_place(bpy.context, P + side * 0.2, -side, None, "SQUARE")
    rec("RP6c_viewport_angle_does_not_matter", (h2.location - P).length < 1e-5 and (c2.location - loc_cam).length < 1e-5,
        moved=(c2.location - loc_cam).length)
    yield 0.1

    # ---------------------------------------------------------- slide, distance, width, softness
    sc, ob, cam = build_scene(1.0, "CAN")
    uvA = click_uv(sc, surface_point("CAN", 1.0, -25, 0.07))
    uvB = click_uv(sc, surface_point("CAN", 1.0, 25, 0.05))
    card, _, _ = place_at(sc, uvA, "SQUARE")
    bpy.context.view_layer.update()
    la = render_lum(sc, "slide_before")
    locA = card.location.copy()
    place_at(sc, uvB, "SQUARE", card=card)
    bpy.context.view_layer.update()
    lb = render_lum(sc, "slide_after")
    ra, rb = render_check(sc, la, uvA, False), render_check(sc, lb, uvB, False)
    mcB = mirror_check(sc, card, "CAN", 1.0, uvB)
    rec("RP7_slide_moves_highlight", ra["hit"] and rb["hit"] and mcB["hit"] and (card.location - locA).length > 0.01
        and n_cards() == 1, before=ra, after=rb, mirror_after=mcB)
    P = card.reflection_painter.target.matrix_world @ Vector(card.reflection_painter.point)
    card.reflection_painter.distance = 0.30
    bpy.context.view_layer.update()
    mcD = mirror_check(sc, card, "CAN", 1.0, uvB)
    rec("RP8_distance_live", abs((card.location - P).length - 0.30) < 1e-5 and mcD["hit"], mirror=mcD,
        dist=(card.location - P).length)
    card.reflection_painter.distance = 0.18
    # width on a strip: the highlight gets wider
    sc, ob, cam = build_scene(1.0, "CAN", res=(480, 360))
    uv = click_uv(sc, surface_point("CAN", 1.0, 10, 0.06))
    card, _, _ = place_at(sc, uv, "STRIP")
    w0 = blob(render_lum(sc, "width_1x"), 0.5)["width"]
    card.data.size *= 3.0
    w1 = blob(render_lum(sc, "width_3x"), 0.5)["width"]
    rec("RP9_width_live", w1 >= w0 * 1.8, highlight_px_width=[w0, w1])
    lum_s0 = render_lum(sc, "soft_wide")
    card.data.spread = math.radians(5.0)
    lum_s1 = render_lum(sc, "soft_narrow")
    b0, b1 = blob(lum_s0, 0.5), blob(lum_s1, 0.5)
    rec("RP10_softness_spread_live", abs(math.degrees(card.data.spread) - 5.0) < 1e-3 and b0 and b1
        and abs(b1["mean"] - b0["mean"]) / b0["mean"] > 0.05,
        spread_deg=[120.0, 5.0], mean_highlight=[round(b0["mean"], 4), round(b1["mean"], 4)])
    yield 0.1

    # ---------------------------------------------------------- units: m, cm, mm give the same picture
    unit_res = {}
    for k in (1.0, 100.0, 1000.0):
        sc, ob, cam = build_scene(k, "CAN")
        uv = click_uv(sc, surface_point("CAN", k, 20, 0.065))
        card, _, _ = place_at(sc, uv, "SQUARE")
        b = blob(render_lum(sc, "units_%g" % k), 0.5)
        unit_res[k] = dict(distance=card.reflection_painter.distance, size=card.data.size, energy=card.data.energy,
                           cx=round(b["cx"], 2), cy=round(b["cy"], 2), peak=round(b["peak"], 4))
    u1, u100, u1000 = unit_res[1.0], unit_res[100.0], unit_res[1000.0]
    rec("RP11_units_m_cm_mm_consistent",
        abs(u100["distance"] / u1["distance"] - 100) < 1e-3 and abs(u1000["size"] / u1["size"] - 1000) < 1e-2
        and abs(u100["energy"] / u1["energy"] - 1e4) < 1 and all(
            abs(u["cx"] - u1["cx"]) < 1.0 and abs(u["cy"] - u1["cy"]) < 1.0 and abs(u["peak"] / u1["peak"] - 1) < 0.1
            for u in (u100, u1000)), units={str(k): v for k, v in unit_res.items()})

    # ---------------------------------------------------------- errors: no camera, a miss, a back face
    sc, ob, cam = build_scene(1.0, "CAN")
    E = rp("rp_math").PlacementError
    msgs = {}
    o, d = rp("cards").camera_ray(sc, 0.02, 0.98)
    try:
        rp("operators").pick_and_place(bpy.context, o, d, None, "STRIP")
    except E as e:
        msgs["miss"] = str(e)
    try:  # from inside the can looking out: hits the inner side of the wall (a back face)
        rp("operators").pick_and_place(bpy.context, Vector((0, 0, 0.06)), Vector((0, -1, 0)), None, "STRIP")
    except E as e:
        msgs["back_face"] = str(e)
    sc.camera = None
    try:
        rp("operators").pick_and_place(bpy.context, o, d, None, "STRIP")
    except E as e:
        msgs["no_camera"] = str(e)
    notes = [k for k, _ in rp("ui").notes(bpy.context)]
    rec("RP12_clear_errors", n_cards() == 0 and "Nothing under" in msgs.get("miss", "")
        and "faces away" in msgs.get("back_face", "") and "No active camera" in msgs.get("no_camera", "")
        and "camera" in notes, messages=msgs, notes=notes)

    # ---------------------------------------------------------- re-aim after the camera moves
    sc, ob, cam = build_scene(1.0, "CAN")
    uv = click_uv(sc, surface_point("CAN", 1.0, 10, 0.06))
    card, _, _ = place_at(sc, uv, "SQUARE")
    cam.location.x += 0.12
    aim = Vector((0.0, 0.0, 0.06)) - cam.location
    cam.rotation_euler = aim.to_track_quat('-Z', 'Y').to_euler()
    bpy.context.view_layer.update()
    stale = mirror_check(sc, card, "CAN", 1.0)
    rp("cards").set_active(bpy.context, card)
    with bpy.context.temp_override(**L.win_ctx()):
        r = bpy.ops.reflection_painter.reaim_all()
    bpy.context.view_layer.update()
    fresh = mirror_check(sc, card, "CAN", 1.0)
    rec("RP13_reaim_all_to_camera", r == {'FINISHED'} and not stale["hit"] and fresh["hit"], stale=stale, fresh=fresh)

    # ---------------------------------------------------------- renders for review (each shape, slide before/after)
    renders = []
    for shape, deg, z in (("STRIP", 22, 0.06), ("SQUARE", -18, 0.075), ("ROUND", 15, 0.05), ("GRADIENT", 30, 0.06)):
        sc, ob, cam = build_scene(1.0, "CAN", res=(640, 480), samples=48, pretty=True)
        uv = click_uv(sc, surface_point("CAN", 1.0, deg, z))
        place_at(sc, uv, shape)
        p = render_png(sc, "render_%s" % shape.lower())
        mark_png(p, p.replace(".png", "_click.png"), [(uv[0] * 640, uv[1] * 480, (0, 255, 255))],
                 "%s card: cyan = clicked point" % shape.title())
        renders += [p, p.replace(".png", "_click.png")]
        yield 0.1
    sc, ob, cam = build_scene(1.0, "SPHERE", res=(640, 480), samples=48, pretty=True)
    uv = click_uv(sc, surface_point("SPHERE", 1.0, 20, 25))
    place_at(sc, uv, "ROUND")
    p = render_png(sc, "render_round_on_sphere")
    mark_png(p, p.replace(".png", "_click.png"), [(uv[0] * 640, uv[1] * 480, (0, 255, 255))],
             "Round card on a sphere: cyan = clicked point")
    renders += [p, p.replace(".png", "_click.png")]
    sc, ob, cam = build_scene(1.0, "CAN", res=(640, 480), samples=48, pretty=True)
    uvA = click_uv(sc, surface_point("CAN", 1.0, -22, 0.07))
    uvB = click_uv(sc, surface_point("CAN", 1.0, 24, 0.05))
    card, _, _ = place_at(sc, uvA, "STRIP")
    pa = render_png(sc, "render_slide_before")
    place_at(sc, uvB, "STRIP", card=card)
    pb = render_png(sc, "render_slide_after")
    mark_png(pa, pa.replace(".png", "_click.png"), [(uvA[0] * 640, uvA[1] * 480, (0, 255, 255))], "Before slide")
    mark_png(pb, pb.replace(".png", "_click.png"), [(uvA[0] * 640, uvA[1] * 480, (120, 120, 120)),
                                                    (uvB[0] * 640, uvB[1] * 480, (0, 255, 255))],
             "After slide: grey = old point, cyan = new point")
    renders += [pa, pb, pa.replace(".png", "_click.png"), pb.replace(".png", "_click.png")]
    h.RES["info"]["renders"] = renders
    rec("RP14_review_renders_saved", all(os.path.exists(p) and os.path.getsize(p) > 5000 for p in renders),
        count=len(renders))

    # ---------------------------------------------------------- cards are hidden from the camera
    cv = camera_visibility_check()
    rec("RP_CAM_cards_hidden_from_camera", cv["card_visible_camera"] is False and cv["peak_off"] < 0.01
        and cv["peak_on"] > 0.5, **cv)
    yield 0.1

    # ---------------------------------------------------------- the real modal in the UI
    sc, ob, cam = build_scene(1.0, "CAN")
    sc.render.engine = 'CYCLES'
    L.selected_only([ob])
    yield 0.3
    cam_view_setup()
    yield 0.8
    with bpy.context.temp_override(**L.win_ctx()):
        bpy.ops.ed.undo_push(message="before paint")
    A = surface_point("CAN", 1.0, -20, 0.07)
    B = surface_point("CAN", 1.0, 22, 0.055)
    coA, sA = region_px(A)
    coB, sB = region_px(B)
    r = invoke_paint()
    yield 0.4
    during = snap_rp()
    xdo("mousemove", *sA)
    yield 0.2
    xdo("mousedown", 1)
    yield 0.3
    first_point = card_region_px(bpy.data.collections[COLL].objects[0]) if n_cards() else None
    for i in range(1, 7):
        xdo("mousemove", int(sA[0] + (sB[0] - sA[0]) * i / 6), int(sA[1] + (sB[1] - sA[1]) * i / 6))
        yield 0.12
    xdo("mouseup", 1)
    yield 0.2
    card = bpy.data.collections[COLL].objects[0] if n_cards() else None
    d0 = card.reflection_painter.distance if card else None
    w0 = card.data.size if card else None
    xdo("click", 4)
    yield 0.15
    xdo("click", 4)
    yield 0.15
    xdo("keydown", "shift")
    xdo("click", 4)
    xdo("keyup", "shift")
    yield 0.3
    h.grab("rp_modal_hint", h.area_rect(h.view3d()), scale=1)
    xdo("key", "Return")
    yield 0.4
    after = snap_rp()
    pt = card_region_px(card) if card else None
    mcU = mirror_check(sc, card, "CAN", 1.0) if card else {"hit": False}
    rec("RP15_modal_click_drag_places_and_slides",
        r == {'RUNNING_MODAL'} and during["modal_sessions"] == 1 and during["draw_handlers"] == 2 and n_cards() == 1
        and first_point is not None and (first_point - coA).length < 2.0 and pt is not None
        and (pt - coB).length < 2.0 and mcU["hit"] and after["modal_sessions"] == 0 and after["draw_handlers"] == 0,
        result=list(r), first_px=list(first_point) if first_point else None, want_first=list(coA),
        final_px=list(pt) if pt else None, want_final=list(coB), mirror=mcU, during=during, after=after)
    rec("RP16_modal_wheel_distance_and_width",
        card is not None and abs(card.reflection_painter.distance - d0 * 1.21) < 1e-4 * d0 and abs(card.data.size - w0 * 1.1) < 1e-4 * w0,
        distance=[d0, card.reflection_painter.distance if card else None], width=[w0, card.data.size if card else None])
    # undo / redo of the whole paint
    with bpy.context.temp_override(**L.win_ctx()):
        bpy.ops.ed.undo()
    yield 0.4
    undone = n_cards()
    with bpy.context.temp_override(**L.win_ctx()):
        bpy.ops.ed.redo()
    yield 0.4
    redone = n_cards()
    rec("RP17_undo_redo", undone == 0 and redone == 1, after_undo=undone, after_redo=redone)
    sc = bpy.context.scene
    card = bpy.data.collections[COLL].objects[0]
    # Esc cancels: no new card
    invoke_paint()
    yield 0.3
    xdo("mousemove", *sA)
    yield 0.1
    xdo("click", 1)
    yield 0.3
    mid = n_cards()
    xdo("key", "Escape")
    yield 0.3
    rec("RP18_esc_cancels_new_card", mid == 2 and n_cards() == 1 and rp("operators").session_count() == 0,
        during=mid, after=n_cards())
    # re-edit: drag the existing card back to A; Esc restores, Enter keeps
    rp("cards").set_active(bpy.context, card)
    loc0 = card.location.copy()
    invoke_paint(edit=True)
    yield 0.3
    xdo("mousemove", *sA)
    yield 0.1
    xdo("click", 1)
    yield 0.3
    moved = (card.location - loc0).length > 1e-3
    xdo("key", "Escape")
    yield 0.3
    restored = (card.location - loc0).length < 1e-6
    invoke_paint(edit=True)
    yield 0.3
    xdo("mousemove", *sA)
    yield 0.1
    xdo("click", 1)
    yield 0.3
    xdo("key", "Return")
    yield 0.3
    kept = card_region_px(card)
    rec("RP19_reedit_existing_card", moved and restored and (kept - coA).length < 2.0 and n_cards() == 1,
        moved=moved, esc_restored=restored, final_px=list(kept), want=list(coA))
    # panel screenshot with a few cards (all sub-panels open, other tools hidden)
    place_at(sc, click_uv(sc, surface_point("CAN", 1.0, 30, 0.05)), "GRADIENT")
    place_at(sc, click_uv(sc, surface_point("CAN", 1.0, -5, 0.09)), "ROUND")
    rp("cards").set_active(bpy.context, bpy.data.collections[COLL].objects[-2])
    yield from shot_panel("panel")
    # solo, hide, delete
    cs = rp("cards").cards_in(bpy.context)
    rp("cards").set_active(bpy.context, cs[0])
    with bpy.context.temp_override(**L.win_ctx()):
        bpy.ops.reflection_painter.solo()
    solo = [c.hide_render for c in cs]
    with bpy.context.temp_override(**L.win_ctx()):
        bpy.ops.reflection_painter.solo()
    unsolo = [c.hide_render for c in cs]
    names_before = {c.name for c in cs}
    lights_before = len(bpy.data.lights)
    with bpy.context.temp_override(**L.win_ctx()):
        bpy.ops.reflection_painter.delete()
    cs2 = rp("cards").cards_in(bpy.context)
    rec("RP20_solo_hide_delete",
        solo == [False, True, True] and unsolo == [False, False, False] and len(cs2) == 2
        and len(bpy.data.lights) == lights_before - 1,
        solo=solo, unsolo=unsolo, cards_after_delete=[c.name for c in cs2], before=sorted(names_before))

    # ---------------------------------------------------------- non-Cycles note
    engines = [e.identifier for e in sc.render.bl_rna.properties["engine"].enum_items]
    sc.render.engine = next(e for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "BLENDER_WORKBENCH") if e in engines)
    notes = rp("ui").notes(bpy.context)
    yield from shot_panel("panel_eevee_note")
    rec("RP21_non_cycles_note", [k for k, _ in notes] == ["engine"] and "Cycles" in notes[0][1]
        and snap_rp()["classes_registered"] == len(addon_classes()), engine=sc.render.engine, notes=notes)
    sc.render.engine = 'CYCLES'
    with bpy.context.temp_override(**L.win_ctx()):
        bpy.ops.view3d.view_camera()  # leave camera view for the next shots
    yield 0.3
    yield from shot_panel("panel_cycles")

    # ---------------------------------------------------------- disable mid-session
    cam_view_setup()
    yield 0.5
    n0 = n_cards()
    invoke_paint()
    yield 0.3
    xdo("mousemove", *sB)
    yield 0.1
    xdo("click", 1)
    yield 0.3
    during = snap_rp()
    toggle(False)
    yield 0.3
    off = snap_rp()
    for fx in (0.4, 0.6):  # keep using the viewport: no stale modal, no errors
        x, y = L.viewport_point(fx, 0.5)
        xdo("mousemove", x, y)
        yield 0.1
        xdo("click", 1)
        yield 0.2
    xdo("key", "Escape")
    yield 0.3
    raw_kept = [o.name for o in bpy.data.collections[COLL].objects]
    toggle(True)
    yield 0.3
    back = snap_rp()
    cs3 = rp("cards").cards_in(bpy.context)
    rec("RP22_disable_mid_session_cleans_up",
        during["modal_sessions"] == 1 and during["draw_handlers"] == 2 and n0 + 1 == len(raw_kept)
        and not off["enabled"] and off["modal_sessions"] == 0 and off["draw_handlers"] == 0
        and off["classes_registered"] == 0 and not off["object_prop"] and not off["scene_prop"]
        and not off["main_panel"] and not off["ops"]
        and back["classes_registered"] == back["classes_total"] and back["object_prop"] and back["prefs"]
        and back["modal_sessions"] == 0 and len(cs3) == len(raw_kept),
        during=during, off=off, restored=back, cards_kept=raw_kept)
    # preferences: a non-default value is used for new cards, and is saved for the persist phase
    st = rp("props").get_settings()
    st.distance_factor = 2.0
    sc2, ob2, cam2 = build_scene(1.0, "CAN")
    c2, _, _ = place_at(sc2, click_uv(sc2, surface_point("CAN", 1.0, 0, 0.06)), "STRIP")
    rec("RP23_preferences_apply_to_new_cards", isinstance(st, bpy.types.AddonPreferences)
        and abs(c2.reflection_painter.distance - 0.24) < 1e-6, distance=c2.reflection_painter.distance)
    bpy.ops.wm.save_userpref()
    bpy.ops.wm.read_homefile(use_empty=True)  # drop the test scenes and render results before quitting
    yield 0.5
    s = snap_rp()
    rec("RP24_still_registered_at_end", s["classes_registered"] == s["classes_total"] and s["enabled"], snap=s)


def steps_persist(hmod):
    global h
    h = hmod
    yield 1.0
    st = rp("props").get_settings()
    v = getattr(st, "distance_factor", None)
    rec = h.rec
    rec("RP25_preferences_saved_across_restart", isinstance(st, bpy.types.AddonPreferences) and abs(v - 2.0) < 1e-6,
        distance_factor=v)
    st.distance_factor = 1.5
    bpy.ops.wm.save_userpref()
    yield 0.2


def steps_removed(hmod):
    """After "blender --command extension remove": nothing of the add-on is left."""
    global h
    h = hmod
    yield 1.0
    addons = sorted(bpy.context.preferences.addons.keys())
    leftovers = [n for n in ("REFLECTIONPAINTER_PT_main", "REFLECTIONPAINTER_UL_cards", "REFLECTION_PAINTER_OT_paint")
                 if hasattr(bpy.types, n)]
    import addon_utils
    known = [m.__name__ for m in addon_utils.modules(refresh=True) if m.__name__.endswith("reflection_painter")]
    h.rec("RP27_uninstalled_cleanly", M not in addons and not leftovers and not known
          and bpy.types.Object.bl_rna.properties.get("reflection_painter") is None,
          addons=addons, leftovers=leftovers, known_modules=known)
    yield 0.2


# ===================================================================== side by side with Marks Toolkit 1.2.0
def mtk(sub=""):
    return importlib.import_module(MTK + ("." + sub if sub else ""))


def mtk_rp(sub=""):
    return mtk("tools.reflection_painter" + ("." + sub if sub else ""))


def steps_coexist(hmod):
    global h, RP_OUT
    h = hmod
    rec = h.rec
    RP_OUT = os.environ.get("RP_RENDERS") or os.path.join(os.path.dirname(h.OUT), "renders")
    os.makedirs(RP_OUT, exist_ok=True)
    yield 2.0
    addons = sorted(k for k in bpy.context.preferences.addons.keys() if k.startswith("bl_ext."))
    fw = mtk("framework")
    recs = {r.folder: r.status for r in fw.RECORDS}
    s = snap_rp()
    tk_main = getattr(bpy.types, "MTK_RP_PT_main", None)
    sa_main = getattr(bpy.types, "REFLECTIONPAINTER_PT_main", None)
    rec("CX1_both_enabled_no_clash",
        addons == [MTK, M] and recs.get("reflection_painter") == "ok" and all(v == "ok" for v in recs.values())
        and not fw._ERROR_PANELS and s["classes_registered"] == s["classes_total"] and s["prefs"]
        and tk_main is not None and sa_main is not None and tk_main.bl_category == "Marks Toolkit"
        and sa_main.bl_category == "Reflection Painter"
        and hasattr(bpy.types, "MTK_RP_OT_paint") and hasattr(bpy.types, "REFLECTION_PAINTER_OT_paint")
        and bpy.types.Object.bl_rna.properties.get("mtk_rp") is not None
        and bpy.types.Object.bl_rna.properties.get("reflection_painter") is not None,
        addons=addons, toolkit_tools=recs, error_panels=list(fw._ERROR_PANELS), standalone=s,
        toolkit_version=getattr(mtk("updater"), "installed_version", lambda: None)())

    # both place cards in the same scene, each in its own collection, each list shows only its own
    sc, ob, cam = build_scene(1.0, "CAN")
    uvA = click_uv(sc, surface_point("CAN", 1.0, -20, 0.07))
    uvB = click_uv(sc, surface_point("CAN", 1.0, 22, 0.055))
    a, _, _ = place_at(sc, uvA, "SQUARE")
    o, d = mtk_rp("cards").camera_ray(sc, *uvB)
    b, _, _ = mtk_rp("operators").pick_and_place(bpy.context, o, d, None, "STRIP")
    bpy.context.view_layer.update()
    mc = mirror_check(sc, a, "CAN", 1.0, uvA)
    own_a = [c.name for c in rp("cards").cards_in(bpy.context)]
    own_b = [c.name for c in mtk_rp("cards").cards_in(bpy.context)]
    rec("CX2_cards_kept_apart",
        a.users_collection[0].name == COLL and b.users_collection[0].name == "Reflection Cards"
        and a.reflection_painter.is_card and not a.mtk_rp.is_card and b.mtk_rp.is_card
        and not b.reflection_painter.is_card and own_a == [a.name] and own_b == [b.name] and mc["hit"]
        and a.visible_camera is False,
        standalone=own_a, toolkit=own_b, mirror=mc, standalone_coll=a.users_collection[0].name,
        toolkit_coll=b.users_collection[0].name)
    lum = render_lum(sc, "coexist_both")
    yield 0.1

    # the standalone's real modal in the UI with the toolkit present
    sc, ob, cam = build_scene(1.0, "CAN")
    h.selected_only([ob])
    yield 0.3
    cam_view_setup()
    yield 0.8
    A = surface_point("CAN", 1.0, -20, 0.07)
    coA, sA = region_px(A)
    r = invoke_paint()
    yield 0.4
    xdo("mousemove", *sA)
    yield 0.2
    xdo("click", 1)
    yield 0.3
    h.grab("coexist_modal_hint", h.area_rect(h.view3d()), scale=1)
    xdo("key", "space")
    yield 0.4
    card = bpy.data.collections[COLL].objects[0] if n_cards() else None
    pt = card_region_px(card) if card else None
    rec("CX3_standalone_modal_works_alongside", r == {'RUNNING_MODAL'} and n_cards() == 1 and pt is not None
        and (pt - coA).length < 2.0 and rp("operators").session_count() == 0
        and mtk_rp("operators").session_count() == 0,
        result=list(r), final_px=list(pt) if pt else None, want=list(coA))
    yield from shot_panel("coexist_standalone_tab")
    yield from h.open_tab("Marks Toolkit")
    yield 0.6
    h.grab("coexist_toolkit_tab", h.sidebar_rect())
    # disabling the standalone leaves the toolkit's tool alone; re-enable works
    toggle(False)
    yield 0.3
    tk_ok = getattr(bpy.types, "MTK_RP_PT_main", None) is not None and hasattr(bpy.types, "MTK_RP_OT_paint") \
        and bpy.types.Object.bl_rna.properties.get("mtk_rp") is not None
    sa_gone = not hasattr(bpy.types, "REFLECTIONPAINTER_PT_main") \
        and bpy.types.Object.bl_rna.properties.get("reflection_painter") is None
    sc2, ob2, cam2 = build_scene(1.0, "CAN")
    o, d = mtk_rp("cards").camera_ray(sc2, *click_uv(sc2, surface_point("CAN", 1.0, 10, 0.06)))
    c3, _, _ = mtk_rp("operators").pick_and_place(bpy.context, o, d, None, "ROUND")
    toggle(True)
    yield 0.3
    s2 = snap_rp()
    recs2 = {r.folder: r.status for r in fw.RECORDS}
    rec("CX4_disable_standalone_keeps_toolkit", tk_ok and sa_gone and c3.mtk_rp.is_card
        and s2["classes_registered"] == s2["classes_total"] and all(v == "ok" for v in recs2.values())
        and not fw._ERROR_PANELS, toolkit_ok=tk_ok, standalone_gone=sa_gone, after_reenable=s2, toolkit=recs2)
    bpy.ops.wm.read_homefile(use_empty=True)
    yield 0.5
