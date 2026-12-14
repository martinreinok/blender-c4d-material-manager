# SPDX-License-Identifier: GPL-3.0-or-later
"""Add-on preferences."""

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty

ADDON_ID = __package__


def _redraw(_self, _context):
    from . import model
    model.redraw_mm()


class C4DMM_Preferences(bpy.types.AddonPreferences):
    bl_idname = ADDON_ID

    auto_add_to_layout: BoolProperty(
        name="Add to the Layout workspace",
        description=(
            "Put a Material Manager below the 3D Viewport of the Layout workspace "
            "(once per file; close it if you don't want it, or add it again from the Window menu)"
        ),
        default=True,
    )
    keep_unused: BoolProperty(
        name="Keep materials that no object uses",
        description=(
            "Cinema 4D behaviour: new materials stay in the file until you delete them. "
            "Blender normally drops unused materials when the file is saved (this sets their Fake User)"
        ),
        default=True,
    )
    sort_mode: EnumProperty(
        name="Sort",
        items=(
            ('NEWEST', "Newest First", "New and imported materials come first, like in Cinema 4D"),
            ('NAME', "By Name", "Alphabetical"),
        ),
        default='NEWEST',
        update=_redraw,
    )
    view_mode: EnumProperty(
        name="View",
        items=(
            ('GRID', "Swatches", "Preview swatches with the name below", 'IMGDISPLAY', 0),
            ('LIST', "List", "One material per row, with the objects that use it", 'LONGDISPLAY', 1),
        ),
        default='GRID',
        update=_redraw,
    )
    swatch_size: IntProperty(
        name="Swatch Size",
        description="Size of the material previews, in pixels at 100% UI scale (Ctrl+Wheel over the Material Manager)",
        default=72, min=32, max=256,
        update=_redraw,
    )
    show_names: BoolProperty(
        name="Show Names",
        default=True,
        update=_redraw,
    )
    show_grease_pencil: BoolProperty(
        name="Show Grease Pencil Materials",
        default=False,
        update=_redraw,
    )
    editor_follows_selection: BoolProperty(
        name="Material Editor follows selection",
        description="An open Material Editor window switches to the material you click in the Material Manager",
        default=True,
    )

    def draw(self, context):
        layout = self.layout
        col = layout.column()
        col.prop(self, "auto_add_to_layout")
        col.prop(self, "keep_unused")
        col.prop(self, "editor_follows_selection")
        col.separator()
        row = col.row()
        row.prop(self, "view_mode", expand=True)
        col.prop(self, "sort_mode")
        col.prop(self, "swatch_size")
        col.prop(self, "show_names")
        col.prop(self, "show_grease_pencil")


class _Defaults:
    auto_add_to_layout = True
    keep_unused = True
    sort_mode = 'NEWEST'
    view_mode = 'GRID'
    swatch_size = 72
    show_names = True
    show_grease_pencil = False
    editor_follows_selection = True


def get_prefs():
    try:
        addon = bpy.context.preferences.addons.get(ADDON_ID)
    except AttributeError:
        addon = None
    if addon is None or addon.preferences is None:
        return _Defaults
    return addon.preferences


def prefs_owner(context):
    """The preferences as an RNA struct (for layout.prop), or None when not installed as an add-on."""
    addon = context.preferences.addons.get(ADDON_ID)
    return addon.preferences if addon is not None else None


def register():
    bpy.utils.register_class(C4DMM_Preferences)


def unregister():
    bpy.utils.unregister_class(C4DMM_Preferences)
