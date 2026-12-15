"""Reflection Painter panels: the main panel (shape, Paint Highlight, card list and the
selected card's sliders) plus Controls and Settings sub-panels."""

import textwrap

import bpy

from . import cards, rp_math
from .props import draw_settings, get_settings


def notes(context):
    """Short warnings for the top of the panel: wrong render engine, no camera."""
    out = []
    if context.scene.render.engine != 'CYCLES':
        out.append(("engine", "Reflection Painter is built for Cycles. Other engines won't match."))
    if context.scene.camera is None:
        out.append(("camera", "No active camera. Add one: highlights are placed for it."))
    return out


class REFLECTIONPAINTER_UL_cards(bpy.types.UIList):
    bl_idname = "REFLECTIONPAINTER_UL_cards"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        d = getattr(item, "reflection_painter", None)
        shape = d.shape if d is not None else "STRIP"
        row = layout.row(align=True)
        row.prop(item, "name", text="", emboss=False, icon=rp_math.SHAPES[shape]["icon"])
        if d is not None:
            row.prop(d, "hidden", text="", emboss=False, icon='HIDE_ON' if d.hidden else 'HIDE_OFF')

    def filter_items(self, context, data, propname):
        objs = getattr(data, propname)
        flags = [self.bitflag_filter_item if cards.is_card(o) else 0 for o in objs]
        return flags, []


CATEGORY = "Reflection Painter"


class REFLECTIONPAINTER_PT_main(bpy.types.Panel):
    bl_idname = "REFLECTIONPAINTER_PT_main"
    bl_label = "Reflection Painter"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        for kind, text in notes(context):
            box = layout.box()
            col = box.column(align=True)
            col.alert = kind == "camera"
            for i, line in enumerate(textwrap.wrap(text, 30)):
                col.label(text=line, icon=('INFO' if kind == "engine" else 'ERROR') if i == 0 else 'BLANK1')
            if kind == "engine":
                col.operator("reflection_painter.use_cycles", icon='SHADING_RENDERED')
        sd = context.scene.reflection_painter
        col = layout.column(align=True)
        col.use_property_split = False
        col.label(text="Card Shape")
        grid = col.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        for key in rp_math.SHAPE_ORDER:
            grid.prop_enum(sd, "paint_shape", key, icon=rp_math.SHAPES[key]["icon"])
        row = layout.row()
        row.scale_y = 1.4
        row.operator("reflection_painter.paint", text="Paint Highlight", icon='RESTRICT_SELECT_OFF')

        coll = cards.card_collection(context)
        layout.label(text="Cards")
        if coll is None:
            box = layout.box()
            box.label(text="No cards yet. Click Paint Highlight.", icon='INFO')
            return
        row = layout.row()
        row.template_list("REFLECTIONPAINTER_UL_cards", "", coll, "objects", sd, "active_index", rows=3)
        side = row.column(align=True)
        side.operator("reflection_painter.solo", text="", icon='SOLO_ON')
        side.operator("reflection_painter.delete", text="", icon='X')
        layout.operator("reflection_painter.reaim_all", icon='CON_CAMERASOLVER')

        obj = cards.active_card(context)
        if obj is None:
            return
        light, d = obj.data, obj.reflection_painter
        col = layout.column()
        col.prop(d, "shape")
        col.prop(light, "size", text="Width")
        if light.shape in ('RECTANGLE', 'ELLIPSE'):
            col.prop(light, "size_y", text="Length")
        col.prop(light, "spread", text="Softness")
        col.prop(light, "energy", text="Power")
        col.prop(light, "color", text="Tint")
        col.prop(d, "distance")
        ramp = cards.gradient_ramp(obj) if d.shape == "GRADIENT" else None
        if ramp is not None:
            layout.label(text="Gradient (along the length)")
            layout.template_color_ramp(ramp, "color_ramp", expand=False)
        row = layout.row()
        row.scale_y = 1.2
        op = row.operator("reflection_painter.paint", text="Slide Highlight", icon='ARROW_LEFTRIGHT')
        op.edit = True


class _RPSub:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY
    bl_parent_id = "REFLECTIONPAINTER_PT_main"
    bl_options = {'DEFAULT_CLOSED'}


CONTROLS = (
    ("MOUSE_LMB", "Click product: place highlight"),
    ("BLANK1", "Drag: slide the highlight"),
    ("BLANK1", "Wheel: card distance"),
    ("BLANK1", "Shift+Wheel: card width"),
    ("BLANK1", "Shift+Click: add another card"),
    ("BLANK1", "Enter / Space / Right-click: done"),
    ("BLANK1", "Esc: cancel"),
)


class REFLECTIONPAINTER_PT_controls(_RPSub, bpy.types.Panel):
    bl_idname = "REFLECTIONPAINTER_PT_controls"
    bl_label = "Controls"
    bl_order = 0

    def draw(self, context):
        col = self.layout.column(align=True)
        for icon, line in CONTROLS:
            col.label(text=line, icon=icon)


class REFLECTIONPAINTER_PT_settings(_RPSub, bpy.types.Panel):
    bl_idname = "REFLECTIONPAINTER_PT_settings"
    bl_label = "Settings"
    bl_order = 1

    def draw(self, context):
        s = get_settings(context)
        if not isinstance(s, bpy.types.AddonPreferences):
            self.layout.label(text="Settings are unavailable.", icon='ERROR')
            return
        draw_settings(self.layout, s)


SUB_PANELS = (REFLECTIONPAINTER_PT_controls, REFLECTIONPAINTER_PT_settings)
