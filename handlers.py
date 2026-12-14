# SPDX-License-Identifier: GPL-3.0-or-later
"""App handlers and the background timer."""

import time
import traceback

import bpy
from bpy.app.handlers import persistent

from . import editor
from . import layout as L
from . import model, previews
from .operators import add_below_viewport
from .prefs import get_prefs

_processed_screens = set()
_state = {
    "loading": False,
    "initialized": False,
    "engines": {},          # scene pointer -> render engine (previews re-render on change)
    "fingerprint": (None, None),
    "last_cleanup": 0.0,
}

TOOLTIP_DELAY = 0.6


def _init_file_state():
    model.WATCHER.reset()
    model.WATCHER.update(False)
    model.SELECTED.clear()
    model.ACTIVE[0] = None
    model.mark_usage_dirty()
    previews.clear()
    L.forget_area_states()
    editor.reset()
    _processed_screens.clear()
    _state["engines"] = {}
    _state["fingerprint"] = (None, None)
    _state["initialized"] = True


@persistent
def on_depsgraph_update(scene, depsgraph):
    if _state["loading"] or not _state["initialized"]:
        return
    try:
        redraw = model.WATCHER.update(get_prefs().keep_unused)
        for update in depsgraph.updates:
            idb = update.id
            if isinstance(idb, bpy.types.Material):
                previews.mark_pending(idb.original)
                redraw = True
            elif isinstance(idb, bpy.types.NodeTree):
                previews.mark_all_pending(10.0)
                redraw = True
            elif (isinstance(idb, bpy.types.Object) and update.is_updated_transform
                  and not update.is_updated_geometry and not update.is_updated_shading):
                continue  # moving objects changes nothing here
            else:
                model.mark_usage_dirty()
                redraw = True
        if redraw:
            model.redraw_mm()
    except Exception:
        traceback.print_exc()


@persistent
def on_load_pre(*_args):
    _state["loading"] = True


@persistent
def on_load_post(*_args):
    _state["loading"] = False
    _init_file_state()


@persistent
def on_undo_redo(*_args):
    model.prune_selection()
    model.mark_usage_dirty()
    previews.mark_all_pending(10.0)
    model.redraw_mm()


def _fingerprint(mat):
    """Cheap summary of a node tree, to notice edits of materials no object uses."""
    tree = mat.node_tree
    if tree is None:
        return None
    parts = [len(tree.links)]
    for node in tree.nodes:
        parts.append(node.bl_idname)
        for sock in node.inputs:
            v = getattr(sock, "default_value", None)
            if v is None:
                continue
            try:
                v = tuple(v)
            except TypeError:
                pass
            parts.append(v)
    try:
        return hash(tuple(parts))
    except TypeError:
        return hash(repr(parts))


def _check_editor_material():
    """Blender only refreshes previews of materials that objects use: do it for the edited one."""
    mat = editor.pinned_material()
    if mat is None or model.real_users(mat) > 0:
        _state["fingerprint"] = (None, None)
        return False
    fp = _fingerprint(mat)
    old_uid, old_fp = _state["fingerprint"]
    _state["fingerprint"] = (mat.session_uid, fp)
    if old_uid == mat.session_uid and old_fp is not None and fp != old_fp:
        previews.rerender([mat])
        return True
    return False


def _maybe_add_to_layout(win):
    screen = win.screen
    try:
        if screen.get("c4dmm_placed"):
            return
    except (TypeError, AttributeError):
        return
    workspace = win.workspace
    if workspace is None or workspace.name != "Layout":
        return
    if model.screen_has_mm(screen) or add_below_viewport(bpy.context, win):
        screen["c4dmm_placed"] = 1


def tick():
    try:
        if not _state["initialized"]:
            _init_file_state()
        prefs = get_prefs()
        redraw = False
        wm = bpy.context.window_manager
        if wm is not None:
            for win in wm.windows:
                screen = win.screen
                if screen is None:
                    continue
                key = screen.as_pointer()
                if key not in _processed_screens and not screen.is_temporary:
                    _processed_screens.add(key)
                    if prefs.auto_add_to_layout:
                        _maybe_add_to_layout(win)
                scene = win.scene
                if scene is not None:
                    engine = scene.render.engine
                    old = _state["engines"].get(scene.as_pointer())
                    _state["engines"][scene.as_pointer()] = engine
                    if old is not None and old != engine:
                        previews.rerender(list(bpy.data.materials))
                        redraw = True

        for _win, area in model.iter_mm_areas():
            # The Text Editor's own sidebar/footer have no use here: keep them closed.
            space = area.spaces.active
            if space.show_region_ui:
                space.show_region_ui = False
            if space.show_region_footer:
                space.show_region_footer = False
        model.clean_mm_text()

        if model.WATCHER.update(prefs.keep_unused):
            redraw = True

        # Previews: ask for missing ones (header redraw), pick up finished ones.
        visible = set()
        for st in L.STATES.values():
            visible.update(st.visible)
        if visible:
            by_uid = model.materials_by_uid()
            if previews.poll([by_uid[u] for u in visible if u in by_uid]):
                redraw = True
            for _win, area in model.iter_mm_areas():
                st = L.STATES.get(area.as_pointer())
                if st is not None and not set(st.visible) <= st.triggered:
                    area.tag_redraw()

        if _check_editor_material():
            redraw = True

        now = time.monotonic()
        for st in L.STATES.values():
            if st.hover is not None and st.hover.is_item and not st.tip and now - st.hover_t > TOOLTIP_DELAY:
                st.tip = True
                redraw = True
        if now - _state["last_cleanup"] > 5.0:
            _state["last_cleanup"] = now
            previews.forget_missing()
            model.prune_selection()

        if redraw:
            model.redraw_mm()
    except Exception:
        traceback.print_exc()
    return 0.2


HANDLERS = (
    (bpy.app.handlers.depsgraph_update_post, on_depsgraph_update),
    (bpy.app.handlers.load_pre, on_load_pre),
    (bpy.app.handlers.load_post, on_load_post),
    (bpy.app.handlers.undo_post, on_undo_redo),
    (bpy.app.handlers.redo_post, on_undo_redo),
)


def register():
    for lst, fn in HANDLERS:
        if fn not in lst:
            lst.append(fn)
    _state["initialized"] = False
    if not bpy.app.background:
        bpy.app.timers.register(tick, first_interval=0.2, persistent=True)


def _remove_area(win, area):
    """Close a Material Manager area (giving its room back), or turn it into an Asset Browser."""
    try:
        with bpy.context.temp_override(window=win, screen=win.screen, area=area):
            bpy.ops.screen.area_close()
        return
    except (RuntimeError, TypeError, AttributeError):
        pass
    try:
        area.type = 'FILE_BROWSER'
        area.ui_type = 'ASSETS'
    except (TypeError, AttributeError):
        pass


def unregister():
    for lst, fn in HANDLERS:
        if fn in lst:
            lst.remove(fn)
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    try:
        for win, area in list(model.iter_mm_areas()):
            screen = win.screen
            _remove_area(win, area)
            if "c4dmm_placed" in screen:
                del screen["c4dmm_placed"]
    except Exception:
        traceback.print_exc()
