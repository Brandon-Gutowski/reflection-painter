"""Static tests for Reflection Painter 1.0.0 (standalone extension): the reflection maths
(pure Python, loaded by path so no Blender is needed), the shape presets and unit scaling, and
the add-on's structure read from source with ast (the add-on imports bpy/mathutils/gpu/blf)."""

import ast
import importlib.util
import math
import os
import random
import re

import pytest

from helpers import ADDON, classes_in, sources

D = ADDON


def _load_math():
    spec = importlib.util.spec_from_file_location("rp_math_under_test", os.path.join(D, "rp_math.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


RM = _load_math()


def close(a, b, tol=1e-9):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


# ------------------------------------------------------------------ reflection maths
def test_reflect_head_on_comes_straight_back():
    # camera looks along +Y at a wall facing -Y: the highlight card sits right behind the camera ray
    assert close(RM.reflect((0, 1, 0), (0, -1, 0)), (0, -1, 0))


def test_reflect_45_degrees():
    v = RM.normalize((1, 0, -1))      # looking down and to the right onto a floor
    r = RM.reflect(v, (0, 0, 2))      # unnormalised normal is normalised first
    assert close(r, RM.normalize((1, 0, 1)))


def test_card_pose_known_case():
    """Camera at the origin looking along +Y at a can's surface point P=(0, 1, 0) whose normal
    is turned 30 degrees towards +X. The mirror angle is 2*30 = 60 degrees off the view ray."""
    a = math.radians(30)
    p = (0.0, 1.0, 0.0)
    n = (math.sin(a), -math.cos(a), 0.0)
    v = RM.view_direction((0, 0, 0), p)
    pose = RM.card_pose(p, n, v, 2.0)
    r = pose["direction"]
    # R = V - 2(V.N)N with V=(0,1,0), V.N = -cos30
    want_r = (2 * math.cos(a) * math.sin(a), 1 - 2 * math.cos(a) ** 2, 0.0)  # (sin60, -cos60, 0)
    assert close(r, want_r, 1e-12)
    assert close(r, (math.sin(math.radians(60)), -0.5, 0.0), 1e-12)
    assert close(pose["location"], (2 * math.sin(math.radians(60)), 1 - 1.0, 0.0), 1e-12)
    x, y, z = pose["columns"]
    assert close(z, r)                       # light +Z = R, so it emits (-Z) back at P
    assert close(y, (0, 0, 1))               # strip length runs up the can
    assert close(x, RM.cross(y, z))          # right-handed
    # angle of incidence equals angle of reflection
    assert abs(-RM.dot(v, n) - RM.dot(r, n)) < 1e-12


def test_card_faces_the_point_and_mirror_ray_hits_its_centre():
    p, n = (0.3, -0.2, 1.1), RM.normalize((0.2, -1.0, 0.3))
    cam = (0.0, -5.0, 1.0)
    v = RM.view_direction(cam, p)
    pose = RM.card_pose(p, n, v, 1.5, up=(0, 0, 1))
    hit, (u, w) = RM.mirror_hits_card(p, pose["direction"], pose["location"], pose["columns"], 0.2, 0.8, "RECTANGLE")
    assert hit and abs(u) < 1e-9 and abs(w) < 1e-9
    to_p = RM.normalize(RM.sub(p, pose["location"]))
    assert close(to_p, RM.scale(pose["columns"][2], -1), 1e-12)


def test_random_poses_obey_the_mirror_law():
    rnd = random.Random(7)
    for _ in range(500):
        p = tuple(rnd.uniform(-1, 1) for _ in range(3))
        cam = (rnd.uniform(-3, 3), rnd.uniform(-9, -4), rnd.uniform(-3, 3))
        v = RM.view_direction(cam, p)
        n = RM.normalize((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-1, 1)))
        if RM.dot(v, n) > -0.05:
            n = RM.scale(n, -1)
            if RM.dot(v, n) > -0.05:
                continue
        d = rnd.uniform(0.01, 100)
        pose = RM.card_pose(p, n, v, d, up=RM.normalize((rnd.uniform(-1, 1), 0.3, 1)))
        r = pose["direction"]
        assert abs(RM.length(r) - 1) < 1e-9
        assert abs(RM.dot(r, n) + RM.dot(v, n)) < 1e-9                       # equal angles
        assert RM.length(RM.cross(RM.cross(v, n), RM.cross(r, n))) < 1e-9    # same plane as V and N
        assert abs(RM.length(RM.sub(pose["location"], p)) - d) < 1e-9 * max(1, d)
        x, y, z = pose["columns"]
        for a in (x, y, z):
            assert abs(RM.length(a) - 1) < 1e-9
        assert abs(RM.dot(x, y)) < 1e-9 and abs(RM.dot(y, z)) < 1e-9 and abs(RM.dot(x, z)) < 1e-9
        assert close(RM.cross(x, y), z, 1e-9)


def test_back_face_is_refused_with_a_clear_message():
    with pytest.raises(RM.PlacementError, match="faces away"):
        RM.card_pose((0, 0, 0), (0, 1, 0), (0, 1, 0), 1.0)


def test_zero_distance_is_refused():
    with pytest.raises(RM.PlacementError):
        RM.card_pose((0, 0, 0), (0, -1, 0), (0, 1, 0), 0.0)


def test_orthographic_camera_uses_its_forward_axis():
    assert close(RM.view_direction((9, 9, 9), (0, 0, 0), (0, 0, -2), ortho=True), (0, 0, -1))
    with pytest.raises(ValueError):
        RM.view_direction((0, 0, 0), (1, 0, 0), None, ortho=True)


def test_basis_falls_back_when_card_points_along_up():
    x, y, z = RM.basis_from_z((0, 0, 1), (0, 0, 1))
    assert close(z, (0, 0, 1)) and abs(RM.dot(y, z)) < 1e-12 and close(RM.cross(x, y), z)


def test_rows_from_columns_transposes():
    cols = ((1, 2, 3), (4, 5, 6), (7, 8, 9))
    assert RM.rows_from_columns(cols) == ((1, 4, 7), (2, 5, 8), (3, 6, 9))


@pytest.mark.parametrize("shape,u,v,inside", [
    ("RECTANGLE", 0.09, 0.39, True), ("RECTANGLE", 0.11, 0.0, False), ("RECTANGLE", 0.0, 0.41, False),
    ("ELLIPSE", 0.09, 0.0, True), ("ELLIPSE", 0.08, 0.3, False), ("DISK", 0.0, 0.39, True)])
def test_mirror_hits_card_respects_shape(shape, u, v, inside):
    cols = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    hit, uv = RM.mirror_hits_card((u, v, -1), (0, 0, 1), (0, 0, 0), cols, 0.2, 0.8, shape)
    assert hit is inside and close(uv, (u, v), 1e-12)


def test_mirror_ray_pointing_away_misses():
    cols = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    assert RM.mirror_hits_card((0, 0, -1), (0, 0, -1), (0, 0, 0), cols, 1, 1, "SQUARE") == (False, None)


# ------------------------------------------------------------------ sizes and units
def test_reference_size_is_the_largest_dimension():
    assert RM.reference_size((0.066, 0.066, 0.12)) == 0.12


@pytest.mark.parametrize("scale_length,want", [(1.0, 0.15), (0.01, 15.0), (0.001, 150.0), (0.0, 0.15)])
def test_reference_size_fallback_is_15cm_in_scene_units(scale_length, want):
    assert abs(RM.reference_size((0, 0, 0), scale_length) - want) < 1e-9


def test_long_axis():
    assert RM.long_axis((0.066, 0.066, 0.12)) == 2
    assert RM.long_axis((0.3, 0.05, 0.1)) == 0
    assert RM.long_axis((0.1, 0.1, 0.1)) == 2


@pytest.mark.parametrize("k", [100.0, 1000.0])
def test_defaults_scale_with_object_size(k):
    """A can modelled in cm (x100) or mm (x1000) gets the same card, scaled: sizes and distance
    by k, power by k^2 (Cycles doesn't apply the unit scale, so same radiance = same look)."""
    for shape in RM.SHAPES:
        a = RM.card_defaults(shape, 0.12)
        b = RM.card_defaults(shape, 0.12 * k)
        assert abs(b["size"] / a["size"] - k) < 1e-9 * k and abs(b["size_y"] / a["size_y"] - k) < 1e-9 * k
        assert abs(b["energy"] / a["energy"] - k * k) < 1e-6 * k * k
        assert a["spread"] == b["spread"] and a["light_shape"] == b["light_shape"]
    assert abs(RM.default_distance(0.12 * k) / RM.default_distance(0.12) - k) < 1e-9 * k


def test_power_keeps_card_brightness_constant():
    for shape in RM.SHAPES:
        d = RM.card_defaults(shape, 0.12, brightness=10.0)
        area = RM.card_area(d["light_shape"], d["size"], d["size_y"])
        assert abs(d["energy"] / (math.pi * area) - 10.0) < 1e-9


def test_settings_scale_new_cards():
    a = RM.card_defaults("STRIP", 0.12)
    b = RM.card_defaults("STRIP", 0.12, size_factor=2.0, brightness=20.0)
    assert abs(b["size"] / a["size"] - 2) < 1e-12 and abs(b["energy"] / a["energy"] - 8) < 1e-9
    assert abs(RM.default_distance(0.12, 2.0) - 0.24) < 1e-12


# ------------------------------------------------------------------ shapes
def test_four_shapes_in_panel_order():
    assert RM.SHAPE_ORDER == ("STRIP", "SQUARE", "ROUND", "GRADIENT")
    assert set(RM.SHAPES) == set(RM.SHAPE_ORDER)
    items = RM.shape_items()
    assert [i[0] for i in items] == list(RM.SHAPE_ORDER) and [i[4] for i in items] == [0, 1, 2, 3]


@pytest.mark.parametrize("shape,light_shape,gradient", [
    ("STRIP", "RECTANGLE", False), ("SQUARE", "SQUARE", False), ("ROUND", "DISK", False), ("GRADIENT", "RECTANGLE", True)])
def test_shape_maps_to_area_light(shape, light_shape, gradient):
    d = RM.card_defaults(shape, 0.12)
    assert d["light_shape"] == light_shape and d["gradient"] is gradient


def test_strips_are_tall_and_thin():
    for shape in ("STRIP", "GRADIENT"):
        d = RM.card_defaults(shape, 0.12)
        assert d["size_y"] >= 4 * d["size"]
    for shape in ("SQUARE", "ROUND"):
        d = RM.card_defaults(shape, 0.12)
        assert d["size_y"] == d["size"]


def test_shape_icons_exist_in_blender_42():
    banned = ("DOWNLOAD",)
    for spec in RM.SHAPES.values():
        assert spec["icon"] not in banned and not spec["icon"].startswith("STATUS_")
        assert 0 < math.degrees(math.radians(spec["spread"])) <= 180


def test_card_area():
    assert RM.card_area("SQUARE", 2, 99) == 4
    assert abs(RM.card_area("DISK", 2, 99) - math.pi) < 1e-12
    assert abs(RM.card_area("ELLIPSE", 2, 4) - 2 * math.pi) < 1e-12
    assert RM.card_area("RECTANGLE", 2, 3) == 6


# ------------------------------------------------------------------ preferences (read from source)
def _prefs_props():
    tree = ast.parse(sources()["props.py"])
    defaults = None
    props = {}
    bases = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "_DEFAULTS":
            defaults = eval(ast.unparse(node.value), {"dict": dict})  # dict(a=1, ...) literal
        if isinstance(node, ast.ClassDef) and node.name == "REFLECTIONPAINTER_Preferences":
            bases = [ast.unparse(b) for b in node.bases]
            for st in node.body:
                if isinstance(st, ast.AnnAssign):
                    call = st.annotation
                    kw = {k.arg: ast.unparse(k.value) for k in call.keywords}
                    props[st.target.id] = (ast.unparse(call.func).split(".")[-1], kw)
    return defaults, props, bases


def test_preferences_fields_and_defaults():
    defaults, props, bases = _prefs_props()
    assert bases == ["bpy.types.AddonPreferences"]
    assert set(props) == set(defaults) == {"distance_factor", "size_factor", "brightness", "align_long_axis", "show_hint"}
    for name, (kind, kw) in props.items():
        assert kw["default"] in ('_DEFAULTS[%r]' % name, '_DEFAULTS["%s"]' % name)
        assert "description" in kw and "name" in kw
    assert defaults["distance_factor"] == 1.5 and defaults["size_factor"] == 1.0
    assert props["distance_factor"][0] == "FloatProperty" and props["show_hint"][0] == "BoolProperty"


def test_preferences_keyed_by_package_with_fallback():
    p = sources()["props.py"]
    assert "ADDON_ID = __package__" in p and "bl_idname = ADDON_ID" in p
    assert "preferences.addons[ADDON_ID].preferences" in p and "SimpleNamespace(**_DEFAULTS)" in p


# ------------------------------------------------------------------ standalone structure and IDs
def _classes():
    panels, ops, other = {}, {}, {}
    for f, src in sources().items():
        for name, (bases, attrs) in classes_in(src).items():
            if any(b.endswith("Panel") for b in bases):
                panels[name] = attrs
            elif any(b.endswith("Operator") for b in bases):
                ops[name] = attrs
            elif any(b.startswith("bpy.types.") for b in bases):
                other[name] = attrs
    return panels, ops, other


def test_no_toolkit_dependency():
    for f, src in sources().items():
        assert "toolkit_api" not in src and "marks_toolkit" not in src, f
        assert "Marks Toolkit" not in src, f
        assert "from ..." not in src and "from .. " not in src, f  # no imports above the package
        assert "mtk_rp" not in src and "MTK_RP" not in src, f


def test_own_sidebar_tab_and_panels():
    panels, _, _ = _classes()
    tops = [n for n, a in panels.items() if not a.get("bl_parent_id")]
    assert tops == ["REFLECTIONPAINTER_PT_main"]
    ui = sources()["ui.py"]
    assert 'CATEGORY = "Reflection Painter"' in ui
    main = panels["REFLECTIONPAINTER_PT_main"]
    assert main["bl_space_type"] == "VIEW_3D" and main["bl_region_type"] == "UI"
    subs = {n: a for n, a in panels.items() if a.get("bl_parent_id")}
    assert set(subs) == {"REFLECTIONPAINTER_PT_controls", "REFLECTIONPAINTER_PT_settings"}
    for n, a in subs.items():
        assert a["bl_parent_id"] == "REFLECTIONPAINTER_PT_main" and a["bl_idname"] == n
        assert a["bl_space_type"] == "VIEW_3D" and a["bl_region_type"] == "UI"
        assert "DEFAULT_CLOSED" in a["bl_options"]
    for n, a in panels.items():
        assert a.get("bl_idname", n) == n and n.startswith("REFLECTIONPAINTER_PT_")


def test_operator_ids_use_the_standalone_prefix():
    _, ops, _ = _classes()
    assert set(a["bl_idname"] for a in ops.values()) == {
        "reflection_painter.paint", "reflection_painter.delete", "reflection_painter.solo",
        "reflection_painter.reaim_all", "reflection_painter.use_cycles"}
    assert all(n.startswith("REFLECTIONPAINTER_OT_") for n in ops)
    # every operator the UI calls exists
    called = set(re.findall(r'operator\("([a-z_]+\.[a-z_]+)"', "\n".join(sources().values())))
    assert called <= set(a["bl_idname"] for a in ops.values())


def test_every_registered_class_is_prefixed():
    _, _, other = _classes()
    for n in other:
        assert n.startswith("REFLECTIONPAINTER_"), n
    assert other["REFLECTIONPAINTER_UL_cards"]["bl_idname"] == "REFLECTIONPAINTER_UL_cards"


def test_data_names_are_standalone():
    srcs = sources()
    assert 'COLLECTION = "Reflection Painter Cards"' in srcs["props.py"]
    assert 'GRADIENT_NODE = "Reflection Painter Gradient"' in srcs["cards.py"]
    init = srcs["__init__.py"]
    assert '(bpy.types.Object, "reflection_painter", props.REFLECTIONPAINTER_CardData)' in init
    assert '(bpy.types.Scene, "reflection_painter", props.REFLECTIONPAINTER_SceneData)' in init


def test_register_and_unregister_are_plain_and_symmetric():
    init = sources()["__init__.py"]
    assert "bpy.utils.register_class(cls)" in init and "bpy.utils.unregister_class(cls)" in init
    u = init[init.index("def unregister"):]
    # running paint sessions end before their operator class goes away
    assert u.index("operators.finish_all_sessions()") < u.index("unregister_class")
    assert "delattr(owner, attr)" in u
    assert "bl_info" not in init


def test_cards_hidden_from_camera_explicitly():
    c = sources()["cards.py"]
    body = c[c.index("def new_card"):c.index("def delete_card")]
    assert "obj.visible_camera = False" in body
    assert body.index("obj.visible_camera = False") < body.index("apply_shape(")


def test_no_menus_or_keymaps():
    src = "\n".join(sources().values())
    assert not re.search(r"_MT_\w*\.(append|prepend)\(", src)
    for bad in ("keyconfigs", "addon_show", "bl_info"):
        assert bad not in src, bad


def test_draw_handlers_are_removed_in_finish():
    op = sources()["operators.py"]
    assert op.count("draw_handler_add") == 2 and "draw_handler_remove" in op
    assert "status_text_set(None)" in op and "def finish_all_sessions" in op


def test_non_cycles_note_is_drawn_not_raised():
    ui = sources()["ui.py"]
    assert "render.engine != 'CYCLES'" in ui and "reflection_painter.use_cycles" in ui


# ------------------------------------------------------------------ wording
def test_space_ends_a_session_and_is_listed_everywhere():
    srcs = sources()
    assert "{'RET', 'NUMPAD_ENTER', 'SPACE', 'RIGHTMOUSE'}" in srcs["operators.py"]
    assert "Enter/Space/Right-click: done" in srcs["operators.py"]  # status bar
    assert "Enter / Space / Right-click: done" in srcs["draw.py"]    # viewport hint
    assert "Enter / Space / Right-click: done" in srcs["ui.py"]      # Controls panel
    readme = open(os.path.join(os.path.dirname(D), "README.md"), encoding="utf-8").read()
    assert "Space" in readme and "Right-click" in readme


def test_wheel_is_called_wheel_everywhere():
    texts = dict(sources())
    texts["README.md"] = open(os.path.join(os.path.dirname(D), "README.md"), encoding="utf-8").read()
    for f, s in texts.items():
        assert not re.search(r"\b(scroll|Scroll|mouse wheel|Mouse wheel|MMB scroll|wheel:)", s), f
        assert "RMB" not in s and "LMB" not in s.replace("MOUSE_LMB", ""), f
