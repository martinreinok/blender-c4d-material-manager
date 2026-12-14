# SPDX-License-Identifier: GPL-3.0-or-later
"""Operators of the Material Manager: mouse handling, drag and drop, material commands."""

import sys
import time

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty
from bpy.types import Operator
from bpy_extras import view3d_utils

from . import drawing, editor
from . import layout as L
from . import model, previews
from .drawing import DRAG
from .prefs import get_prefs

VRAY_ENGINE = 'VRAY_RENDER_RT'
RENAME = {"uid": None}
MENU = {"has_mat": False}


def mm_poll(context):
    return model.is_mm_space(context.space_data)


def mm_region_poll(context):
    region = context.region
    return mm_poll(context) and region is not None and region.type == 'WINDOW'


def push_undo(message):
    try:
        bpy.ops.ed.undo_push(message=message)
    except RuntimeError:
        pass


def set_cursor(window, names, modal=True):
    for name in names:
        try:
            if modal:
                window.cursor_modal_set(name)
            else:
                window.cursor_set(name)
            return
        except (TypeError, ValueError):
            continue


def vray_op(name):
    try:
        return name in dir(bpy.ops.vray)
    except AttributeError:
        return False


def vray_engine(context):
    scene = context.scene
    return scene is not None and scene.render.engine == VRAY_ENGINE


def reveal(mat):
    model.REVEAL[0] = mat.session_uid


def focus_material(context, mat):
    """Make ``mat`` the material Blender shows: the active object's slot, the editor window."""
    ob = context.view_layer.objects.active if context.view_layer else None
    if ob is not None:
        for i, slot in enumerate(ob.material_slots):
            if slot.material == mat:
                if ob.active_material_index != i:
                    ob.active_material_index = i
                break
    if get_prefs().editor_follows_selection and editor.pinned_material() != mat:
        editor.show(mat)


def clear_hover():
    """Before a popup opens: the popup gets the mouse moves, so a hover would go stale."""
    for st in L.STATES.values():
        st.hover = None
        st.tip = False
    model.redraw_mm()


def call_rename_popup(mat):
    RENAME["uid"] = mat.session_uid
    clear_hover()
    bpy.ops.wm.call_panel(name="C4DMM_PT_rename", keep_open=False)


def _region(area, kind='WINDOW'):
    return next((r for r in area.regions if r.type == kind), None)


# --------------------------------------------------------------------------------------
# Drop targets
# --------------------------------------------------------------------------------------

class Target:
    __slots__ = ("area", "ob", "mode", "slot", "label", "valid", "highlight")

    def __init__(self, area=None, ob=None, mode='SLOT', slot=-1, label="", valid=False, highlight=None):
        self.area = area
        self.ob = ob
        self.mode = mode
        self.slot = slot
        self.label = label
        self.valid = valid
        self.highlight = highlight


def _contains(item, x, y):
    return item.x <= x < item.x + item.width and item.y <= y < item.y + item.height


def area_at(screen, x, y):
    for area in screen.areas:
        if _contains(area, x, y):
            return area
    return None


def region_at(area, x, y, kind='WINDOW'):
    for region in area.regions:
        if region.type == kind and _contains(region, x, y):
            return region
    return None


def om_layout_module():
    """The layout module of the C4D Object Manager add-on, if it is loaded."""
    for name, mod in list(sys.modules.items()):
        if name.endswith("c4d_object_manager.layout") and hasattr(mod, "STATES") and hasattr(mod, "hit_test"):
            return mod
    return None


def _editable(ob):
    data = ob.data
    for idb in (ob, data):
        if idb is None:
            continue
        editable = getattr(idb, "is_editable", None)
        if editable is None:
            editable = idb.library is None
        if not editable:
            return False
    return True


def _finish_target(t, mat, whole):
    ob = t.ob
    if not model.accepts(ob, mat):
        t.label = "%s can't use this material" % ob.name
        t.valid = False
        return t
    if not _editable(ob):
        t.label = "%s is linked (not editable)" % ob.name
        t.valid = False
        return t
    if whole:
        t.mode = 'ALL'
    elif model.has_selected_faces(ob) and t.mode != 'SLOT_TAG':
        t.mode = 'FACES'
    if t.mode == 'SLOT_TAG':
        t.mode = 'SLOT'
    t.label = model.describe(ob, t.mode, t.slot)
    t.valid = True
    return t


def target_in_view3d(context, area, region, x, y, mat, whole):
    rv3d = region.data
    if rv3d is None:
        return Target(area, label="")
    coord = (x - region.x, y - region.y)
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
    depsgraph = context.evaluated_depsgraph_get()
    hit, _loc, _normal, face, ob_eval, _matrix = context.scene.ray_cast(depsgraph, origin, direction)
    if not hit or ob_eval is None:
        return Target(area, label="No object here")
    ob = ob_eval.original
    slot = -1
    try:
        polys = getattr(ob_eval.data, "polygons", None)
        if polys is not None and 0 <= face < len(polys):
            idx = int(polys[face].material_index)
            if idx < len(ob.material_slots):
                slot = idx
    except (AttributeError, ReferenceError):
        pass
    if slot < 0 and len(ob.material_slots) == 1:
        slot = 0
    return _finish_target(Target(area, ob, 'SLOT', slot), mat, whole)


def target_in_object_manager(om, area, region, x, y, mat, whole):
    st = om.STATES.get(area.as_pointer())
    lay = getattr(st, "last", None)
    if lay is None:
        return Target(area)
    rx, ry = x - region.x, y - region.y
    hit = om.hit_test(lay, rx, ry)
    if hit.kind in {'EMPTY', 'SCROLLBAR', 'SPLITTER'} or not (0 <= hit.index < len(lay.rows)):
        return Target(area, label="Drop on an object")
    row = lay.rows[hit.index]
    ob = row.obj
    top = om.row_top(lay, hit.index)
    t = Target(area, ob, 'ACTIVE', -1, highlight=(area.as_pointer(), (0, top - lay.row_h, lay.W, top)))
    if hit.kind == 'TAG':
        deco = getattr(row, "deco", None)
        tags = deco.tags if deco is not None else om.object_tags(ob)
        if 0 <= hit.sub < len(tags) and tags[hit.sub].kind == 'MAT':
            t.mode, t.slot = 'SLOT_TAG', tags[hit.sub].index
    return _finish_target(t, mat, whole)


def find_target(context, x, y, mat, whole, om):
    area = area_at(context.window.screen, x, y)
    if area is None:
        return Target()
    if area.type == 'VIEW_3D':
        region = region_at(area, x, y)
        if region is None:
            return Target(area)
        return target_in_view3d(context, area, region, x, y, mat, whole)
    if area.type == 'TEXT_EDITOR':
        space = area.spaces.active
        if om is not None and model.is_om_space(space):
            region = region_at(area, x, y)
            if region is None:
                return Target(area)
            try:
                return target_in_object_manager(om, area, region, x, y, mat, whole)
            except (AttributeError, IndexError, ReferenceError, TypeError):
                return Target(area)
        if model.is_mm_space(space):
            return Target(area, label="")
    return Target(area, label="Drop on an object in the 3D Viewport or Object Manager")


# --------------------------------------------------------------------------------------
# Mouse
# --------------------------------------------------------------------------------------

class C4DMM_OT_click(Operator):
    bl_idname = "c4dmm.click"
    bl_label = "Material Manager Click"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return mm_region_poll(context)

    def invoke(self, context, event):
        model.clean_mm_text()
        self.area = context.area
        self.st = st = L.area_state(self.area)
        st.overlay = None
        st.tip = False
        self.lay = lay = L.compute(context, self.area, context.region)
        mx, my = event.mouse_region_x, event.mouse_region_y
        self.start = (mx, my)
        self.timer = None
        self.mode = None
        self.target = None
        self.redraw_areas = set()
        ctrl = event.ctrl or event.oskey
        hit = L.hit_test(lay, mx, my)

        if hit.kind == 'SCROLLBAR':
            self.mode = 'SCROLLBAR'
            self.scroll0 = st.scroll
            return self.begin_modal(context)

        if not hit.is_item:
            self.mode = 'BOX'
            self.extend = ctrl or event.shift
            self.base = set(model.SELECTED) if self.extend else set()
            self.boxed = False
            return self.begin_modal(context)

        mat = lay.mats[hit.index]
        self.uid = mat.session_uid
        active = model.active_material()
        if event.shift and active is not None and L.find_index(lay, active) >= 0:
            a = L.find_index(lay, active)
            lo, hi = sorted((a, hit.index))
            if not ctrl:
                model.clear_selection()
            for k in range(lo, hi + 1):
                model.set_selected(lay.mats[k], True)
            model.set_selected(active, True)
        elif ctrl:
            if model.is_selected(mat):
                model.set_selected(mat, False)
                if model.is_active(mat):
                    model.ACTIVE[0] = None
            else:
                model.set_selected(mat, True)
                model.ACTIVE[0] = mat.session_uid
        else:
            model.select_only([mat], active=mat)
        if model.is_active(mat):
            focus_material(context, mat)
        model.redraw_mm()
        self.mode = 'PENDING'
        return self.begin_modal(context)

    def begin_modal(self, context):
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def material(self):
        return next((m for m in bpy.data.materials if m.session_uid == self.uid), None)

    def modal(self, context, event):
        try:
            return self.modal_step(context, event)
        except ReferenceError:
            self.cleanup(context)
            return {'CANCELLED'}

    def modal_step(self, context, event):
        st, lay = self.st, self.lay
        mx, my = event.mouse_region_x, event.mouse_region_y

        if (event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS') or event.type == 'WINDOW_DEACTIVATE':
            if self.mode == 'BOX':
                model.SELECTED.clear()
                model.SELECTED.update(self.base)
            self.cleanup(context)
            return {'CANCELLED'}

        if self.mode == 'DRAG' and event.type in {'LEFT_CTRL', 'RIGHT_CTRL', 'OSKEY'}:
            self.update_drag(context, event)
            return {'RUNNING_MODAL'}

        if event.type == 'MOUSEMOVE':
            if self.mode == 'PENDING':
                threshold = context.preferences.inputs.drag_threshold_mouse
                if abs(mx - self.start[0]) + abs(my - self.start[1]) > threshold:
                    self.start_drag(context, event)
            if self.mode == 'DRAG':
                self.update_drag(context, event)
            elif self.mode == 'SCROLLBAR':
                ratio = lay.content_h / max(1.0, lay.H)
                st.scroll = max(0.0, min(lay.max_scroll, self.scroll0 - (my - self.start[1]) * ratio))
                model.redraw_mm()
            elif self.mode == 'BOX':
                threshold = context.preferences.inputs.drag_threshold_mouse
                if self.boxed or abs(mx - self.start[0]) + abs(my - self.start[1]) > threshold:
                    self.boxed = True
                    st.overlay = {"kind": 'BOX', "start": self.start, "mouse": (mx, my)}
                    inside = L.indices_in_box(lay, self.start[0], self.start[1], mx, my)
                    model.SELECTED.clear()
                    model.SELECTED.update(self.base)
                    for i in inside:
                        model.set_selected(lay.mats[i], True)
                    model.redraw_mm()
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            return self.release(context, event)

        return {'RUNNING_MODAL'}

    def release(self, context, event):
        mode = self.mode
        if mode == 'DRAG':
            t = self.target
            mat = self.material()
            self.cleanup(context)
            if t is None or not t.valid or mat is None or t.ob is None:
                return {'CANCELLED'}
            try:
                model.assign(t.ob, mat, t.mode, t.slot)
            except (RuntimeError, TypeError, AttributeError, ReferenceError) as err:
                self.report({'WARNING'}, "Could not assign %s: %s" % (mat.name, err))
                return {'CANCELLED'}
            model.mark_usage_dirty()
            push_undo("Assign Material")
            self.report({'INFO'}, "%s → %s" % (mat.name, t.label))
            for area in context.window.screen.areas:
                area.tag_redraw()
            return {'FINISHED'}
        if mode == 'BOX' and not self.boxed and not self.extend:
            model.clear_selection()
        self.cleanup(context)
        return {'FINISHED'}

    def cleanup(self, context):
        if self.mode == 'DRAG':
            clear_hover()  # the mouse is somewhere else now
            drawing.end_drag_overlay()
            try:
                context.window.cursor_modal_restore()
            except (AttributeError, RuntimeError):
                pass
            for area in context.window.screen.areas:
                if area.as_pointer() in self.redraw_areas:
                    area.tag_redraw()
        self.st.overlay = None
        model.redraw_mm()

    # -- drag & drop ----------------------------------------------------------------
    def start_drag(self, context, event):
        mat = self.material()
        if mat is None:
            return
        self.mode = 'DRAG'
        self.om = om_layout_module()
        DRAG.update(active=True, uid=mat.session_uid, name=mat.name,
                    mouse=(event.mouse_x, event.mouse_y), label="", valid=False, highlight=None)
        drawing.begin_drag_overlay()

    def update_drag(self, context, event):
        mat = self.material()
        if mat is None:
            return
        x, y = event.mouse_x, event.mouse_y
        whole = event.ctrl or event.oskey
        try:
            t = find_target(context, x, y, mat, whole, self.om)
        except (RuntimeError, ReferenceError, AttributeError) as err:
            t = Target(label=str(err))
        self.target = t
        DRAG["mouse"] = (x, y)
        DRAG["label"] = t.label
        DRAG["valid"] = t.valid
        DRAG["highlight"] = t.highlight
        if t.area is not None:
            self.redraw_areas.add(t.area.as_pointer())
        for area in context.window.screen.areas:
            if area.as_pointer() in self.redraw_areas:
                area.tag_redraw()
        over_mm = t.area is not None and model.is_mm_space(t.area.spaces.active)
        if t.valid:
            set_cursor(context.window, ('HAND_CLOSED', 'HAND', 'DEFAULT'))
        elif over_mm:
            set_cursor(context.window, ('HAND_CLOSED', 'HAND', 'DEFAULT'))
        else:
            set_cursor(context.window, ('STOP', 'DEFAULT'))


class C4DMM_OT_double_click(Operator):
    bl_idname = "c4dmm.double_click"
    bl_label = "Material Manager Double Click"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return mm_region_poll(context)

    def invoke(self, context, event):
        lay = L.compute(context, context.area, context.region)
        hit = L.hit_test(lay, event.mouse_region_x, event.mouse_region_y)
        if hit.is_item:
            mat = lay.mats[hit.index]
            model.select_only([mat], active=mat)
            model.redraw_mm()
            if hit.kind == 'NAME':
                call_rename_popup(mat)
            else:
                editor.open_editor(context, mat)
            return {'FINISHED'}
        if hit.kind == 'EMPTY':
            bpy.ops.c4dmm.new()
            push_undo("New Material")  # operators called from Python don't push undo themselves
            return {'FINISHED'}
        return {'PASS_THROUGH'}


class C4DMM_OT_context_menu(Operator):
    bl_idname = "c4dmm.context_menu"
    bl_label = "Material Manager Context Menu"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return mm_region_poll(context)

    def invoke(self, context, event):
        lay = L.compute(context, context.area, context.region)
        hit = L.hit_test(lay, event.mouse_region_x, event.mouse_region_y)
        MENU["has_mat"] = hit.is_item
        if hit.is_item:
            mat = lay.mats[hit.index]
            if not model.is_selected(mat):
                model.select_only([mat], active=mat)
            else:
                model.ACTIVE[0] = mat.session_uid
            focus_material(context, mat)
            model.redraw_mm()
        clear_hover()
        bpy.ops.wm.call_menu(name="C4DMM_MT_context")
        return {'FINISHED'}


class C4DMM_OT_scroll(Operator):
    bl_idname = "c4dmm.scroll"
    bl_label = "Scroll Material Manager"
    bl_options = {'INTERNAL'}

    lines: IntProperty(default=0)
    top: BoolProperty(default=False)

    @classmethod
    def poll(cls, context):
        return mm_region_poll(context)

    def invoke(self, context, event):
        st = L.area_state(context.area)
        lay = L.compute(context, context.area, context.region)
        if self.top:
            st.scroll = 0.0
        elif event.type == 'TRACKPADPAN':
            st.scroll += event.mouse_y - event.mouse_prev_y
        else:
            st.scroll += self.lines * lay.cell_h * 0.5
        st.scroll = max(0.0, min(float(lay.max_scroll), st.scroll))
        st.tip = False
        model.redraw_mm()
        return {'FINISHED'}


class C4DMM_OT_zoom(Operator):
    bl_idname = "c4dmm.zoom"
    bl_label = "Swatch Size"
    bl_description = "Make the material swatches bigger or smaller"
    bl_options = {'INTERNAL'}

    steps: IntProperty(default=0)

    @classmethod
    def poll(cls, context):
        return mm_poll(context)

    def invoke(self, context, event):
        steps = self.steps
        if event.type == 'TRACKPADZOOM':
            steps = (event.mouse_y - event.mouse_prev_y) / 8.0
        return self.zoom(context, steps)

    def execute(self, context):
        return self.zoom(context, self.steps)

    def zoom(self, context, steps):
        prefs = get_prefs()
        old = prefs.swatch_size
        new = int(round(old * (1.15 ** steps)))
        if new == old:
            new = old + (1 if steps > 0 else -1)
        new = max(32, min(256, new))
        prefs.swatch_size = new
        if context.area is not None:
            st = L.area_state(context.area)
            st.scroll *= new / max(1, old)
        model.redraw_mm()
        return {'FINISHED'}


class C4DMM_OT_pan(Operator):
    bl_idname = "c4dmm.pan"
    bl_label = "Pan Material Manager"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return mm_region_poll(context)

    def invoke(self, context, event):
        self.st = L.area_state(context.area)
        self.lay = L.compute(context, context.area, context.region)
        self.y0 = event.mouse_region_y
        self.s0 = self.st.scroll
        context.window_manager.modal_handler_add(self)
        set_cursor(context.window, ('SCROLL_Y', 'DEFAULT'))
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            s = self.s0 + (event.mouse_region_y - self.y0)
            self.st.scroll = max(0.0, min(float(self.lay.max_scroll), s))
            model.redraw_mm()
        elif event.value == 'RELEASE' or event.type == 'ESC':
            context.window.cursor_modal_restore()
            return {'FINISHED'}
        return {'RUNNING_MODAL'}


class C4DMM_OT_hover(Operator):
    bl_idname = "c4dmm.hover"
    bl_label = "Material Manager Hover"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return mm_region_poll(context)

    def invoke(self, context, event):
        area = context.area
        st = L.area_state(area)
        lay = st.last
        if L.clear_hover_everywhere(except_area=area):
            model.redraw_mm()
        if lay is None or st.overlay is not None or DRAG["active"]:
            return {'PASS_THROUGH'}
        mx, my = event.mouse_region_x, event.mouse_region_y
        try:
            hit = L.hit_test(lay, mx, my)
        except ReferenceError:
            return {'PASS_THROUGH'}
        old = st.hover.key() if st.hover is not None else None
        st.hover = hit
        if hit.key() != old:
            st.hover_xy = (mx, my)
            st.hover_t = time.monotonic()
            st.tip = False
            area.tag_redraw()
        set_cursor(context.window, ('DEFAULT',), modal=False)
        return {'PASS_THROUGH'}


class C4DMM_OT_hover_clear(Operator):
    """Remove the hover highlight once the mouse has left the Material Manager"""
    bl_idname = "c4dmm.hover_clear"
    bl_label = "Material Manager Hover Clear"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return L.any_hover()

    def invoke(self, context, event):
        region = context.region
        if region is not None and region.type == 'WINDOW' and model.is_mm_space(context.space_data):
            return {'PASS_THROUGH'}
        if L.clear_hover_everywhere():
            model.redraw_mm()
        return {'PASS_THROUGH'}


# --------------------------------------------------------------------------------------
# Selection
# --------------------------------------------------------------------------------------

class C4DMM_OT_select_all(Operator):
    bl_idname = "c4dmm.select_all"
    bl_label = "Select All Materials"
    bl_options = {'INTERNAL'}

    action: EnumProperty(items=(
        ('SELECT', "Select", ""), ('DESELECT', "Deselect", ""),
        ('TOGGLE', "Toggle", ""), ('INVERT', "Invert", ""),
    ), default='SELECT')

    @classmethod
    def poll(cls, context):
        return mm_poll(context)

    def execute(self, context):
        mats = model.material_list(get_prefs(), L.get_filter_text(context))
        action = self.action
        if action == 'TOGGLE':
            action = 'DESELECT' if model.SELECTED else 'SELECT'
        if action == 'SELECT':
            model.SELECTED.update(m.session_uid for m in mats)
        elif action == 'DESELECT':
            model.clear_selection()
        else:
            for m in mats:
                model.set_selected(m, not model.is_selected(m))
        model.redraw_mm()
        return {'FINISHED'}


# --------------------------------------------------------------------------------------
# Material commands
# --------------------------------------------------------------------------------------

def _targets(context):
    """Selected materials, or the active one."""
    mats = model.selected_materials()
    if not mats:
        act = model.active_material()
        mats = [act] if act is not None else []
    return mats


class C4DMM_OT_new(Operator):
    bl_idname = "c4dmm.new"
    bl_label = "New Material"
    bl_description = "Create a new material (a V-Ray material when the scene renders with V-Ray)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        before = {m.session_uid for m in bpy.data.materials}
        mat = None
        if vray_engine(context) and vray_op("new_material"):
            try:
                bpy.ops.vray.new_material()
            except RuntimeError:
                pass
            new = [m for m in bpy.data.materials if m.session_uid not in before]
            mat = new[0] if new else None
        if mat is None:
            mat = bpy.data.materials.new("Material")
            model.ensure_node_tree(mat)
        model.make_newest(mat, get_prefs().keep_unused)
        model.WATCHER.forget()
        model.select_only([mat], active=mat)
        reveal(mat)
        model.redraw_mm()
        return {'FINISHED'}


class C4DMM_OT_duplicate(Operator):
    bl_idname = "c4dmm.duplicate"
    bl_label = "Duplicate Materials"
    bl_description = "Copy the selected materials"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(_targets(context))

    def execute(self, context):
        copies = []
        keep = get_prefs().keep_unused
        for m in _targets(context):
            new = m.copy()
            model.make_newest(new, keep)
            copies.append(new)
        model.WATCHER.forget()
        if copies:
            model.select_only(copies, active=copies[-1])
            reveal(copies[-1])
        model.redraw_mm()
        return {'FINISHED'}


class C4DMM_OT_delete(Operator):
    bl_idname = "c4dmm.delete"
    bl_label = "Delete Materials"
    bl_description = "Delete the selected materials (objects that used them are left without)"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return mm_poll(context) and bool(_targets(context))

    def execute(self, context):
        mats = _targets(context)
        n = len(mats)
        for m in mats:
            bpy.data.materials.remove(m)
        model.prune_selection()
        model.mark_usage_dirty()
        model.WATCHER.forget()
        self.report({'INFO'}, "Deleted %d material%s" % (n, "" if n == 1 else "s"))
        model.redraw_mm()
        return {'FINISHED'}


class C4DMM_OT_rename(Operator):
    bl_idname = "c4dmm.rename"
    bl_label = "Rename Material"

    @classmethod
    def poll(cls, context):
        return mm_poll(context) and model.active_material() is not None

    def execute(self, context):
        call_rename_popup(model.active_material())
        return {'FINISHED'}


class C4DMM_OT_edit(Operator):
    bl_idname = "c4dmm.edit"
    bl_label = "Edit Material"
    bl_description = "Open the material in the Material Editor window (settings and node tree)"

    @classmethod
    def poll(cls, context):
        return model.active_material() is not None

    def execute(self, context):
        if not editor.open_editor(context, model.active_material()):
            self.report({'WARNING'}, "Could not open the Material Editor window")
            return {'CANCELLED'}
        return {'FINISHED'}


class C4DMM_OT_apply(Operator):
    bl_idname = "c4dmm.apply"
    bl_label = "Apply to Selected Objects"
    bl_description = (
        "Give the selected objects the active material (in Edit Mode: the selected faces)"
    )
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(items=(
        ('ACTIVE', "Active Slot", "Replace the material of each object's active slot"),
        ('ALL', "All Slots", "Replace every material of each object (the whole object)"),
    ), default='ACTIVE')

    @classmethod
    def poll(cls, context):
        return model.active_material() is not None

    def execute(self, context):
        mat = model.active_material()
        n = 0
        if context.mode == 'EDIT_MESH':
            for ob in context.objects_in_mode:
                if model.accepts(ob, mat) and model.assign_faces(ob, mat):
                    n += 1
        else:
            for ob in context.selected_objects:
                if model.accepts(ob, mat) and _editable(ob):
                    model.assign(ob, mat, self.mode)
                    n += 1
        model.mark_usage_dirty()
        if not n:
            self.report({'WARNING'}, "No selected object (or face) can use %s" % mat.name)
            return {'CANCELLED'}
        self.report({'INFO'}, "%s applied to %d object%s" % (mat.name, n, "" if n == 1 else "s"))
        model.redraw_mm()
        return {'FINISHED'}


class C4DMM_OT_select_objects(Operator):
    bl_idname = "c4dmm.select_objects"
    bl_label = "Select Objects Using Material"
    bl_description = "Select the objects that use the active material (in Edit Mode: its faces)"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return model.active_material() is not None

    def execute(self, context):
        mat = model.active_material()
        if context.mode == 'EDIT_MESH':
            n = 0
            for ob in context.objects_in_mode:
                idx = {i for i, s in enumerate(ob.material_slots) if s.material == mat}
                if not idx:
                    continue
                bm = bmesh.from_edit_mesh(ob.data)
                for f in bm.faces:
                    if f.material_index in idx and not f.hide:
                        f.select_set(True)
                        n += 1
                bm.select_flush_mode()
                bmesh.update_edit_mesh(ob.data)
            self.report({'INFO'}, "Selected %d faces" % n)
            return {'FINISHED'}
        if context.mode != 'OBJECT':
            try:
                bpy.ops.object.mode_set(mode='OBJECT')
            except RuntimeError:
                pass
        vl = context.view_layer
        objs = []
        for ob in model.objects_using(context.scene, mat):
            try:
                if ob.visible_get(view_layer=vl) and not ob.hide_select:
                    objs.append(ob)
            except RuntimeError:
                pass
        for ob in vl.objects:
            if ob.select_get(view_layer=vl):
                ob.select_set(False, view_layer=vl)
        for ob in objs:
            ob.select_set(True, view_layer=vl)
        if objs:
            vl.objects.active = objs[0]
        self.report({'INFO'}, "Selected %d object%s" % (len(objs), "" if len(objs) == 1 else "s"))
        return {'FINISHED'}


class C4DMM_OT_remove_unused(Operator):
    bl_idname = "c4dmm.remove_unused"
    bl_label = "Remove Unused Materials"
    bl_description = "Delete every material that no object uses"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        unused = [m for m in bpy.data.materials if m.library is None and model.real_users(m) <= 0]
        for m in unused:
            bpy.data.materials.remove(m)
        model.prune_selection()
        model.WATCHER.forget()
        self.report({'INFO'}, "Removed %d unused material%s" % (len(unused), "" if len(unused) == 1 else "s"))
        model.redraw_mm()
        return {'FINISHED'}


class C4DMM_OT_rerender(Operator):
    bl_idname = "c4dmm.rerender"
    bl_label = "Re-render Previews"
    bl_description = "Render the material previews again"
    bl_options = {'INTERNAL'}

    all: BoolProperty(default=False)

    def execute(self, context):
        mats = list(bpy.data.materials) if self.all else _targets(context)
        previews.rerender(mats)
        model.redraw_mm()
        return {'FINISHED'}


class C4DMM_OT_load(Operator):
    bl_idname = "c4dmm.load"
    bl_label = "Load Materials…"
    bl_description = "Append materials from another .blend file (open the file, then its Material folder)"

    def execute(self, context):
        return bpy.ops.wm.append('INVOKE_DEFAULT')


class C4DMM_OT_swallow(Operator):
    """Eats Text Editor shortcuts while the mouse is over the Material Manager"""
    bl_idname = "c4dmm.swallow"
    bl_label = "Material Manager (no action)"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return mm_poll(context)

    def invoke(self, context, event):
        return {'FINISHED'}

    def execute(self, context):
        return {'FINISHED'}


# --------------------------------------------------------------------------------------
# Showing the Material Manager
# --------------------------------------------------------------------------------------

SPLIT_FACTOR = 0.27


def add_below_viewport(context, win):
    """Split the biggest 3D Viewport of ``win`` and put a Material Manager in the bottom part."""
    screen = win.screen
    if model.screen_has_mm(screen):
        return True
    views = [a for a in screen.areas if a.type == 'VIEW_3D']
    if not views:
        return False
    v3d = max(views, key=lambda a: a.width * a.height)
    ui = context.preferences.system.ui_scale
    if v3d.height < 320 * ui:
        return False
    before = {a.as_pointer() for a in screen.areas}
    try:
        with context.temp_override(window=win, screen=screen, area=v3d, region=_region(v3d)):
            bpy.ops.screen.area_split(direction='HORIZONTAL', factor=SPLIT_FACTOR)
    except RuntimeError:
        return False
    new = [a for a in screen.areas if a.as_pointer() not in before]
    if not new:
        return False
    pair = new + [a for a in screen.areas if a.as_pointer() == v3d.as_pointer()]
    bottom = min(pair, key=lambda a: a.y)
    model.make_mm_area(bottom)
    return True


def open_window(context):
    wm = context.window_manager
    win = context.window
    candidates = [a for a in win.screen.areas if a.type not in {'TOPBAR', 'STATUSBAR'}]
    if not candidates:
        return False
    src = min(candidates, key=lambda a: abs(a.width * a.height - 700 * 450))
    before = {w.as_pointer() for w in wm.windows}
    with context.temp_override(window=win, screen=win.screen, area=src, region=_region(src)):
        bpy.ops.screen.area_dupli('INVOKE_DEFAULT')
    new = [w for w in wm.windows if w.as_pointer() not in before]
    if not new:
        return False
    nwin = new[0]
    try:
        nwin.screen["c4dmm_placed"] = 1
    except (TypeError, AttributeError):
        pass
    model.make_mm_area(nwin.screen.areas[0])
    return True


class C4DMM_OT_show(Operator):
    bl_idname = "c4dmm.show"
    bl_label = "Show Material Manager Here"
    bl_description = "Show the Cinema 4D style Material Manager in this area"

    @classmethod
    def poll(cls, context):
        return context.area is not None

    def execute(self, context):
        model.make_mm_area(context.area)
        return {'FINISHED'}


class C4DMM_OT_add_to_layout(Operator):
    bl_idname = "c4dmm.add_to_layout"
    bl_label = "Material Manager"
    bl_description = "Add a Material Manager below the 3D Viewport of this workspace"

    def execute(self, context):
        if model.screen_has_mm(context.window.screen):
            self.report({'INFO'}, "This workspace already has a Material Manager")
            return {'CANCELLED'}
        if not add_below_viewport(context, context.window):
            if not open_window(context):
                self.report({'WARNING'}, "No room for a Material Manager")
                return {'CANCELLED'}
        return {'FINISHED'}


class C4DMM_OT_open_window(Operator):
    bl_idname = "c4dmm.open_window"
    bl_label = "Material Manager (New Window)"
    bl_description = "Open a Material Manager in its own window"

    def execute(self, context):
        if not open_window(context):
            return {'CANCELLED'}
        return {'FINISHED'}


classes = (
    C4DMM_OT_click,
    C4DMM_OT_double_click,
    C4DMM_OT_context_menu,
    C4DMM_OT_scroll,
    C4DMM_OT_zoom,
    C4DMM_OT_pan,
    C4DMM_OT_hover,
    C4DMM_OT_hover_clear,
    C4DMM_OT_select_all,
    C4DMM_OT_new,
    C4DMM_OT_duplicate,
    C4DMM_OT_delete,
    C4DMM_OT_rename,
    C4DMM_OT_edit,
    C4DMM_OT_apply,
    C4DMM_OT_select_objects,
    C4DMM_OT_remove_unused,
    C4DMM_OT_rerender,
    C4DMM_OT_load,
    C4DMM_OT_swallow,
    C4DMM_OT_show,
    C4DMM_OT_add_to_layout,
    C4DMM_OT_open_window,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
