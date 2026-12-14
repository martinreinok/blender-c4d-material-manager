# SPDX-License-Identifier: GPL-3.0-or-later
"""C4D Material Manager: a Cinema 4D style Material Manager for Blender.

* every material of the file as a preview swatch (rendered by the scene's render engine,
  so V-Ray / Chaos Cosmos materials look like V-Ray materials);
* drag a swatch onto an object in the 3D Viewport (or the C4D Object Manager) to give it
  the material; the part under the mouse gets it, hold Ctrl for the whole object; in Edit
  Mode the selected faces get it;
* double-click a swatch for the Material Editor window, the name to rename it, empty
  space for a new material; Del, Ctrl+D, Ctrl+N and more (see README.md).
"""

from . import drawing, handlers, keymap, model, operators, prefs, ui


def register():
    model.register_props()
    prefs.register()
    operators.register()
    ui.register()
    drawing.register()
    keymap.register()
    handlers.register()


def unregister():
    handlers.unregister()
    keymap.unregister()
    drawing.unregister()
    ui.unregister()
    operators.unregister()
    prefs.unregister()
    model.unregister_props()
