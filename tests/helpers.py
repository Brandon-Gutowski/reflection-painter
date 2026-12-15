"""Shared helpers for the static tests: where the add-on lives and an ast class reader."""

import ast
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDON = os.path.join(ROOT, "reflection_painter")
RELEASE = os.path.join(ROOT, "release")
VERSION = "1.0.0"
ZIP = os.path.join(RELEASE, "reflection_painter-%s.zip" % VERSION)


def sources():
    return {f: open(os.path.join(ADDON, f), encoding="utf-8").read()
            for f in sorted(os.listdir(ADDON)) if f.endswith(".py")}


def classes_in(src):
    """{name: (bases, {attr: literal})} for every top-level class, with mixin attributes merged in."""
    tree = ast.parse(src)
    out = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        attrs = {}
        bases = [ast.unparse(b) for b in node.bases]
        for b in bases:
            if b in out:
                attrs.update(out[b][1])
        for st in node.body:
            if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                try:
                    attrs[st.targets[0].id] = ast.literal_eval(st.value)
                except Exception:
                    attrs[st.targets[0].id] = ast.unparse(st.value)
        out[node.name] = (bases, attrs)
    return out
