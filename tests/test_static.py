"""Static checks for the extension package: manifest, the built zip, the license, the docs,
and that none of its Blender IDs clash with Marks Toolkit 1.2.0 (read from the toolkit's
release zip when it's available)."""

import ast
import hashlib
import os
import re
import tomllib
import zipfile

import pytest

from helpers import ADDON, ROOT, VERSION, ZIP, classes_in, sources

TOOLKIT_ZIP = os.environ.get("RP_TOOLKIT_ZIP", "/workspace/reflection-painter-work/marks_toolkit-1.2.0.zip")
QUICKSTAGE_LICENSE = "/workspace/quickstage-extension/LICENSE"


def manifest():
    with open(os.path.join(ADDON, "blender_manifest.toml"), "rb") as fh:
        return tomllib.load(fh)


def test_manifest():
    m = manifest()
    assert m["schema_version"] == "1.0.0"
    assert m["id"] == "reflection_painter" and m["name"] == "Reflection Painter"
    assert m["version"] == VERSION == "1.0.0"
    assert m["type"] == "add-on" and m["blender_version_min"] == "4.2.0"
    assert m["license"] == ["SPDX:GPL-3.0-or-later"] and m["maintainer"] == "Brandon Gutowski"
    assert len(m["tagline"]) <= 64 and not m["tagline"].endswith(".")
    assert "permissions" not in m  # no network or file access needed
    assert m["id"] != "marks_toolkit"


def test_package_files():
    assert sorted(os.listdir(ADDON)) == sorted(
        ["__init__.py", "blender_manifest.toml", "cards.py", "draw.py", "operators.py", "props.py",
         "rp_math.py", "ui.py"] + (["__pycache__"] if os.path.isdir(os.path.join(ADDON, "__pycache__")) else []))


def test_license_is_quickstages_gpl3():
    text = open(os.path.join(ROOT, "LICENSE"), encoding="utf-8").read()
    assert text.lstrip().startswith("GNU GENERAL PUBLIC LICENSE") and "Version 3, 29 June 2007" in text
    if os.path.exists(QUICKSTAGE_LICENSE):
        assert open(QUICKSTAGE_LICENSE, "rb").read() == open(os.path.join(ROOT, "LICENSE"), "rb").read()


def test_readme_covers_the_basics():
    r = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
    for want in ("Install from Disk", "Cycles only", "Wheel", "Shift+Wheel", "Enter, Space or Right-click", "Esc",
                 "centimetre and millimetre", "reads higher in cm and mm", "Blender 4.2 and sharp edges",
                 "Reflection Painter Cards", "GPL-3.0-or-later"):
        assert want in r, want


def test_toolkit_notes_list_the_ids():
    n = open(os.path.join(ROOT, "docs", "TOOLKIT_NOTES.md"), encoding="utf-8").read()
    for want in ("reflection_painter", "bl_ext.user_default.reflection_painter", "REFLECTIONPAINTER_PT_main",
                 "Object.reflection_painter", "Scene.reflection_painter", "Reflection Painter Cards",
                 "Reflection Painter Gradient", "standalone_reflection_painter_enabled"):
        assert want in n, want


# ------------------------------------------------------------------ the built zip
@pytest.fixture(scope="module")
def zipped():
    if not os.path.exists(ZIP):
        pytest.skip("release zip not built")
    with zipfile.ZipFile(ZIP) as zf:
        return {i.filename: zf.read(i) for i in zf.infolist()}


def test_zip_has_only_the_addon(zipped):
    assert sorted(zipped) == sorted(["__init__.py", "blender_manifest.toml", "cards.py", "draw.py", "operators.py",
                                     "props.py", "rp_math.py", "ui.py"])


def test_zip_matches_the_source(zipped):
    for name, data in zipped.items():
        assert data == open(os.path.join(ADDON, name), "rb").read(), name


# ------------------------------------------------------------------ no clash with Marks Toolkit 1.2.0
def _ids(srcs):
    """bl_idname values, class names and property names (Object/Scene attrs) used by a source set."""
    ids, classes = set(), set()
    for f, src in srcs.items():
        for name, (bases, attrs) in classes_in(src).items():
            if any(b.startswith("bpy.types.") for b in bases):
                classes.add(name)
                bid = attrs.get("bl_idname")
                # skip non-literal values such as "bl_idname = ADDON_ID" (AddonPreferences use the
                # package name, which differs by construction: ...marks_toolkit vs ...reflection_painter)
                if isinstance(bid, str) and not re.fullmatch(r"[A-Z_]+|__package__", bid):
                    ids.add(bid)
    props = set(re.findall(r"bpy\.types\.(?:Object|Scene)\s*,\s*\"(\w+)\"", "\n".join(srcs.values())))
    props |= set(re.findall(r"r\.prop\(bpy\.types\.(?:Object|Scene),\s*\"(\w+)\"", "\n".join(srcs.values())))
    return ids, classes, props


@pytest.fixture(scope="module")
def toolkit():
    if not os.path.exists(TOOLKIT_ZIP):
        pytest.skip("Marks Toolkit 1.2.0 zip not available")
    with zipfile.ZipFile(TOOLKIT_ZIP) as zf:
        return {n: zf.read(n).decode("utf-8") for n in zf.namelist() if n.endswith(".py")}


def test_toolkit_zip_is_the_84682d5_build():
    if not os.path.exists(TOOLKIT_ZIP):
        pytest.skip("Marks Toolkit 1.2.0 zip not available")
    h = hashlib.sha256(open(TOOLKIT_ZIP, "rb").read()).hexdigest()
    assert h == "9e018384b79e6aff687dc479d6858f91b1b431362e604530992c06bfe0ce9365"


def test_no_blender_id_clash_with_toolkit(toolkit):
    t_ids, t_classes, t_props = _ids(toolkit)
    s_ids, s_classes, s_props = _ids(sources())
    assert "mtk_rp.paint" in t_ids and "mtk_rp" in t_props  # the reader sees the toolkit's names
    assert s_ids and s_classes and s_props == {"reflection_painter"}
    assert not (s_ids & t_ids), s_ids & t_ids
    assert not (s_classes & t_classes), s_classes & t_classes
    assert not (s_props & t_props), s_props & t_props
    # operator categories don't overlap either (bpy.ops.<category>)
    t_cats = {i.split(".")[0] for i in t_ids if "." in i}
    s_cats = {i.split(".")[0] for i in s_ids if "." in i}
    assert s_cats == {"reflection_painter"} and not (s_cats & t_cats)


def test_collection_and_node_names_differ_from_toolkit(toolkit):
    tk = toolkit["tools/reflection_painter/props.py"] + toolkit["tools/reflection_painter/cards.py"]
    assert 'COLLECTION = "Reflection Cards"' in tk and 'GRADIENT_NODE = "MTK_RP Gradient"' in tk
    s = sources()
    assert 'COLLECTION = "Reflection Painter Cards"' in s["props.py"]
    assert 'GRADIENT_NODE = "Reflection Painter Gradient"' in s["cards.py"]
