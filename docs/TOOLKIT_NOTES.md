# Notes for rolling Reflection Painter back into Marks Toolkit

The standalone extension and the Marks Toolkit tool (`marks_toolkit/tools/reflection_painter`, toolkit 1.2.0) were built to install side by side without clashing. This file lists what the toolkit needs to recognise the standalone add-on, and the names that differ, for when the two get merged.

## How to recognise the standalone add-on

| What | Standalone value |
| --- | --- |
| Manifest `id` | `reflection_painter` |
| Manifest `name` (display name) | `Reflection Painter` |
| Add-on module when installed as an extension | `bl_ext.<repo>.reflection_painter`. Install from Disk and drag-and-drop use the `user_default` repo, so normally `bl_ext.user_default.reflection_painter`. |
| Add-on module if someone installs the folder as a legacy add-on | `reflection_painter` |
| AddonPreferences `bl_idname` | the add-on module above (`__package__`) |
| Sidebar tab (`bl_category`) | `Reflection Painter` |
| Main panel | `REFLECTIONPAINTER_PT_main` (sub-panels `REFLECTIONPAINTER_PT_controls`, `REFLECTIONPAINTER_PT_settings`) |
| UI list | `REFLECTIONPAINTER_UL_cards` |
| Operators | `reflection_painter.paint`, `.delete`, `.solo`, `.reaim_all`, `.use_cycles` (Python classes `REFLECTIONPAINTER_OT_*`; Blender's RNA names are `REFLECTION_PAINTER_OT_*`) |
| Property groups | `REFLECTIONPAINTER_Preferences`, `REFLECTIONPAINTER_CardData`, `REFLECTIONPAINTER_SceneData` |
| Per-card data | `Object.reflection_painter` (`is_card`, `target`, `point`, `normal`, `direction`, `distance`, `shape`, `hidden`) |
| Per-scene data | `Scene.reflection_painter` (`paint_shape`, `active_index`) |
| Card collection | `Reflection Painter Cards` |
| Gradient node in a card's light node tree | `Reflection Painter Gradient` |
| Card object and light names | `RP_Strip`, `RP_Square`, `RP_Round`, `RP_Gradient` (same as the toolkit; Blender adds .001 suffixes) |

Suggested check, run at toolkit register time or when drawing its Reflection Painter panel:

```python
def standalone_reflection_painter_enabled(context):
    for a in context.preferences.addons:
        mod = a.module
        if mod == "reflection_painter" or (mod.startswith("bl_ext.") and mod.endswith(".reflection_painter")):
            return mod
    return None
```

The toolkit's own tool never appears in `preferences.addons` (only `bl_ext.<repo>.marks_toolkit` does), so this can't match the toolkit itself, even though its tool folder is also called `reflection_painter`. A runtime alternative is `hasattr(bpy.types, "REFLECTIONPAINTER_PT_main")`.

## What differs from the toolkit tool

| | Toolkit 1.2.0 | Standalone 1.0.0 |
| --- | --- | --- |
| Operator prefix | `mtk_rp.` | `reflection_painter.` |
| Class prefix | `MTK_RP_` | `REFLECTIONPAINTER_` |
| Object / Scene property | `mtk_rp` | `reflection_painter` |
| Card collection | `Reflection Cards` | `Reflection Painter Cards` |
| Gradient node | `MTK_RP Gradient` | `Reflection Painter Gradient` |
| Settings | toolkit settings (`api.settings("reflection_painter")`) | the add-on's own AddonPreferences |
| Sidebar tab | Marks Toolkit | Reflection Painter |
| Registration | toolkit `Registrar`, `on_undo(finish_all_sessions)` | plain `register_class`; `unregister()` calls `finish_all_sessions()` first |
| Card camera visibility | Blender's default | `visible_camera = False` set explicitly |
| Session end keys in the hints | Enter / Right-click | Enter / Space / Right-click (Space always worked) |

## Why a separate collection name

Both versions find their cards by walking one named collection and indexing into `collection.objects` with `active_index`, and each recognises only cards carrying its own property (`mtk_rp.is_card` or `reflection_painter.is_card`). If both used `Reflection Cards`, the list index would count the other add-on's lights, the selected row could point at a card the panel won't show, and the delete and solo buttons would behave oddly. A separate collection keeps each version's list, solo and re-aim self-contained.

## Things to handle when merging

1. **Pick one set of names.** If the toolkit keeps `mtk_rp`, scenes made with the standalone have cards on `Object.reflection_painter` in `Reflection Painter Cards`. A one-time migration can copy those fields onto `Object.mtk_rp` and move the objects into `Reflection Cards`, or the toolkit can read both. Without that, the cards still render (they're plain area lights) but don't show in the toolkit's list.
2. **Warn when both are enabled.** Nothing breaks if both are on, but two Reflection Painter panels in two tabs will confuse people. The toolkit can show a note in its panel ("The standalone Reflection Painter add-on is also enabled; you can disable it") using the check above.
3. **Port the small fixes** back to the toolkit tool: explicit `visible_camera = False` in `new_card`, and "Enter / Space / Right-click" in the status bar, viewport hint and Controls sub-panel.
4. **Preferences don't carry over.** The standalone's defaults live in its AddonPreferences; the toolkit's in its own settings. Same five fields and defaults (`distance_factor`, `size_factor`, `brightness`, `align_long_axis`, `show_hint`).
