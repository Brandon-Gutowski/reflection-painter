"""Reflection Painter: click on a product to place a softbox card exactly where its highlight
shows up from the scene camera, then slide it and change its width and softness. Cycles only.

The card is a real area light (it shows in reflections and also lights the product, but is
hidden from the camera), kept in the "Reflection Painter Cards" collection. Each card stores
its product, surface point, normal, reflection direction and distance on
Object.reflection_painter, so it can be re-edited and re-aimed. Shapes: strip, square, round,
and a gradient strip (a light node ramp along its length).

Disabling the add-on during a paint session ends the session cleanly first; cards are kept.
"""

import bpy

from . import operators, props
from .ui import REFLECTIONPAINTER_PT_main, REFLECTIONPAINTER_UL_cards, SUB_PANELS

CLASSES = (
    props.REFLECTIONPAINTER_Preferences,
    props.REFLECTIONPAINTER_CardData,
    props.REFLECTIONPAINTER_SceneData,
    *operators.CLASSES,
    REFLECTIONPAINTER_UL_cards,
    REFLECTIONPAINTER_PT_main,
    *SUB_PANELS,
)

# (type, attribute, PropertyGroup) added on register, removed on unregister.
PROPS = (
    (bpy.types.Object, "reflection_painter", props.REFLECTIONPAINTER_CardData),
    (bpy.types.Scene, "reflection_painter", props.REFLECTIONPAINTER_SceneData),
)

_registered = []


def register():
    try:
        for cls in CLASSES:
            bpy.utils.register_class(cls)
            _registered.append(cls)
        for owner, attr, group in PROPS:
            setattr(owner, attr, bpy.props.PointerProperty(type=group))
    except Exception:
        unregister()  # leave nothing half-registered
        raise


def unregister():
    # End running paint sessions before their operator class goes away (Blender drops the
    # modal handler on unregister but never calls finish(), so draw handlers would leak).
    operators.finish_all_sessions()
    for owner, attr, _group in reversed(PROPS):
        if attr in owner.bl_rna.properties or hasattr(owner, attr):
            try:
                delattr(owner, attr)
            except AttributeError:
                pass
    while _registered:
        cls = _registered.pop()
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
