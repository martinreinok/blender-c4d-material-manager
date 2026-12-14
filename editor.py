# SPDX-License-Identifier: GPL-3.0-or-later
"""The Material Editor window (C4D: double-click a material).

A separate window with the material's settings (a Properties editor pinned to the
material) next to its node tree (a Shader Editor pinned to it).  There is one such window;
double-clicking another material, or clicking one while the window is open, shows that
material in it.
"""

import bpy

from . import model

_STATE = {"win": 0}


def editor_window():
    wm = bpy.context.window_manager
    if wm is None or not _STATE["win"]:
        return None
    for win in wm.windows:
        if win.as_pointer() == _STATE["win"]:
            return win
    _STATE["win"] = 0
    return None


def reset():
    _STATE["win"] = 0


def _region(area, kind='WINDOW'):
    return next((r for r in area.regions if r.type == kind), None)


def _frame_nodes(win_ptr):
    def run():
        wm = bpy.context.window_manager
        for win in wm.windows:
            if win.as_pointer() != win_ptr:
                continue
            for area in win.screen.areas:
                if area.type != 'NODE_EDITOR':
                    continue
                region = _region(area)
                if region is None or region.width < 10:
                    continue
                try:
                    with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region):
                        bpy.ops.node.view_all()
                except (RuntimeError, TypeError):
                    pass
        return None
    bpy.app.timers.register(run, first_interval=0.15)


# Render engines with their own node system hide Blender's Shader Editor and offer their own
# node editor for materials instead (V-Ray: "V-Ray Node Editor").
ENGINE_MATERIAL_EDITORS = ("VRayNodeTreeEditor",)


def material_tree_types(context=None):
    """Node editor types that can show a material's nodes now, best first."""
    context = context or bpy.context
    types = []
    for idname in ENGINE_MATERIAL_EDITORS:
        try:
            cls = bpy.types.NodeTree.bl_rna_get_subclass_py(idname)
        except (AttributeError, TypeError):
            cls = None
        if cls is None:
            continue
        try:
            if cls.poll(context):
                types.append(idname)
        except Exception:  # a third-party poll: never let it break the editor window
            pass
    types.append('ShaderNodeTree')
    return types


def _set_tree_type(area, types):
    """Switch a Node Editor to the first of ``types`` it accepts.  Returns it, or None."""
    if area.ui_type in types:
        return area.ui_type
    for t in types:
        try:
            area.ui_type = t
            return t
        except (TypeError, ValueError, RuntimeError):
            continue
    return None


def pinned_material():
    """The material the editor window shows, or None."""
    win = editor_window()
    if win is None:
        return None
    for area in win.screen.areas:
        if area.type == 'PROPERTIES':
            pid = area.spaces.active.pin_id
            if isinstance(pid, bpy.types.Material):
                return pid
    return None


def show(mat, frame=True):
    """Show ``mat`` in the open editor window.  Returns False when there is none."""
    win = editor_window()
    if win is None:
        return False
    model.ensure_node_tree(mat)
    types = material_tree_types()
    for area in win.screen.areas:
        space = area.spaces.active
        if area.type == 'NODE_EDITOR':
            if _set_tree_type(area, types) is None:
                continue
            try:
                space.pin = True
                if mat.node_tree is not None:
                    space.node_tree = mat.node_tree
            except (AttributeError, TypeError, ValueError, RuntimeError):
                pass
        elif area.type == 'PROPERTIES':
            try:
                space.use_pin_id = True
                space.pin_id = mat
                space.context = 'MATERIAL'
            except (AttributeError, TypeError, RuntimeError):
                pass
        area.tag_redraw()
    if frame:
        _frame_nodes(win.as_pointer())
    return True


def open_editor(context, mat):
    """Show ``mat`` in the editor window, opening the window if needed."""
    if show(mat):
        return True
    wm = context.window_manager
    win = context.window
    screen = win.screen
    # Duplicate the biggest area into a new window: that gives the window a useful size.
    candidates = [a for a in screen.areas if a.type not in {'TOPBAR', 'STATUSBAR'}]
    if not candidates:
        return False
    src = max(candidates, key=lambda a: a.width * a.height)
    before = {w.as_pointer() for w in wm.windows}
    region = _region(src)
    with context.temp_override(window=win, screen=screen, area=src, region=region):
        bpy.ops.screen.area_dupli('INVOKE_DEFAULT')
    new = [w for w in wm.windows if w.as_pointer() not in before]
    if not new:
        return False
    nwin = new[0]
    nscreen = nwin.screen
    try:
        nscreen["c4dmm_placed"] = 1   # never add a Material Manager into this window
    except (TypeError, AttributeError):
        pass
    area = nscreen.areas[0]
    area.type = 'NODE_EDITOR'
    _set_tree_type(area, material_tree_types(context))
    try:
        with context.temp_override(window=nwin, screen=nscreen, area=area, region=_region(area)):
            bpy.ops.screen.area_split(direction='VERTICAL', factor=0.34)
    except RuntimeError:
        pass
    areas = list(nscreen.areas)
    if len(areas) >= 2:
        narrow = min(areas, key=lambda a: a.width)
        narrow.type = 'PROPERTIES'
    _STATE["win"] = nwin.as_pointer()
    show(mat)
    return True
