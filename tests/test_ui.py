"""UI test of the C4D Material Manager with simulated mouse and keyboard input.

Run through tests/run_tests.py, or directly:
    blender --factory-startup --enable-event-simulate --python tests/test_ui.py -- <out_dir>

Opens a Blender window, drives the Material Manager with simulated events and writes
<out_dir>/results.json plus screenshots.  Blender quits when done.  When the C4D Object
Manager is checked out next to this repository, it is loaded too (integration tests).
"""
import faulthandler
import json
import os
import sys
import time
import traceback

import bmesh
import bpy
from bpy_extras import view3d_utils
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _load import load_addon, load_object_manager  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT = (argv[0] if argv else os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")).rstrip("/\\") + "/"
os.makedirs(OUT, exist_ok=True)
# Watchdog: if Blender stops responding for 60 s, write every Python thread's stack to hang.txt.
HANG = open(OUT + "hang.txt", "w")
faulthandler.dump_traceback_later(60, exit=False, file=HANG)

om = load_object_manager()
if om is not None:
    om.register()
mm = load_addon()
from c4d_material_manager import editor, previews, model, prefs  # noqa: E402
from c4d_material_manager import layout as L  # noqa: E402

mm.register()

RESULTS = []
LOG = []
P = prefs._Defaults


def check(name, cond, info=""):
    RESULTS.append({"test": name, "ok": bool(cond), "info": str(info)})
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(info) if info else ""))


wm = bpy.context.window_manager
win = wm.windows[0]


def mats():
    return bpy.data.materials


def mm_area():
    for a in win.screen.areas:
        if a.type == 'TEXT_EDITOR' and model.is_mm_space(a.spaces.active):
            return a
    return None


def om_area():
    for a in win.screen.areas:
        if a.type == 'TEXT_EDITOR' and model.is_om_space(a.spaces.active):
            return a
    return None


def region(a, kind='WINDOW'):
    return next(r for r in a.regions if r.type == kind)


def v3d_area():
    return max((a for a in win.screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height)


def lay():
    return L.area_state(mm_area()).last


def shown():
    return [m.name for m in lay().mats]


def swatch_xy(name, part="swatch"):
    la = lay()
    reg = region(mm_area())
    for i, m in enumerate(la.mats):
        if m.name == name:
            if part == "swatch":
                x0, y0, x1, y1 = L.swatch_rect(la, i)
            else:
                x0, y0, x1, y1 = L.name_rect(la, i)
            return int(reg.x + (x0 + x1) / 2), int(reg.y + (y0 + y1) / 2)
    raise KeyError(name + " not shown; shown=" + str(shown()))


def empty_xy():
    reg = region(mm_area())
    return int(reg.x + reg.width * 0.75), int(reg.y + 12)


def world_xy(co):
    a = v3d_area()
    reg = region(a)
    p = view3d_utils.location_3d_to_region_2d(reg, reg.data, co)
    return int(reg.x + p.x), int(reg.y + p.y)


def ev(t, v, xy, **kw):
    win.event_simulate(type=t, value=v, x=xy[0], y=xy[1], **kw)


def click(xy, **mods):
    ev('MOUSEMOVE', 'NOTHING', xy, **mods)
    ev('LEFTMOUSE', 'PRESS', xy, **mods)
    ev('LEFTMOUSE', 'RELEASE', xy, **mods)


def drag(a, b, steps=8, **mods):
    ev('MOUSEMOVE', 'NOTHING', a, **mods)
    ev('LEFTMOUSE', 'PRESS', a, **mods)
    for i in range(1, steps + 1):
        p = (int(a[0] + (b[0] - a[0]) * i / steps), int(a[1] + (b[1] - a[1]) * i / steps))
        ev('MOUSEMOVE', 'NOTHING', p, **mods)
    ev('LEFTMOUSE', 'RELEASE', b, **mods)


def key(t, xy, **mods):
    ev('MOUSEMOVE', 'NOTHING', xy)
    ev(t, 'PRESS', xy, **mods)
    ev(t, 'RELEASE', xy, **mods)


def shot(name, window=None):
    w = window or win
    path = OUT + name + ".png"
    with bpy.context.temp_override(window=w):
        bpy.ops.screen.screenshot(filepath=path)
    a = mm_area() if w is win else None
    LOG.append({"shot": path, "area": [a.x, a.y, a.width, a.height] if a else None,
                "win": [w.width, w.height]})


def new_mat(name, color):
    m = bpy.data.materials.new(name)
    model.ensure_node_tree(m)
    bsdf = next((n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = color
    m.diffuse_color = color
    return m


def slots(name):
    return [s.material.name if s.material else None for s in bpy.data.objects[name].material_slots]


def steps():
    yield 1.5  # let the timer add the Material Manager

    # ------------------------------------------------------------------ placement
    a = mm_area()
    check("Material Manager added to the Layout workspace", a is not None)
    v = v3d_area()
    check("it sits below the 3D Viewport", a is not None and a.y < v.y and abs(a.x - v.x) < 3,
          (a.x, a.y, a.height, v.x, v.y, v.height) if a else None)
    check("it takes a quarter of the viewport height", a is not None and 0.15 < a.height / (a.height + v.height) < 0.4,
          a.height / (a.height + v.height) if a else None)
    check("screen remembers the placement", bool(win.screen.get("c4dmm_placed")))
    if om is not None:
        check("Object Manager and Material Manager coexist", om_area() is not None)
    hosts = bpy.types.TEXT_HT_header.__dict__.get("_c4d_header_hosts", {})
    check("header dispatcher knows the Material Manager", model.MM_TEXT_NAME in hosts, list(hosts))

    # ------------------------------------------------------------------ scene
    scn = bpy.context.scene
    cube = bpy.data.objects["Cube"]
    cube.data.materials.clear()
    bpy.data.materials.remove(bpy.data.materials["Material"])
    for name, col in (("Red", (0.8, 0.05, 0.05, 1)), ("Green", (0.05, 0.7, 0.1, 1)),
                      ("Blue", (0.05, 0.15, 0.8, 1)), ("Gold", (0.9, 0.6, 0.1, 1)),
                      ("Wood", (0.4, 0.22, 0.08, 1)), ("SlotA", (0.5, 0.5, 0.5, 1)),
                      ("SlotB", (0.9, 0.9, 0.9, 1))):
        new_mat(name, col)
    me = bpy.data.meshes.new("DuoMesh")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    for f in bm.faces:
        f.material_index = 1 if f.normal.z > 0.5 else 0
    bm.to_mesh(me)
    bm.free()
    duo = bpy.data.objects.new("Duo", me)
    scn.collection.objects.link(duo)
    duo.location = (3.5, 0, 0)
    me.materials.append(bpy.data.materials["SlotA"])
    me.materials.append(bpy.data.materials["SlotB"])
    va = v3d_area()
    with bpy.context.temp_override(window=win, area=va, region=region(va)):
        bpy.ops.view3d.view_all()
    yield 1.0
    check("new materials are kept (fake user)", all(bpy.data.materials[n].use_fake_user for n in ("Red", "Gold")))
    new_mat("Zebra", (0.1, 0.1, 0.1, 1))
    yield 0.6
    check("newest material listed first", shown()[0] == "Zebra", shown())

    # ------------------------------------------------------------------ previews
    t0 = time.monotonic()
    while time.monotonic() - t0 < 12:
        if all(previews.has_preview(m) for m in lay().mats):
            break
        yield 0.5
    have = [m.name for m in lay().mats if previews.has_preview(m)]
    check("previews rendered for every swatch", len(have) == len(lay().mats), have)
    yield 0.4
    shot("01_grid")

    # ------------------------------------------------------------------ selection
    click(empty_xy())  # the first click after startup only closes the splash screen
    yield 0.4
    click(swatch_xy("Red"))
    yield 0.3
    act = model.active_material()
    check("click selects a material", act is not None and act.name == "Red" and len(model.SELECTED) == 1)
    click(swatch_xy("Green"), ctrl=True)
    yield 0.3
    check("Ctrl+click adds to the selection", {m.name for m in model.selected_materials()} == {"Red", "Green"})
    click(empty_xy())
    yield 0.3
    check("click on empty space deselects", not model.SELECTED, model.SELECTED)
    a, b = swatch_xy("Zebra"), swatch_xy("Blue")
    reg = region(mm_area())
    start = (a[0] - lay().S // 2 - 3, min(reg.y + reg.height - 3, a[1] + lay().S))
    drag(start, (b[0], b[1]))
    yield 0.3
    sel = sorted(m.name for m in model.selected_materials())
    check("box select", "Zebra" in sel and "Blue" in sel and len(sel) >= 2, sel)

    # ------------------------------------------------------------------ drag and drop onto objects
    drag(swatch_xy("Gold"), world_xy(cube.matrix_world.translation))
    yield 0.5
    check("drop on an object without material", slots("Cube") == ["Gold"], slots("Cube"))
    shot("02_after_drop")

    top_xy = world_xy(duo.matrix_world.translation + Vector((0, 0, 1.0)))
    side_xy = world_xy(duo.matrix_world.translation + Vector((0, -1.0, -0.3)))
    drag(swatch_xy("Blue"), top_xy)
    yield 0.5
    check("drop replaces only the slot of the face under the mouse", slots("Duo") == ["SlotA", "Blue"], slots("Duo"))
    drag(swatch_xy("Wood"), side_xy)
    yield 0.5
    check("drop on another face changes that slot", slots("Duo") == ["Wood", "Blue"], slots("Duo"))
    drag(swatch_xy("Red"), side_xy, ctrl=True)
    yield 0.5
    check("Ctrl+drop gives the whole object the material", slots("Duo") == ["Red", "Red"], slots("Duo"))
    va = v3d_area()
    vreg = region(va)
    sky = (vreg.x + 30, vreg.y + vreg.height - 60)
    drag(swatch_xy("Green"), sky)
    yield 0.5
    check("drop on empty space changes nothing", slots("Cube") == ["Gold"] and slots("Duo") == ["Red", "Red"])

    # Drop while dragging: feedback label.
    ev('MOUSEMOVE', 'NOTHING', swatch_xy("Blue"))
    ev('LEFTMOUSE', 'PRESS', swatch_xy("Blue"))
    tgt = world_xy(cube.matrix_world.translation)
    for i in range(1, 7):
        ev('MOUSEMOVE', 'NOTHING', tgt if i == 6 else (tgt[0] - (6 - i) * 40, tgt[1] - (6 - i) * 20))
    yield 0.4
    from c4d_material_manager.drawing import DRAG
    check("drag shows what the drop will do", DRAG["active"] and DRAG["valid"] and "Cube" in DRAG["label"], DRAG["label"])
    shot("03_dragging")
    ev('ESC', 'PRESS', tgt)
    ev('ESC', 'RELEASE', tgt)
    ev('LEFTMOUSE', 'RELEASE', tgt)
    yield 0.4
    check("Esc cancels the drag", slots("Cube") == ["Gold"] and not DRAG["active"], slots("Cube"))

    # ------------------------------------------------------------------ edit mode: selected faces
    vl = bpy.context.view_layer
    for o in vl.objects:
        o.select_set(False)
    cube.select_set(True)
    vl.objects.active = cube
    with bpy.context.temp_override(window=win, area=va, region=region(va)):
        bpy.ops.object.mode_set(mode='EDIT')
        bm = bmesh.from_edit_mesh(cube.data)
        for f in bm.faces:
            f.select_set(False)
        for f in bm.faces:
            if f.normal.z > 0.5:
                f.select_set(True)
        bmesh.update_edit_mesh(cube.data)
    yield 0.4
    check("Edit Mode face selection is seen", model.has_selected_faces(cube), cube.data.total_face_sel)
    drag(swatch_xy("Green"), world_xy(cube.matrix_world.translation))
    yield 0.5
    with bpy.context.temp_override(window=win, area=va, region=region(va)):
        bpy.ops.object.mode_set(mode='OBJECT')
    yield 0.3
    me = cube.data
    top_idx = [p.material_index for p in me.polygons if p.normal.z > 0.5]
    other_idx = {p.material_index for p in me.polygons if p.normal.z <= 0.5}
    ok = (slots("Cube") == ["Gold", "Green"] and top_idx == [1] and other_idx == {0})
    check("in Edit Mode the selected faces get the material", ok, (slots("Cube"), top_idx, other_idx))

    # ------------------------------------------------------------------ Object Manager integration
    if om is not None and om_area() is not None:
        from c4d_object_manager import layout as OL
        ost = OL.area_state(om_area())
        olay = ost.last
        oreg = region(om_area())
        row_i = next(i for i, r in enumerate(olay.rows) if r.obj.name == "Duo")
        top_y = OL.row_top(olay, row_i)
        target = (int(oreg.x + OL.name_x(olay, olay.rows[row_i]) + 15), int(oreg.y + top_y - olay.row_h / 2))
        duo.active_material_index = 1
        drag(swatch_xy("Wood"), target)
        yield 0.5
        check("drop on an Object Manager row sets the active slot", slots("Duo") == ["Red", "Wood"], slots("Duo"))
        olay = OL.area_state(om_area()).last
        tag_target = (int(oreg.x + olay.tags_x + olay.tag_w * 0.5), int(oreg.y + top_y - olay.row_h / 2))
        drag(swatch_xy("Blue"), tag_target)
        yield 0.5
        check("drop on an Object Manager material tag sets that slot", slots("Duo") == ["Blue", "Wood"], slots("Duo"))

    # ------------------------------------------------------------------ material editor window
    n_win = len(wm.windows)
    model.select_only([bpy.data.materials["Gold"]], active=bpy.data.materials["Gold"])
    a = mm_area()
    xy = swatch_xy("Gold")
    reg = region(a)
    ev('MOUSEMOVE', 'NOTHING', xy)

    class _E:
        mouse_region_x = xy[0] - reg.x
        mouse_region_y = xy[1] - reg.y
    from c4d_material_manager.operators import C4DMM_OT_double_click
    with bpy.context.temp_override(window=win, area=a, region=reg):
        C4DMM_OT_double_click.invoke(None, bpy.context, _E)
    yield 1.0
    ewin = editor.editor_window()
    check("double-click opens the Material Editor window", ewin is not None and len(wm.windows) == n_win + 1)
    if ewin is not None:
        types = sorted(ar.type for ar in ewin.screen.areas)
        check("editor window = Properties + Shader Editor", types == ['NODE_EDITOR', 'PROPERTIES'], types)
        node = next((ar for ar in ewin.screen.areas if ar.type == 'NODE_EDITOR'), None)
        check("Shader Editor shows the material's nodes",
              node is not None and node.spaces.active.node_tree == bpy.data.materials["Gold"].node_tree)
        check("Properties shows the material", editor.pinned_material() == bpy.data.materials["Gold"])
        shot("04_editor", window=ewin)
        click(swatch_xy("Blue"))
        yield 0.6
        check("editor follows the clicked material", editor.pinned_material() == bpy.data.materials["Blue"])
        # Editing an unused material re-renders its preview.
        blue = bpy.data.materials["Blue"]
        objs = model.objects_using(bpy.context.scene, blue)
        for o in objs:
            for s in o.material_slots:
                if s.material == blue:
                    s.material = bpy.data.materials["Wood"]
        yield 0.6
        sig0 = previews.ENTRIES[blue.session_uid].sig
        bsdf = next(n for n in blue.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        bsdf.inputs["Base Color"].default_value = (1.0, 1.0, 0.0, 1.0)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 6 and previews.ENTRIES[blue.session_uid].sig == sig0:
            yield 0.4
        check("editing an unused material updates its swatch", previews.ENTRIES[blue.session_uid].sig != sig0)
        with bpy.context.temp_override(window=ewin):
            bpy.ops.wm.window_close()
        yield 0.5
        check("editor window closes", editor.editor_window() is None and len(wm.windows) == n_win)

    # ------------------------------------------------------------------ rename popup, new, delete, duplicate
    a = mm_area()
    reg = region(a)
    nxy = swatch_xy("Red", part="name")

    class _N:
        mouse_region_x = nxy[0] - reg.x
        mouse_region_y = nxy[1] - reg.y
    with bpy.context.temp_override(window=win, area=a, region=reg):
        C4DMM_OT_double_click.invoke(None, bpy.context, _N)
    yield 0.5
    shot("05_rename")
    key('ESC', nxy)
    yield 0.3

    exy = empty_xy()

    class _X:
        mouse_region_x = exy[0] - reg.x
        mouse_region_y = exy[1] - reg.y
    n = len(mats())
    with bpy.context.temp_override(window=win, area=a, region=reg):
        C4DMM_OT_double_click.invoke(None, bpy.context, _X)
    yield 0.5
    act = model.active_material()
    check("double-click on empty space creates a material", len(mats()) == n + 1 and act is not None
          and shown()[0] == act.name, (len(mats()), act.name if act else None))
    new_name = act.name if act else ""
    key('DEL', swatch_xy(shown()[1]))  # mouse over the Material Manager; deletes the selection
    yield 0.4
    check("Del deletes the selected material", new_name not in mats(), new_name)
    key('Z', swatch_xy(shown()[1]), ctrl=True)
    yield 0.6
    check("undo brings it back", new_name in mats())
    click(swatch_xy("Gold"))
    yield 0.2
    key('D', swatch_xy("Gold"), ctrl=True)
    yield 0.4
    check("Ctrl+D duplicates", "Gold.001" in mats() and shown()[0] == "Gold.001", shown()[:3])

    # ------------------------------------------------------------------ keys don't type into the hidden text
    for k in ('Q', 'W', 'E', 'TAB', 'RET'):
        key(k, empty_xy())
    yield 0.3
    text = bpy.data.texts.get(model.MM_TEXT_NAME)
    check("typing over the Material Manager leaves the hidden text empty",
          text is not None and len(text.lines) == 1 and not text.lines[0].body)

    # ------------------------------------------------------------------ context menu
    ev('MOUSEMOVE', 'NOTHING', swatch_xy("Wood"))
    ev('RIGHTMOUSE', 'PRESS', swatch_xy("Wood"))
    ev('RIGHTMOUSE', 'RELEASE', swatch_xy("Wood"))
    yield 0.5
    shot("06_context_menu")
    key('ESC', swatch_xy("Wood"))
    yield 0.3

    # ------------------------------------------------------------------ hover tooltip
    ev('MOUSEMOVE', 'NOTHING', swatch_xy("Wood"))
    ev('MOUSEMOVE', 'NOTHING', (swatch_xy("Wood")[0] + 2, swatch_xy("Wood")[1]))
    yield 1.2
    check("hovering shows a tooltip", L.area_state(mm_area()).tip)
    shot("07_tooltip")

    # ------------------------------------------------------------------ apply / select objects / remove unused
    cube, duo = bpy.data.objects["Cube"], bpy.data.objects["Duo"]  # undo replaced the data
    vl = bpy.context.view_layer
    for o in vl.objects:
        o.select_set(False)
    cube.select_set(True)
    duo.select_set(True)
    click(swatch_xy("Red"))
    yield 0.2
    a = mm_area()
    with bpy.context.temp_override(window=win, area=a, region=region(a)):
        bpy.ops.c4dmm.apply(mode='ALL')
    yield 0.3
    check("Apply to selected objects (all slots)", slots("Cube") == ["Red", "Red"] and slots("Duo") == ["Red", "Red"],
          (slots("Cube"), slots("Duo")))
    for o in vl.objects:
        o.select_set(False)
    with bpy.context.temp_override(window=win, area=a, region=region(a)):
        bpy.ops.c4dmm.select_objects()
    yield 0.3
    check("Select objects using material", {o.name for o in bpy.context.selected_objects} == {"Cube", "Duo"},
          [o.name for o in bpy.context.selected_objects])
    n = len(mats())
    with bpy.context.temp_override(window=win, area=a, region=region(a)):
        bpy.ops.c4dmm.remove_unused()
    yield 0.4
    check("Remove unused materials keeps used ones", "Red" in mats() and "Gold" not in mats() and len(mats()) < n,
          sorted(m.name for m in mats()))

    # ------------------------------------------------------------------ search, zoom, list view
    for name, col in (("Brushed Steel", (0.6, 0.6, 0.65, 1)), ("Concrete", (0.5, 0.5, 0.48, 1))):
        new_mat(name, col)
    yield 0.5
    wm.c4dmm.filter_text = "stee"
    yield 0.3
    check("search filters the swatches", shown() == ["Brushed Steel"], shown())
    wm.c4dmm.filter_text = ""
    yield 0.3
    size0 = P.swatch_size
    key('WHEELUPMOUSE', empty_xy(), ctrl=True)
    yield 0.3
    check("Ctrl+Wheel makes the swatches bigger", P.swatch_size > size0, (size0, P.swatch_size))
    shot("08_bigger")
    P.swatch_size = 72
    P.view_mode = 'LIST'
    model.redraw_mm()
    yield 0.6
    check("list view", lay().list_mode and lay().cols == 1)
    shot("09_list")
    P.view_mode = 'GRID'
    model.redraw_mm()
    yield 0.3

    # ------------------------------------------------------------------ many materials
    for i in range(500):
        bpy.data.materials.new("Perf_%03d" % i)
    yield 0.5
    a = mm_area()
    t0 = time.perf_counter()
    for _ in range(5):
        L.compute(bpy.context, a, region(a))
    t_layout = (time.perf_counter() - t0) / 5 * 1000
    check("layout of 500+ materials is fast (<30 ms)", t_layout < 30, "%.1f ms" % t_layout)
    key('WHEELDOWNMOUSE', empty_xy())
    key('WHEELDOWNMOUSE', empty_xy())
    yield 0.5
    check("mouse wheel scrolls", L.area_state(mm_area()).scroll > 0)
    def on_screen():
        by_uid = model.materials_by_uid()
        return [by_uid[u] for u in L.area_state(mm_area()).visible if u in by_uid]
    t0 = time.monotonic()
    while time.monotonic() - t0 < 15:
        if all(previews.has_preview(m) for m in on_screen()):
            break
        yield 0.5
    vis = on_screen()
    check("previews of scrolled-in swatches render", vis and all(previews.has_preview(m) for m in vis),
          "%d/%d in %.1f s" % (sum(previews.has_preview(m) for m in vis), len(vis), time.monotonic() - t0))
    shot("10_many")

    # ------------------------------------------------------------------ disable
    mm.unregister()
    yield 0.5
    check("disabling removes the Material Manager area", mm_area() is None)
    check("disabling frees the screen flag", not win.screen.get("c4dmm_placed"))
    hosts = bpy.types.TEXT_HT_header.__dict__.get("_c4d_header_hosts")
    if om is not None:
        check("Object Manager header still works", hosts is not None and model.OM_TEXT_NAME in hosts
              and model.MM_TEXT_NAME not in hosts)
    else:
        check("Text Editor header restored", hosts is None)
    shot("11_disabled")


GEN = steps()


def tick():
    faulthandler.dump_traceback_later(60, exit=False, file=HANG)
    try:
        delay = next(GEN)
        return delay
    except StopIteration:
        pass
    except Exception:
        RESULTS.append({"test": "EXCEPTION", "ok": False, "info": traceback.format_exc()})
        traceback.print_exc()
    faulthandler.cancel_dump_traceback_later()
    json.dump({"results": RESULTS, "log": LOG}, open(OUT + "results.json", "w"), indent=1)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(tick, first_interval=0.5)
