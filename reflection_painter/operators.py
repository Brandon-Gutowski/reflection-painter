"""Reflection Painter operators.

reflection_painter.paint is the modal click-to-highlight tool. Running sessions are tracked in _SESSIONS
so the add-on can end them cleanly when it's disabled mid-session (draw handlers removed,
status bar restored, cards kept): Blender drops the modal handler when the operator class is
unregistered, but never calls finish() itself."""

import traceback

import bpy
from mathutils import Vector

from . import cards, draw, rp_math
from .props import get_settings

_SESSIONS = []
PASS_EVENTS = {
    'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM', 'MOUSEROTATE', 'MOUSESMARTZOOM', 'TIMER',
    'TIMER_REPORT', 'TIMERREGION',
}
STATUS = ("Reflection Painter  |  Click/drag: place & slide highlight  |  Wheel: distance  |  "
          "Shift+Wheel: width  |  Shift+Click: another card  |  Enter/Space/Right-click: done  |  Esc: cancel")
WHEEL_STEP = 1.1


def _card_state(obj):
    d, l = obj.reflection_painter, obj.data
    return dict(target=d.target, point=tuple(d.point), normal=tuple(d.normal), direction=tuple(d.direction),
                distance=d.distance, size=l.size, size_y=l.size_y,
                matrix=obj.matrix_world.copy())


def _restore_state(obj, s):
    cards.BUSY = True
    try:
        d, l = obj.reflection_painter, obj.data
        d.target, d.point, d.normal, d.direction, d.distance = (s["target"], s["point"], s["normal"],
                                                                 s["direction"], s["distance"])
        l.size, l.size_y = s["size"], s["size_y"]
        obj.matrix_world = s["matrix"]
    finally:
        cards.BUSY = False


def pick_and_place(context, origin, direction, card=None, shape="STRIP"):
    """Raycast, then create (card=None) or move a card so its reflection lands on the hit.
    Returns (card, pose, hit). Raises rp_math.PlacementError with a message for the artist."""
    cards.camera_info(context.scene)  # no camera: clear error before anything else
    hit = cards.ray_pick(context, origin, direction)
    if hit is None:
        raise rp_math.PlacementError("Nothing under the mouse. Click on the product.")
    if cards.is_card(hit.obj):
        raise rp_math.PlacementError("That's a card. Click on the product.")
    V = cards.view_dir_for(context.scene, hit.location)
    rp_math.facing_normal(tuple(V), tuple(hit.normal))  # refuse back faces before creating anything
    new = card is None
    if new:
        card = cards.new_card(context, shape, hit.obj)
    try:
        pose = cards.place(context, card, hit)
    except Exception:
        if new:
            cards.delete_card(card)
        raise
    return card, pose, hit


class REFLECTIONPAINTER_OT_paint(bpy.types.Operator):
    """Click on the product to place a highlight; drag to slide it. The card is placed where
    the highlight shows up from the scene camera"""
    bl_idname = "reflection_painter.paint"
    bl_label = "Paint Highlight"
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    edit: bpy.props.BoolProperty(name="Edit Active Card", default=False, options={'SKIP_SAVE', 'HIDDEN'})

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D' and context.mode == 'OBJECT'

    def invoke(self, context, event):
        try:
            cards.camera_info(context.scene)
        except rp_math.PlacementError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        self.area = context.area
        self.region = next((r for r in self.area.regions if r.type == 'WINDOW'), None)
        self.rv3d = self.area.spaces.active.region_3d
        if self.region is None or self.rv3d is None:
            return {'CANCELLED'}
        self.region_ptr = self.region.as_pointer()
        self.shape = context.scene.reflection_painter.paint_shape
        self.card = None
        self.created = []
        self.saved = None
        if self.edit:
            card = cards.active_card(context)
            if card is None:
                self.report({'ERROR'}, "Select a card in the list first")
                return {'CANCELLED'}
            self.card = card
            self.saved = _card_state(card)
        self.dragging = False
        self.message = ""
        self.show_hint = get_settings(context).show_hint
        self._handles = [
            bpy.types.SpaceView3D.draw_handler_add(draw.draw_3d, (self,), 'WINDOW', 'POST_VIEW'),
            bpy.types.SpaceView3D.draw_handler_add(draw.draw_2d, (self,), 'WINDOW', 'POST_PIXEL'),
        ]
        self.workspace = context.workspace
        self._finished = False
        context.window_manager.modal_handler_add(self)
        _SESSIONS.append(self)
        context.workspace.status_text_set(STATUS)
        self.area.tag_redraw()
        return {'RUNNING_MODAL'}

    # --- lifecycle -------------------------------------------------------------------
    def finish(self, context):
        if getattr(self, "_finished", True) and not getattr(self, "_handles", None):
            return
        self._finished = True
        if self in _SESSIONS:
            _SESSIONS.remove(self)
        for h in getattr(self, "_handles", []):
            try:
                bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
            except ValueError:
                pass
        self._handles = []
        ws = getattr(self, "workspace", None) or getattr(context, "workspace", None)
        if ws:
            ws.status_text_set(None)
        try:
            self.area.tag_redraw()
        except (ReferenceError, AttributeError):
            pass

    def cancel(self, context):
        self.finish(context)

    def _cancel_changes(self):
        for obj in self.created:
            try:
                cards.delete_card(obj)
            except ReferenceError:
                pass
        self.created = []
        if self.saved is not None and self.card is not None:
            try:
                _restore_state(self.card, self.saved)
            except ReferenceError:
                pass

    def guide_segments(self):
        out = []
        for obj in ([self.card] if self.card is not None else []):
            try:
                p, _ = cards.surface_point(obj)
            except ReferenceError:
                continue
            if p is not None:
                out += [tuple(p), tuple(obj.matrix_world.translation)]
        return out

    # --- events ----------------------------------------------------------------------
    def modal(self, context, event):
        if self._finished:  # ended from outside (add-on disabled)
            return {'CANCELLED'}
        try:
            return self._modal(context, event)
        except Exception:
            traceback.print_exc()
            self.report({'ERROR'}, "Reflection Painter hit an error and stopped (see console)")
            self.finish(context)
            return {'FINISHED'} if self.card is not None else {'CANCELLED'}

    def _mouse(self, event):
        return Vector((event.mouse_x - self.region.x, event.mouse_y - self.region.y))

    def _in_region(self, m):
        return 0 <= m.x < self.region.width and 0 <= m.y < self.region.height

    def _place(self, context, mouse, new_card=False):
        o, d = cards.region_ray(self.region, self.rv3d, mouse)
        card = None if (new_card or self.card is None) else self.card
        try:
            card, pose, hit = pick_and_place(context, o, d, card, self.shape)
        except rp_math.PlacementError as e:
            self.message = str(e)
            return False
        if self.card is None or new_card:
            self.created.append(card)
            self.card = card
            cards.set_active(context, card)
        size = cards.product_size(context, hit.obj)
        self.message = "Hidden from the camera here" if cards.hidden_from_camera(context, hit.location, size) else ""
        return True

    def _modal(self, context, event):
        t, v = event.type, event.value
        if t in PASS_EVENTS or t.startswith('NDOF'):
            return {'PASS_THROUGH'}
        m = self._mouse(event)
        inside = self._in_region(m)
        self.area.tag_redraw()

        if t in {'ESC'} and v == 'PRESS':
            self._cancel_changes()
            self.finish(context)
            return {'CANCELLED'}
        if t in {'RET', 'NUMPAD_ENTER', 'SPACE', 'RIGHTMOUSE'} and v == 'PRESS':
            self.finish(context)
            return {'FINISHED'} if (self.card is not None) else {'CANCELLED'}

        if t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and inside:
            if event.ctrl or self.card is None:
                return {'PASS_THROUGH'}
            f = WHEEL_STEP if t == 'WHEELUPMOUSE' else 1.0 / WHEEL_STEP
            if event.shift:
                self.card.data.size *= f  # width; a strip's length stays
            else:
                self.card.reflection_painter.distance = self.card.reflection_painter.distance * f
            return {'RUNNING_MODAL'}

        if t == 'LEFTMOUSE':
            if v == 'PRESS':
                if not inside:
                    return {'PASS_THROUGH'}
                self.dragging = self._place(context, m, new_card=event.shift and self.card is not None)
                return {'RUNNING_MODAL'}
            if v == 'RELEASE':
                was = self.dragging
                self.dragging = False
                return {'RUNNING_MODAL'} if was or inside else {'PASS_THROUGH'}
        if t in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            if self.dragging and inside:
                self._place(context, m)
                return {'RUNNING_MODAL'}
            return {'PASS_THROUGH'}
        if not inside:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


def finish_all_sessions():
    """End every running paint session (used when the add-on is disabled). Cards placed so
    far are kept."""
    import bpy as _bpy
    for op in list(_SESSIONS):
        try:
            op.finish(_bpy.context)
        except Exception:
            traceback.print_exc()
            if op in _SESSIONS:
                _SESSIONS.remove(op)
    return 0


def session_count():
    return len(_SESSIONS)


def draw_handle_count():
    return sum(len(getattr(op, "_handles", [])) for op in _SESSIONS)


# ---------------------------------------------------------------------- card operators
class _CardOp:
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return cards.active_card(context) is not None


class REFLECTIONPAINTER_OT_delete(_CardOp, bpy.types.Operator):
    """Delete the selected card (its light is removed too)"""
    bl_idname = "reflection_painter.delete"
    bl_label = "Delete Card"

    def execute(self, context):
        try:
            obj = cards.active_card(context)
            name = obj.name
            cards.delete_card(obj)
            sd = context.scene.reflection_painter
            sd.active_index = max(0, min(sd.active_index, len(cards.card_collection(context).objects) - 1))
            self.report({'INFO'}, "Deleted %s" % name)
        except Exception as e:
            self.report({'ERROR'}, "Couldn't delete the card: %s" % e)
            return {'CANCELLED'}
        return {'FINISHED'}


class REFLECTIONPAINTER_OT_solo(_CardOp, bpy.types.Operator):
    """Show only the selected card (click again to show all cards)"""
    bl_idname = "reflection_painter.solo"
    bl_label = "Solo Card"

    def execute(self, context):
        try:
            obj = cards.active_card(context)
            others = [c for c in cards.cards_in(context) if c != obj]
            soloed = not obj.reflection_painter.hidden and all(c.reflection_painter.hidden for c in others) and others
            for c in others:
                c.reflection_painter.hidden = not soloed
            obj.reflection_painter.hidden = False
        except Exception as e:
            self.report({'ERROR'}, "Couldn't solo the card: %s" % e)
            return {'CANCELLED'}
        return {'FINISHED'}


class REFLECTIONPAINTER_OT_reaim_all(bpy.types.Operator):
    """Re-aim every card at its highlight point for the current camera (after moving the camera or product)"""
    bl_idname = "reflection_painter.reaim_all"
    bl_label = "Re-aim All to Camera"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        coll = cards.card_collection(context)
        return coll is not None and len(coll.objects) > 0

    def execute(self, context):
        done, failed = 0, []
        try:
            cards.camera_info(context.scene)
        except rp_math.PlacementError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        for obj in cards.cards_in(context):
            try:
                cards.reaim(context, obj)
                done += 1
            except Exception as e:
                failed.append("%s (%s)" % (obj.name, e))
        if failed:
            self.report({'WARNING'}, "Re-aimed %d card(s); skipped: %s" % (done, "; ".join(failed))[:300])
        else:
            self.report({'INFO'}, "Re-aimed %d card(s)" % done)
        return {'FINISHED'}


class REFLECTIONPAINTER_OT_use_cycles(bpy.types.Operator):
    """Switch this scene's render engine to Cycles"""
    bl_idname = "reflection_painter.use_cycles"
    bl_label = "Use Cycles"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            context.scene.render.engine = 'CYCLES'
        except Exception as e:
            self.report({'ERROR'}, "Couldn't switch to Cycles: %s" % e)
            return {'CANCELLED'}
        return {'FINISHED'}


CLASSES = (REFLECTIONPAINTER_OT_paint, REFLECTIONPAINTER_OT_delete, REFLECTIONPAINTER_OT_solo, REFLECTIONPAINTER_OT_reaim_all,
           REFLECTIONPAINTER_OT_use_cycles)
