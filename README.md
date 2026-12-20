# C4D Material Manager for Blender

A Cinema 4D style Material Manager for Blender 4.2+. Shows all materials in the file as preview swatches. Drag one onto an object to apply it. Works with EEVEE, Cycles and V-Ray materials.

![Dragging a material onto the cube](docs/preview.png)

Early version, expect some rough edges.

## Install

Download the zip and install it from **Edit > Preferences > Get Extensions > Install from Disk**.

The Material Manager opens below the 3D Viewport in the Layout workspace. If you close it, reopen it from the **Window** menu.

Unused materials are kept when you save, unlike in stock Blender. You can turn this off in the add-on preferences.

## Build

With Blender 4.2+ installed, run this in the project folder:

```
blender --command extension build
```

This creates the installable zip in the same folder. If `blender` isn't found, use the full path to the Blender executable.
