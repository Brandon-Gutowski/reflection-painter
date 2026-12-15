"""Live acceptance for the standalone Reflection Painter. For each Blender version, install the
built zip into a clean, isolated profile and drive the real UI under Xvfb with
tests/live_harness.py:

  rp       everything, with only this add-on installed (fresh profile)
  persist  a restart: the preferences saved by rp come back
  coexist  a second fresh profile with Marks Toolkit 1.2.0 installed and enabled alongside
  removed  after "blender --command extension remove", nothing is left behind

  python3 tests/run_live.py [--versions 4.2.23 5.2.2] [--work /workspace/reflection-painter-work]
"""

import argparse
import json
import os
import re
import shutil
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BL = "/workspace/tools/blender-%s-linux-x64/blender"
XVFB = ["xvfb-run", "-a", "-s", "-screen 0 1600x900x24"]
WARN = re.compile(r"deprecat|Warning|Traceback|Error|already registered|register_class", re.I)


def sh(cmd, env=None, timeout=600):
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout + r.stderr


def run_phase(v, phase, tag, env, empty_blend, live, logs, timeout=600):
    cmd = XVFB + [BL % v, empty_blend, "--python", os.path.join(HERE, "live_harness.py"), "--", phase, live, tag]
    code, log = sh(cmd, env, timeout=timeout)
    logs[phase] = log
    with open(os.path.join(live, "blender_%s_%s.log" % (tag, phase)), "w") as fh:
        fh.write(log)
    p = os.path.join(live, "live_%s_%s.json" % (tag, phase))
    res = json.load(open(p)) if os.path.exists(p) else {"error": "no result (exit %s)" % code, "checks": {}}
    out = {k: c["passed"] for k, c in res.get("checks", {}).items()}
    if res.get("error"):
        out["error_" + phase] = False
        print(res["error"][-1500:])
    return out


def fresh_profile(work, tag):
    prof = os.path.join(work, "profiles", tag)
    shutil.rmtree(prof, ignore_errors=True)
    os.makedirs(prof)
    return prof


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--versions", nargs="+", default=["4.2.23", "5.2.2"])
    ap.add_argument("--work", default="/workspace/reflection-painter-work")
    ap.add_argument("--zip", default=os.path.join(ROOT, "release", "reflection_painter-1.0.0.zip"))
    ap.add_argument("--toolkit-zip", default="/workspace/reflection-painter-work/marks_toolkit-1.2.0.zip")
    ap.add_argument("--phases", nargs="+", default=["rp", "persist", "coexist", "removed"])
    a = ap.parse_args()
    live = os.path.join(a.work, "live")
    os.makedirs(live, exist_ok=True)
    empty_blend = os.path.join(live, "empty.blend")
    summary = {}
    for v in a.versions:
        vt = v.replace(".", "")[:2]
        checks, logs = {}, {}
        base_env = dict(os.environ, RP_SHOTS=os.path.join(a.work, "screenshots"),
                        RP_RENDERS=os.path.join(a.work, "renders"))
        # ---- this add-on alone
        tag = "b" + vt
        prof = fresh_profile(a.work, tag)
        env = dict(base_env, BLENDER_USER_RESOURCES=prof)
        if not os.path.exists(empty_blend):
            sh([BL % v, "-b", "--factory-startup", "--python-expr",
                "import bpy; bpy.ops.wm.read_homefile(use_empty=True); bpy.ops.wm.save_as_mainfile(filepath=%r)"
                % empty_blend], env)
        code, log = sh([BL % v, "--command", "extension", "install-file", "-r", "user_default", "-e", a.zip], env)
        logs["install"] = log
        checks["R0_install_file_ok"] = code == 0
        for phase in ("rp", "persist"):
            if phase in a.phases:
                checks.update(run_phase(v, phase, tag, env, empty_blend, live, logs))
        if "removed" in a.phases:
            code, log = sh([BL % v, "--command", "extension", "remove", "user_default.reflection_painter"], env)
            logs["remove"] = log
            gone = not os.path.exists(os.path.join(prof, "extensions", "user_default", "reflection_painter"))
            checks["RP26_extension_remove_ok"] = code == 0 and gone
            if code:
                print("remove failed:", log[-800:])
            checks.update(run_phase(v, "removed", tag, env, empty_blend, live, logs))
        # ---- side by side with Marks Toolkit 1.2.0
        if "coexist" in a.phases:
            tag = "x" + vt
            prof = fresh_profile(a.work, tag)
            env = dict(base_env, BLENDER_USER_RESOURCES=prof)
            env.pop("MARKS_TOOLKIT_API_BASE", None)
            code, log = sh([BL % v, "--command", "extension", "install-file", "-r", "user_default", "-e", a.zip], env)
            code2, log2 = sh([BL % v, "--command", "extension", "install-file", "-r", "user_default", a.toolkit_zip], env)
            # enabled in a normal background session (--command mode registers one add-on's panels at a time)
            code3, log3 = sh([BL % v, "-b", "--python-expr",
                              "import addon_utils, bpy\n"
                              "addon_utils.enable('bl_ext.user_default.marks_toolkit', default_set=True)\n"
                              "bpy.ops.wm.save_userpref()\n"], env)
            logs["coexist_install"] = log + log2 + log3
            checks["CX0_both_installed"] = code == 0 and code2 == 0 and code3 == 0
            checks.update(run_phase(v, "coexist", tag, env, empty_blend, live, logs))
        text = "".join(logs.values())
        # "Draw window and swap" lines are wm.redraw_timer's own timing report (the harness calls it
        # before each screenshot), not a warning from the add-on.
        warn = sorted({ln.strip()[:220] for ln in text.splitlines()
                       if WARN.search(ln) and "CHECK" not in ln and "Draw window and swap" not in ln})
        checks["R9_no_warnings_or_errors_in_logs"] = not warn
        summary[v] = {"checks": checks, "warnings": warn}
        print("==", v, json.dumps(checks, indent=1))
        if warn:
            print("warnings:", json.dumps(warn, indent=1))
    with open(os.path.join(live, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1)
    print("SUMMARY", os.path.join(live, "summary.json"))


if __name__ == "__main__":
    main()
