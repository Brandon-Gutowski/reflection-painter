"""Reflection Painter data: the add-on preferences (defaults for new cards), the per-scene
paint state (Scene.reflection_painter), and the per-card data stored on each card's light
object (Object.reflection_painter)."""

from types import SimpleNamespace

import bpy

from . import rp_math

# The add-on package ("bl_ext.<repo>.reflection_painter" when installed as an extension);
# AddonPreferences are looked up by it.
ADDON_ID = __package__
COLLECTION = "Reflection Painter Cards"
_DEFAULTS = dict(distance_factor=1.5, size_factor=1.0, brightness=10.0, show_hint=True, align_long_axis=True)


class REFLECTIONPAINTER_Preferences(bpy.types.AddonPreferences):
    """Defaults for new cards, saved with Blender's preferences."""
    bl_idname = ADDON_ID

    distance_factor: bpy.props.FloatProperty(
        name="Card Distance", default=_DEFAULTS["distance_factor"], min=0.1, max=20.0, soft_max=5.0,
        description="How far new cards sit from the surface, as a multiple of the product's size")
    size_factor: bpy.props.FloatProperty(
        name="Card Size", default=_DEFAULTS["size_factor"], min=0.05, max=10.0, soft_max=3.0,
        description="Scale for new cards' width and length (1 = the shape's default for the product's size)")
    brightness: bpy.props.FloatProperty(
        name="Card Brightness", default=_DEFAULTS["brightness"], min=0.01, max=10000.0, soft_max=100.0,
        description="How bright new cards look in reflections. Power is set from this and the card's "
                    "area, so cards look the same in metre, centimetre and millimetre scenes")
    align_long_axis: bpy.props.BoolProperty(
        name="Align to Long Axis", default=_DEFAULTS["align_long_axis"],
        description="Run strips along the product's longest axis (e.g. up a standing bottle). "
                    "Off: along world Z")
    show_hint: bpy.props.BoolProperty(
        name="Show Viewport Hint", default=_DEFAULTS["show_hint"],
        description="Show the key hints in the viewport while painting")


    def draw(self, context):
        draw_settings(self.layout, self)


SETTING_NAMES = ("distance_factor", "size_factor", "brightness", "align_long_axis", "show_hint")


def draw_settings(layout, prefs):
    layout.use_property_split = True
    layout.use_property_decorate = False
    col = layout.column()
    for name in SETTING_NAMES:
        col.prop(prefs, name)


def get_settings(context=None):
    """The add-on preferences, or the defaults if they can't be read (e.g. mid-unregister)."""
    ctx = context if context is not None else bpy.context
    try:
        prefs = ctx.preferences.addons[ADDON_ID].preferences
    except (KeyError, AttributeError):
        prefs = None
    return prefs if prefs is not None else SimpleNamespace(**_DEFAULTS)


def _card_update(attr):
    def _upd(self, context):
        from . import cards
        obj = self.id_data
        if not self.is_card or cards.BUSY:
            return
        try:
            if attr == "distance":
                cards.apply_pose(obj)
            elif attr == "shape":
                cards.apply_shape(obj, self.shape, keep_size=True)
            elif attr == "hidden":
                obj.hide_viewport = obj.hide_render = self.hidden
        except Exception as e:  # never break the property edit
            print("Reflection Painter: couldn't update card %s: %s" % (obj.name, e))
    return _upd


class REFLECTIONPAINTER_CardData(bpy.types.PropertyGroup):
    """Stored on each card (Object.reflection_painter) so it can be re-aimed and re-edited later."""
    is_card: bpy.props.BoolProperty(name="Reflection Card", default=False)
    target: bpy.props.PointerProperty(name="Product", type=bpy.types.Object,
                                      description="The object the highlight is painted on")
    point: bpy.props.FloatVectorProperty(name="Surface Point", size=3, subtype='XYZ',
                                         description="Highlight point, in the product's local space")
    normal: bpy.props.FloatVectorProperty(name="Surface Normal", size=3, subtype='XYZ', default=(0.0, 0.0, 1.0),
                                          description="Smooth surface normal at the point, in the product's local space")
    direction: bpy.props.FloatVectorProperty(name="Reflection Direction", size=3, subtype='XYZ', default=(0.0, 0.0, 1.0),
                                             description="World-space mirror direction from the point to the card")
    distance: bpy.props.FloatProperty(name="Distance", subtype='DISTANCE', unit='LENGTH', default=1.0, min=1e-6,
                                      description="How far the card sits from the highlight point",
                                      update=_card_update("distance"))
    shape: bpy.props.EnumProperty(name="Shape", items=rp_math.shape_items(), default="STRIP",
                                  update=_card_update("shape"))
    hidden: bpy.props.BoolProperty(name="Hide", default=False, description="Hide this card in the viewport and render",
                                   update=_card_update("hidden"))


def _select_active(self, context):
    from . import cards
    obj = cards.active_card(context, self)
    if obj is None:
        return
    try:
        for o in context.view_layer.objects:
            if o.select_get() and o != obj:
                o.select_set(False)
        if obj.name in context.view_layer.objects and not obj.hide_viewport:
            obj.select_set(True)
            context.view_layer.objects.active = obj
    except Exception:
        pass


class REFLECTIONPAINTER_SceneData(bpy.types.PropertyGroup):
    paint_shape: bpy.props.EnumProperty(name="Shape", items=rp_math.shape_items(), default="STRIP",
                                        description="Card shape for the next highlight you paint")
    active_index: bpy.props.IntProperty(name="Active Card", default=0, min=0, update=_select_active)
