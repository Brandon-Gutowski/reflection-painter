"""Live acceptance harness for Reflection Painter, run in the real Blender UI under Xvfb by
tests/run_live.py:

  blender <empty.blend> --python tests/live_harness.py -- <phase> <out_dir> <tag>

Phases: rp (everything with only this add-on installed), persist (preferences saved by rp come
back after a restart), coexist (Marks Toolkit 1.2.0 installed and enabled alongside),
removed (after "blender --command extension remove": nothing left behind).
Results go to <out_dir>/live_<tag>_<phase>.json.
"""

import json
import os
import subprocess
import sys
import time
import traceback

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
PHASE, OUT, TAG = argv[0], argv[1], argv[2]
SHOTS = os.environ.get("RP_SHOTS", os.path.join(OUT, "screenshots"))
os.makedirs(SHOTS, exist_ok=True)
M = "bl_ext.user_default.reflection_painter"
CATEGORY = "Reflection Painter"
RES = {"blender": bpy.app.version_string, "phase": PHASE, "checks": {}, "info": {}, "shots": []}


def rec(name, ok, **info):
    RES["checks"][name] = dict(passed=bool(ok), **info)
    print("CHECK", TAG, PHASE, name, "PASS" if ok else "FAIL", json.dumps(info, default=str)[:600])


def main_window():
    return bpy.context.window_manager.windows[0]


def view3d():
    for a in main_window().screen.areas:
        if a.type == "VIEW_3D":
            return a
    return None


def ui_region(area):
    return next(r for r in area.regions if r.type == "UI")


def redraw_all():
    for w in bpy.context.window_manager.windows:
        with bpy.context.temp_override(window=w):
            bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=1)


def grab(name, rect=None, scale=2):
    """Screenshot the X display (real UI), optionally cropped to a window-relative rect
    (x, y_from_bottom, w, h) of the main window."""
    redraw_all()
    path = os.path.join(SHOTS, "%s_%s.png" % (TAG, name))
    win = main_window()
    crop = ""
    if rect:
        x, y, w, h = rect
        top = win.height - (y + h)
        crop = "im=im.crop((%d,%d,%d,%d)); im=im.resize((im.width*%d, im.height*%d), Image.LANCZOS);" % (
            x, top, x + w, top + h, scale, scale)
    code = "from PIL import Image, ImageGrab; im=ImageGrab.grab(); %s im.save(%r)" % (crop, path)
    r = subprocess.run(["/usr/bin/python3", "-c", code], capture_output=True, text=True)
    if r.returncode:
        print("GRAB FAILED", r.stderr[-300:])
    RES["shots"].append(path)
    return path


def sidebar_rect(extra_w=0):
    r = ui_region(view3d())
    return (r.x - extra_w, r.y, r.width + extra_w, r.height)


def area_rect(a):
    return (a.x, a.y, a.width, a.height)


def xdo(*args):
    subprocess.run(["xdotool"] + [str(a) for a in args])


def click(x, y_top):
    xdo("mousemove", int(x), int(y_top), "click", 1)


def win_ctx():
    a = view3d()
    reg = next(r for r in a.regions if r.type == "WINDOW")
    return dict(window=main_window(), area=a, region=reg)


def selected_only(objs):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[-1] if objs else None


def viewport_point(fx, fy):
    win = main_window()
    reg = win_ctx()["region"]
    return int(reg.x + reg.width * fx), int(win.height - (reg.y + reg.height * fy))


def open_tab(category=CATEGORY):
    """Generator: make category the sidebar's active tab. 5.x allows setting
    Region.active_panel_category; in 4.2 it is read-only, so click the tab like a user."""
    a = view3d()
    a.spaces.active.show_region_ui = True
    yield 0.3
    try:
        ui_region(a).active_panel_category = category
    except Exception as e:
        RES["info"]["active_panel_category_setter"] = str(e)[:80]
    a.tag_redraw()
    yield 0.3
    win = main_window()
    for _ in range(2):
        r = ui_region(view3d())
        if r.active_panel_category == category:
            break
        top = win.height - (r.y + r.height)
        for dy in range(12, 420, 14):
            click(r.x + r.width - 10, top + dy)
            yield 0.25
            if ui_region(view3d()).active_panel_category == category:
                break
    RES["info"]["active_panel_category_" + category] = ui_region(view3d()).active_panel_category
    view3d().tag_redraw()


def wait_for(pred, timeout=20.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pred():
            return True
        yield 0.25
    return pred()


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_rp  # noqa: E402

GEN = getattr(live_rp, "steps_" + PHASE)(sys.modules[__name__])


def tick():
    try:
        return next(GEN)
    except StopIteration:
        pass
    except Exception:
        RES["error"] = traceback.format_exc()
        print("LIVE ERROR", RES["error"])
    out = os.path.join(OUT, "live_%s_%s.json" % (TAG, PHASE))
    with open(out, "w") as fh:
        json.dump(RES, fh, indent=1, default=str)
    print("LIVE DONE", out)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(tick, first_interval=2.0, persistent=True)  # survives read_homefile
