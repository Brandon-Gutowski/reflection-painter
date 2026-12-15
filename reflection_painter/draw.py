"""Viewport overlay while painting: a guide line from the highlight point to its card and a
small key hint in the corner of the viewport."""

import blf
import bpy
import gpu
from gpu_extras.batch import batch_for_shader

LINE = (1.0, 0.85, 0.2, 0.9)
POINT = (1.0, 1.0, 1.0, 1.0)
HINT_LINES = (
    "Reflection Painter",
    "Click / drag on the product: place and slide the highlight",
    "Wheel: distance   Shift+Wheel: width   Ctrl+Wheel: zoom view",
    "Shift+Click: another card   Enter / Space / Right-click: done   Esc: cancel",
)


def _is_our_region(op):
    region = bpy.context.region
    return region is not None and region.as_pointer() == op.region_ptr


def draw_3d(op):
    if not _is_our_region(op):
        return
    segs = op.guide_segments()
    if not segs:
        return
    vp = gpu.state.viewport_get()
    sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    batch = batch_for_shader(sh, 'LINES', {"pos": segs})
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    try:
        sh.bind()
        sh.uniform_float("viewportSize", (vp[2], vp[3]))
        sh.uniform_float("lineWidth", 1.5)
        sh.uniform_float("color", LINE)
        batch.draw(sh)
    finally:
        gpu.state.blend_set('NONE')


def draw_2d(op):
    if not _is_our_region(op) or not op.show_hint:
        return
    font = 0
    ui = bpy.context.preferences.view.ui_scale
    size = 12 * ui
    blf.size(font, size)
    x, y = 16 * ui, 16 * ui
    lines = list(HINT_LINES) + ([op.message] if op.message else [])
    for i, line in enumerate(reversed(lines)):
        blf.position(font, x, y + i * size * 1.45, 0)
        alpha = 1.0 if line == HINT_LINES[0] or line == op.message else 0.8
        blf.color(font, 1.0, 1.0, 1.0, alpha)
        blf.enable(font, blf.SHADOW)
        blf.shadow(font, 3, 0.0, 0.0, 0.0, 0.8)
        blf.draw(font, line)
        blf.disable(font, blf.SHADOW)
