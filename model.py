# SPDX-License-Identifier: GPL-3.0-or-later
"""Materials, selection, usage and material assignment for the Material Manager.

* Materials are listed newest first (C4D) using ``Material.c4dmm_order``, a number given
  to every material that appears while the add-on runs (created, imported, appended).
* The Material Manager's selection is its own (Blender has no material selection) and is
  kept by ``session_uid`` so it survives undo.
"""

import re

import bmesh
import bpy
from bpy.props import IntProperty

MM_TEXT_NAME = ".Material Manager"
OM_TEXT_NAME = ".Object Manager"

GEOMETRY_TYPES = {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META', 'VOLUME', 'POINTCLOUD', 'CURVES'}
PENCIL_TYPES = {'GREASEPENCIL', 'GPENCIL'}


# --------------------------------------------------------------------------------------
# Material Manager areas
# --------------------------------------------------------------------------------------

def is_mm_space(space):
    try:
        return (
            space is not None
            and space.type == 'TEXT_EDITOR'
            and space.text is not None
            and space.text.name == MM_TEXT_NAME
        )
    except ReferenceError:
        return False


def is_om_space(space):
    try:
        return (
            space is not None
            and space.type == 'TEXT_EDITOR'
            and space.text is not None
            and space.text.name == OM_TEXT_NAME
        )
    except ReferenceError:
        return False


def mm_text(create=True):
    text = bpy.data.texts.get(MM_TEXT_NAME)
    if text is None and create:
        text = bpy.data.texts.new(MM_TEXT_NAME)
        text.use_fake_user = True
    return text


def make_mm_area(area):
    """Turn ``area`` into a Material Manager (a Text Editor showing the hidden MM text)."""
    area.type = 'TEXT_EDITOR'
    space = area.spaces.active
    space.text = mm_text()
    space.show_line_numbers = False
    space.show_syntax_highlight = False
    space.show_word_wrap = False
    space.show_margin = False
    space.show_line_highlight = False
    space.show_region_footer = False
    space.show_region_ui = False
    area.tag_redraw()


def iter_mm_areas():
    wm = bpy.context.window_manager
    if wm is None:
        return
    for win in wm.windows:
        screen = win.screen
        if screen is None:
            continue
        for area in screen.areas:
            if area.type == 'TEXT_EDITOR' and is_mm_space(area.spaces.active):
                yield win, area


def screen_has_mm(screen):
    return any(a.type == 'TEXT_EDITOR' and is_mm_space(a.spaces.active) for a in screen.areas)


def redraw_mm():
    for _win, area in iter_mm_areas():
        area.tag_redraw()


def clean_mm_text():
    """Text typed or dropped into the hidden text is invisible; keep the text empty anyway."""
    text = bpy.data.texts.get(MM_TEXT_NAME)
    if text is not None and text.library is None:
        if len(text.lines) > 1 or text.lines[0].body:
            text.clear()


# --------------------------------------------------------------------------------------
# Material list
# --------------------------------------------------------------------------------------

_num_re = re.compile(r"(\d+)")


def natural_key(name):
    return [int(t) if t.isdigit() else t for t in _num_re.split(name.lower())]


def is_vray(mat):
    try:
        return bool(mat.vray.is_vray_class)
    except AttributeError:
        return False


def is_pencil(mat):
    return bool(getattr(mat, "is_grease_pencil", False))


def material_list(prefs, filter_text=""):
    mats = [m for m in bpy.data.materials if prefs.show_grease_pencil or not is_pencil(m)]
    if filter_text:
        f = filter_text.lower()
        mats = [m for m in mats if f in m.name.lower()]
    if prefs.sort_mode == 'NAME':
        mats.sort(key=lambda m: natural_key(m.name))
    else:
        mats.sort(key=lambda m: (-m.c4dmm_order, natural_key(m.name)))
    return mats


def materials_by_uid():
    return {m.session_uid: m for m in bpy.data.materials}


def real_users(mat):
    return mat.users - (1 if mat.use_fake_user else 0)


class NewMaterialWatcher:
    """Gives new materials a 'newest' order and (optionally) a fake user, like C4D keeps them."""

    def __init__(self):
        self.known = None
        self.count = -1

    def reset(self):
        self.known = None
        self.count = -1

    def update(self, keep_unused):
        mats = bpy.data.materials
        if self.known is not None and len(mats) == self.count:
            return False
        uids = {m.session_uid for m in mats}
        if self.known is None:
            self.known, self.count = uids, len(mats)
            return False
        new = [m for m in mats if m.session_uid not in self.known]
        self.known, self.count = uids, len(mats)
        if not new:
            return False
        top = max((m.c4dmm_order for m in mats), default=0)
        # A batch (an import) is listed in name order, above everything older.
        for i, m in enumerate(sorted(new, key=lambda m: natural_key(m.name), reverse=True)):
            if m.library is not None:
                continue
            m.c4dmm_order = top + 1 + i
            if keep_unused and not m.use_fake_user and not is_pencil(m):
                m.use_fake_user = True
        return True

    def forget(self):
        """Call after the add-on itself created materials (they are already ordered)."""
        self.known = {m.session_uid for m in bpy.data.materials}
        self.count = len(bpy.data.materials)


WATCHER = NewMaterialWatcher()


def make_newest(mat, keep_unused=True):
    top = max((m.c4dmm_order for m in bpy.data.materials), default=0)
    if mat.library is None:
        mat.c4dmm_order = top + 1
        if keep_unused and not mat.use_fake_user:
            mat.use_fake_user = True


def ensure_node_tree(mat):
    if mat.node_tree is None:
        try:
            mat.use_nodes = True
        except (AttributeError, TypeError):
            pass
    return mat.node_tree


# --------------------------------------------------------------------------------------
# Selection (by session_uid)
# --------------------------------------------------------------------------------------

SELECTED = set()
ACTIVE = [None]
REVEAL = [None]   # session_uid to scroll into view on the next draw


def is_selected(mat):
    return mat.session_uid in SELECTED


def is_active(mat):
    return ACTIVE[0] == mat.session_uid


def set_selected(mat, state):
    if state:
        SELECTED.add(mat.session_uid)
    else:
        SELECTED.discard(mat.session_uid)


def select_only(mats, active=None):
    SELECTED.clear()
    for m in mats:
        SELECTED.add(m.session_uid)
    if active is not None:
        ACTIVE[0] = active.session_uid
        SELECTED.add(active.session_uid)


def clear_selection():
    SELECTED.clear()


def active_material():
    uid = ACTIVE[0]
    if uid is None:
        return None
    for m in bpy.data.materials:
        if m.session_uid == uid:
            return m
    return None


def selected_materials():
    return [m for m in bpy.data.materials if m.session_uid in SELECTED]


def prune_selection():
    existing = {m.session_uid for m in bpy.data.materials}
    SELECTED.intersection_update(existing)
    if ACTIVE[0] not in existing:
        ACTIVE[0] = None


# --------------------------------------------------------------------------------------
# Usage: which objects use which material
# --------------------------------------------------------------------------------------

_USAGE = {"dirty": True, "scene": None, "map": {}}


def mark_usage_dirty():
    _USAGE["dirty"] = True


def usage(scene):
    """{material session_uid: [objects of ``scene`` that use it]}"""
    key = scene.as_pointer() if scene is not None else None
    if not _USAGE["dirty"] and _USAGE["scene"] == key:
        return _USAGE["map"]
    out = {}
    if scene is not None:
        for ob in scene.objects:
            seen = set()
            for slot in ob.material_slots:
                mat = slot.material
                if mat is not None and mat.session_uid not in seen:
                    seen.add(mat.session_uid)
                    out.setdefault(mat.session_uid, []).append(ob)
    _USAGE.update(dirty=False, scene=key, map=out)
    return out


def used_by_selection(context):
    uids = set()
    for ob in context.selected_objects:
        for slot in ob.material_slots:
            if slot.material is not None:
                uids.add(slot.material.session_uid)
    return uids


# --------------------------------------------------------------------------------------
# Assigning materials
# --------------------------------------------------------------------------------------

def accepts(ob, mat):
    """Can ``mat`` go on ``ob``?"""
    if ob is None or ob.data is None or not hasattr(ob.data, "materials"):
        return False
    pencil = ob.type in PENCIL_TYPES
    if pencil != is_pencil(mat):
        return False
    return pencil or ob.type in GEOMETRY_TYPES


def slot_text(ob, index):
    if index < 0 or index >= len(ob.material_slots):
        return "new slot"
    mat = ob.material_slots[index].material
    label = "slot %d" % (index + 1)
    return label + (" (%s)" % mat.name if mat is not None else " (empty)")


def has_selected_faces(ob):
    return ob.type == 'MESH' and ob.mode == 'EDIT' and ob.data.total_face_sel > 0


def describe(ob, mode, slot=-1):
    """Text shown while dragging: what a drop would change."""
    if mode == 'FACES':
        return "%s → selected faces" % ob.name
    if mode == 'ALL' and len(ob.material_slots) > 1:
        return "%s → all %d slots" % (ob.name, len(ob.material_slots))
    if not ob.material_slots:
        return "%s" % ob.name
    if mode == 'ACTIVE':
        slot = ob.active_material_index
    if mode == 'ALL':
        slot = 0
    if len(ob.material_slots) == 1 and 0 <= slot:
        return "%s" % ob.name
    return "%s → %s" % (ob.name, slot_text(ob, slot))


def assign(ob, mat, mode, slot=-1):
    """Put ``mat`` on ``ob``.

    mode 'SLOT'   - the slot ``slot`` (a new slot when out of range)
         'ACTIVE' - the active slot
         'ALL'    - every slot (the whole object)
         'FACES'  - the selected faces (mesh in Edit Mode)
    Objects without material slots get one slot in every mode.
    """
    if mode == 'FACES':
        return assign_faces(ob, mat)
    slots = ob.material_slots
    if len(slots) == 0:
        ob.data.materials.append(mat)
        return True
    if mode == 'ALL':
        for s in slots:
            s.material = mat
        return True
    if mode == 'ACTIVE':
        slot = ob.active_material_index
    if 0 <= slot < len(slots):
        slots[slot].material = mat
    else:
        ob.data.materials.append(mat)
    return True


def assign_faces(ob, mat):
    """Assign ``mat`` to the selected faces of a mesh in Edit Mode (adding a slot if needed)."""
    if not has_selected_faces(ob):
        return False
    slots = ob.material_slots
    index = next((i for i, s in enumerate(slots) if s.material == mat), -1)
    if index < 0:
        if len(slots) == 0:
            # Keep the other faces without material, like a C4D polygon selection.
            ob.data.materials.append(None)
        ob.data.materials.append(mat)
        index = len(ob.material_slots) - 1
    me = ob.data
    bm = bmesh.from_edit_mesh(me)
    for f in bm.faces:
        if f.select:
            f.material_index = index
    bmesh.update_edit_mesh(me)
    return True


def objects_using(scene, mat):
    return list(usage(scene).get(mat.session_uid, ()))


# --------------------------------------------------------------------------------------
# Properties
# --------------------------------------------------------------------------------------

def register_props():
    bpy.types.Material.c4dmm_order = IntProperty(
        name="Material Manager Order",
        description="Position in the Material Manager (higher = newer, listed first)",
        default=0,
        options={'HIDDEN'},
    )


def unregister_props():
    del bpy.types.Material.c4dmm_order
