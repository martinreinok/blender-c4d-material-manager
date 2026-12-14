# C4D Material Manager for Blender

A Cinema 4D style Material Manager for Blender 4.2 and later (tested on 5.3.1).
It shows every material in the file as a spherical preview swatch. Drag a swatch onto an object to apply it.

It works with any material: Blender's own (EEVEE / Cycles), V-Ray materials, and materials imported from
Chaos Cosmos or other asset sites. Previews are rendered by the scene's render engine, so with V-Ray
selected they are V-Ray previews.

![Dragging a material onto the cube](docs/preview.png)

## Install

1. In Blender, open **Edit > Preferences > Get Extensions**.
2. Open the **⌄** menu at the top right and choose **Install from Disk…**.
3. Pick `c4d_material_manager-1.0.1.zip`.

Once it is enabled, a Material Manager appears below the 3D Viewport of the **Layout** workspace, once per file.
If you close it, get it back with **Window > Material Manager**, or open it as a floating window with
**Window > Material Manager (New Window)**. To turn any other area into one, hover over it, press F3 and run
**Show Material Manager Here**.

It works alongside the [C4D Object Manager](https://gitlab.martinreinok.com/blender/c4d-object-manager).
Use version 1.0.1 or later of the Object Manager.

## Mouse

| Action | What it does |
|---|---|
| Click | Select a material. If the active object has it, that slot becomes active |
| Ctrl+click | Add a material to the selection, or remove it |
| Shift+click | Select a range |
| Drag in empty space | Box select |
| Click in empty space | Deselect all |
| **Drag onto an object in the 3D Viewport** | Apply the material to the part of the object under the mouse (the face's material slot). An object without materials gets it as its only material |
| **Ctrl while dropping** | Apply it to the whole object (every slot) |
| **Drop in Edit Mode** | Apply it to the selected faces only (a slot is added if needed) |
| Drop on an Object Manager row | Apply it to the object's active slot |
| Drop on a material tag in the Object Manager | Replace that tag's material |
| Esc or right-click while dragging | Cancel |
| Double-click a swatch | Open the Material Editor: a window with the material's settings and its node tree |
| Double-click a name | Rename |
| Double-click empty space | New material |
| Right-click | Context menu |
| Ctrl+wheel, Numpad + / − | Bigger or smaller swatches |
| Wheel, middle-drag | Scroll |

While you drag, the swatch and a label follow the mouse. The label says what the drop will change, for example "Duo → slot 2 (Wood)".

## Keys (mouse over the Material Manager)

| Key | Action |
|---|---|
| Ctrl+N | New material (a V-Ray material when the scene renders with V-Ray) |
| Del / Backspace / X | Delete the selected materials |
| Ctrl+D / Shift+D | Duplicate |
| Enter / F2 | Rename |
| Ctrl+A or A / Ctrl+Shift+A or Alt+A / Ctrl+I | Select all / deselect all / invert |
| Home | Scroll to the top |
| Ctrl+Z | Undo, as usual |

## Menus

* **Create:** New Material, Load Materials… (from another .blend file), Chaos Cosmos Browser… (when V-Ray is installed), Remove Unused Materials.
* **Edit:** edit, rename, duplicate, delete, select all or none, Apply to Selected Objects, Select Objects Using Material.
* **View:** grid or list, sort (newest first or by name), swatch size, names, Re-render All Previews.

The header also has a **Search** field, and the **Cosmos** button when V-Ray is installed.

In the swatches, a small orange dot marks the materials of the selected objects. **V** marks a V-Ray material, and **L** a material linked from another file.
Hover over a swatch to see which objects use it.

## Notes on Blender differences

* **Materials are kept, as in C4D.** Blender normally deletes a material that no object uses when you save. The Material Manager turns on each material's "fake user" so it stays. To turn this off, untick **Keep materials that no object uses** in the add-on's preferences. Use **Create > Remove Unused Materials** to clean up.
* **Materials sit on slots, not tags.** A Blender object has material slots, and faces point at a slot. Dropping on a face replaces the material of that face's slot. That is the C4D "selection tag" idea.
* **Previews.** Blender renders previews in the background with the scene's render engine, a few per second. Used materials update automatically when you edit them. An unused material updates while it is open in the Material Editor. Otherwise use **Re-render Preview** in the context menu.
* **Chaos Cosmos.** Import with V-Ray's Cosmos Browser as usual. Imported materials appear at the front of the Material Manager. Cosmos assets can't be dropped onto the Material Manager itself.
* **How it works.** Blender's Python API cannot create new editor types, so the Material Manager is drawn inside a Text Editor area that shows an empty, hidden text called `.Material Manager`. If you disable the add-on, those areas close.

## Development

Build the installable zip with Blender's extension tool (tests and docs are excluded):

```
mkdir dist
blender --command extension build --source-dir . --output-dir dist
```

Run the UI test. It drives a real Blender window with simulated input for about a minute; don't use that window while it runs.
If the C4D Object Manager is checked out next to this folder, the test loads it too and checks dropping onto it.

```
python tests/run_tests.py "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"
```
