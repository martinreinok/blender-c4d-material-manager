# SPDX-License-Identifier: GPL-3.0-or-later
"""Header, menus and popups of the Material Manager."""

import bpy
from bpy.props import PointerProperty, StringProperty
from bpy.types import Menu, Panel, PropertyGroup

from . import header_host
from . import layout as L
from . import model, previews
from .operators import MENU, RENAME, vray_engine, vray_op
from .prefs import prefs_owner


def _redraw(_self, _context):
    model.redraw_mm()


class C4DMM_Settings(PropertyGroup):
    filter_text: StringProperty(
        name="Search",
        description="Show only materials whose name contains this text",
        default="",
        options={'TEXTEDIT_UPDATE'},
        update=_redraw,
    )


def _new_label(context):
    return "New V-Ray Material" if vray_engine(context) and vray_op("new_material") else "New Material"


def draw_create_items(layout, context):
    layout.operator("c4dmm.new", text=_new_label(context), icon='MATERIAL')
    layout.operator("c4dmm.load", icon='APPEND_BLEND')
    if vray_op("open_cosmos_browser"):
        layout.operator("vray.open_cosmos_browser", text="Chaos Cosmos Browser…", icon='WORLD')
    layout.separator()
    layout.operator("c4dmm.remove_unused", icon='TRASH')


def draw_material_items(layout):
    layout.operator("c4dmm.apply", text="Apply to Selected Objects").mode = 'ACTIVE'
    layout.operator("c4dmm.apply", text="Apply to Selected Objects (All Slots)").mode = 'ALL'
    layout.operator("c4dmm.select_objects", icon='RESTRICT_SELECT_OFF')


class C4DMM_MT_create(Menu):
    bl_label = "Create"

    def draw(self, context):
        draw_create_items(self.layout, context)


class C4DMM_MT_edit(Menu):
    bl_label = "Edit"

    def draw(self, context):
        layout = self.layout
        layout.operator("c4dmm.edit", icon='NODETREE')
        layout.operator("c4dmm.rename")
        layout.operator("c4dmm.duplicate", text="Duplicate", icon='DUPLICATE')
        layout.operator("c4dmm.delete", text="Delete", icon='TRASH')
        layout.separator()
        draw_material_items(layout)
        layout.separator()
        layout.operator("c4dmm.select_all", text="Select All").action = 'SELECT'
        layout.operator("c4dmm.select_all", text="Deselect All").action = 'DESELECT'
        layout.operator("c4dmm.select_all", text="Invert Selection").action = 'INVERT'


class C4DMM_MT_view(Menu):
    bl_label = "View"

    def draw(self, context):
        layout = self.layout
        prefs = prefs_owner(context)
        if prefs is not None:
            layout.prop(prefs, "view_mode", expand=True)
            layout.separator()
            layout.prop(prefs, "sort_mode", expand=True)
            layout.separator()
            layout.prop(prefs, "swatch_size")
            layout.prop(prefs, "show_names")
            layout.prop(prefs, "show_grease_pencil")
            layout.separator()
        layout.operator("c4dmm.rerender", text="Re-render All Previews", icon='FILE_REFRESH').all = True
        layout.separator()
        if prefs is not None:
            layout.prop(prefs, "editor_follows_selection")
        layout.operator("screen.area_dupli", text="Open in New Window", icon='WINDOW')


class C4DMM_MT_context(Menu):
    bl_label = "Material Manager"

    def draw(self, context):
        layout = self.layout
        mat = model.active_material() if MENU["has_mat"] else None
        if mat is None:
            draw_create_items(layout, context)
            return
        layout.operator("c4dmm.edit", text="Edit Material", icon='NODETREE')
        layout.operator("c4dmm.rename", text="Rename", icon='SORTALPHA')
        layout.operator("c4dmm.duplicate", text="Duplicate", icon='DUPLICATE')
        layout.operator("c4dmm.delete", text="Delete", icon='TRASH')
        layout.separator()
        draw_material_items(layout)
        layout.separator()
        layout.operator("c4dmm.rerender", text="Re-render Preview", icon='FILE_REFRESH').all = False
        if mat.library is None:
            layout.prop(mat, "use_fake_user", text="Keep When Unused")
        layout.separator()
        layout.operator("c4dmm.new", text=_new_label(context), icon='MATERIAL')


class C4DMM_PT_rename(Panel):
    bl_space_type = 'TEXT_EDITOR'
    bl_region_type = 'HEADER'
    bl_label = "Rename Material"
    bl_ui_units_x = 14

    def draw(self, context):
        layout = self.layout
        mat = next((m for m in bpy.data.materials if m.session_uid == RENAME["uid"]), None)
        if mat is None:
            layout.label(text="Material not found")
            return
        row = layout.row()
        row.activate_init = True
        row.label(icon='MATERIAL')
        row.prop(mat, "name", text="")


# --------------------------------------------------------------------------------------
# Header of Material Manager areas
# --------------------------------------------------------------------------------------

def draw_mm_header(self, context):
    layout = self.layout
    layout.template_header()
    row = layout.row(align=True)
    row.menu("C4DMM_MT_create")
    row.menu("C4DMM_MT_edit")
    row.menu("C4DMM_MT_view")
    layout.separator_spacer()
    row = layout.row(align=True)
    row.ui_units_x = 8
    row.prop(context.window_manager.c4dmm, "filter_text", text="", icon='VIEWZOOM')
    layout.separator_spacer()
    if vray_op("open_cosmos_browser"):
        layout.operator("vray.open_cosmos_browser", text="Cosmos", icon='WORLD')
    prefs = prefs_owner(context)
    if prefs is not None:
        row = layout.row(align=True)
        row.ui_units_x = 5
        row.prop(prefs, "swatch_size", text="")
        layout.prop(prefs, "view_mode", expand=True, icon_only=True)

    # Invisible: makes Blender render the previews of the visible materials.
    area = context.area
    st = L.STATES.get(area.as_pointer()) if area is not None else None
    if st is not None and st.visible:
        by_uid = model.materials_by_uid()
        mats = [by_uid[u] for u in st.visible if u in by_uid]
        previews.draw_trigger(layout, mats)
        st.triggered = set(st.visible)


def window_menu(self, context):
    layout = self.layout
    layout.separator()
    layout.operator("c4dmm.add_to_layout", icon='MATERIAL')
    layout.operator("c4dmm.open_window", icon='WINDOW')


classes = (
    C4DMM_Settings,
    C4DMM_MT_create,
    C4DMM_MT_edit,
    C4DMM_MT_view,
    C4DMM_MT_context,
    C4DMM_PT_rename,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.c4dmm = PointerProperty(type=C4DMM_Settings)
    header_host.add(model.MM_TEXT_NAME, draw_mm_header)
    bpy.types.TOPBAR_MT_window.append(window_menu)


def unregister():
    bpy.types.TOPBAR_MT_window.remove(window_menu)
    header_host.remove(model.MM_TEXT_NAME)
    del bpy.types.WindowManager.c4dmm
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
