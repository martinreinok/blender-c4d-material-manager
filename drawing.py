# SPDX-License-Identifier: GPL-3.0-or-later
"""Drawing of the Material Manager (gpu + blf), plus the drag feedback in other editors."""

import math
import traceback

import blf
import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from gpu_extras.presets import draw_texture_2d

from . import layout as L
from . import model, previews

FONT = 0
_handle = None
_drag_handles = []
_error_reported = False

# Drag state shared with operators.C4DMM_OT_click (window coordinates).
DRAG = {
    "active": False,
    "uid": None,          # material being dragged
    "name": "",
    "mouse": (0, 0),
    "label": "",
    "valid": False,
    "highlight": None,    # (area pointer, (x0, y0, x1, y1)) in region coordinates
}


# --------------------------------------------------------------------------------------
# Painter: collects geometry so that everything is drawn in a few batches
# --------------------------------------------------------------------------------------

class Painter:
    def __init__(self):
        self.tri_pos = []
        self.tri_col = []
        self.lines = {}

    def tri(self, a, b, c, col):
        self.tri_pos.extend(((a[0], a[1], 0.0), (b[0], b[1], 0.0), (c[0], c[1], 0.0)))
        self.tri_col.extend((col, col, col))

    def quad(self, a, b, c, d, col):
        self.tri(a, b, c, col)
        self.tri(a, c, d, col)

    def rect(self, x0, y0, x1, y1, col):
        self.quad((x0, y0), (x1, y0), (x1, y1), (x0, y1), col)

    def circle(self, cx, cy, r, col, seg=24):
        prev = (cx + r, cy)
        for i in range(1, seg + 1):
            a = 2.0 * math.pi * i / seg
            cur = (cx + r * math.cos(a), cy + r * math.sin(a))
            self.tri((cx, cy), prev, cur, col)
            prev = cur

    def round_rect(self, x0, y0, x1, y1, r, col, seg=4):
        r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
        self.rect(x0 + r, y0, x1 - r, y1, col)
        self.rect(x0, y0 + r, x0 + r, y1 - r, col)
        self.rect(x1 - r, y0 + r, x1, y1 - r, col)
        for cx, cy, a0 in ((x1 - r, y1 - r, 0.0), (x0 + r, y1 - r, 0.5 * math.pi),
                           (x0 + r, y0 + r, math.pi), (x1 - r, y0 + r, 1.5 * math.pi)):
            prev = (cx + r * math.cos(a0), cy + r * math.sin(a0))
            for i in range(1, seg + 1):
                a = a0 + 0.5 * math.pi * i / seg
                cur = (cx + r * math.cos(a), cy + r * math.sin(a))
                self.tri((cx, cy), prev, cur, col)
                prev = cur

    def line(self, a, b, col, width=1.0):
        pos, cols = self.lines.setdefault(round(width, 2), ([], []))
        pos.extend(((a[0], a[1], 0.0), (b[0], b[1], 0.0)))
        cols.extend((col, col))

    def polyline(self, pts, col, width=1.0, closed=False):
        for i in range(len(pts) - 1):
            self.line(pts[i], pts[i + 1], col, width)
        if closed and len(pts) > 2:
            self.line(pts[-1], pts[0], col, width)

    def rect_outline(self, x0, y0, x1, y1, col, width=1.0):
        self.polyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], col, width, closed=True)

    def flush(self, viewport):
        if self.tri_pos:
            shader = gpu.shader.from_builtin('SMOOTH_COLOR')
            batch = batch_for_shader(shader, 'TRIS', {"pos": self.tri_pos, "color": self.tri_col})
            batch.draw(shader)
        if self.lines:
            shader = gpu.shader.from_builtin('POLYLINE_SMOOTH_COLOR')
            shader.bind()
            shader.uniform_float("viewportSize", viewport)
            for width, (pos, cols) in self.lines.items():
                shader.uniform_float("lineWidth", width)
                batch = batch_for_shader(shader, 'LINES', {"pos": pos, "color": cols})
                batch.draw(shader)
        self.tri_pos, self.tri_col, self.lines = [], [], {}


# --------------------------------------------------------------------------------------
# Colours
# --------------------------------------------------------------------------------------

def rgba(c, a=1.0):
    c = tuple(c)
    if len(c) >= 4:
        return (c[0], c[1], c[2], c[3] * a)
    return (c[0], c[1], c[2], a)


def mix(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(len(a)))


def _theme_color(owner, name, fallback, alpha=1.0):
    try:
        return rgba(getattr(owner, name), alpha)
    except (AttributeError, TypeError):
        return rgba(fallback, alpha)


class Colors:
    def __init__(self, context):
        try:
            ol = context.preferences.themes[0].outliner
            space = ol.space
        except (AttributeError, IndexError):
            ol = space = None
        self.back = _theme_color(space, "back", (0.16, 0.16, 0.16))
        self.text = _theme_color(space, "text", (0.85, 0.85, 0.85))
        self.text_hi = _theme_color(space, "text_hi", (1.0, 1.0, 1.0))
        self.sel = _theme_color(ol, "selected_highlight", (0.22, 0.33, 0.5), 0.75)
        self.act = _theme_color(ol, "active", (0.3, 0.45, 0.7), 0.9)
        lum = sum(self.back[:3]) / 3.0
        self.dark_theme = lum < 0.5
        fg = (1.0, 1.0, 1.0) if self.dark_theme else (0.0, 0.0, 0.0)
        self.hover = (fg[0], fg[1], fg[2], 0.06)
        self.well = (fg[0], fg[1], fg[2], 0.035)
        self.sep = (fg[0], fg[1], fg[2], 0.10)
        self.dim = (self.text[0], self.text[1], self.text[2], 0.5)
        self.accent = (1.0, 0.62, 0.15, 1.0)          # C4D orange
        self.invalid = (0.95, 0.25, 0.2, 1.0)
        self.tip_back = (0.08, 0.08, 0.08, 0.96) if self.dark_theme else (0.97, 0.97, 0.97, 0.98)
        self.tip_text = (0.92, 0.92, 0.92, 1.0) if self.dark_theme else (0.1, 0.1, 0.1, 1.0)
        self.vray = (0.93, 0.36, 0.13, 1.0)


# --------------------------------------------------------------------------------------
# Text
# --------------------------------------------------------------------------------------

def fit_text(text, width):
    if width <= 0:
        return ""
    if blf.dimensions(FONT, text)[0] <= width:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if blf.dimensions(FONT, text[:mid] + ell)[0] <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + ell if lo > 0 else ""


def draw_text(x, y, text, col, size):
    blf.size(FONT, size)
    blf.color(FONT, *col)
    blf.position(FONT, x, y, 0)
    blf.draw(FONT, text)


def text_width(text, size):
    blf.size(FONT, size)
    return blf.dimensions(FONT, text)[0]


# --------------------------------------------------------------------------------------
# Swatches
# --------------------------------------------------------------------------------------

def placeholder(P, mat, x, y, s):
    """A flat sphere in the material's viewport colour while the preview renders."""
    try:
        c = tuple(mat.diffuse_color)
    except (AttributeError, ReferenceError):
        c = (0.6, 0.6, 0.6, 1.0)
    base = (c[0], c[1], c[2], 1.0)
    cx, cy, r = x + s / 2, y + s / 2, s * 0.40
    P.circle(cx, cy, r, mix(base, (0, 0, 0, 1), 0.35))
    P.circle(cx - r * 0.06, cy + r * 0.06, r * 0.9, base)
    P.circle(cx - r * 0.32, cy + r * 0.32, r * 0.28, (1, 1, 1, 0.18))


def swatch_items(lay):
    for i in range(lay.i0, lay.i1):
        x0, y0, x1, y1 = L.cell_rect(lay, i)
        if y1 < 0 or y0 > lay.H:
            continue
        yield i, lay.mats[i]


# --------------------------------------------------------------------------------------
# Main draw
# --------------------------------------------------------------------------------------

def draw_callback():
    global _error_reported
    context = bpy.context
    if not model.is_mm_space(context.space_data):
        return
    area, region = context.area, context.region
    if area is None or region is None:
        return
    try:
        draw_mm(context, area, region)
        _error_reported = False
    except Exception:  # never spam the console every redraw
        if not _error_reported:
            traceback.print_exc()
            _error_reported = True


def draw_mm(context, area, region):
    st = L.area_state(area)
    lay = L.compute(context, area, region)
    if model.REVEAL[0] is not None:
        i = next((k for k, m in enumerate(lay.mats) if m.session_uid == model.REVEAL[0]), -1)
        if i >= 0:
            L.ensure_visible(lay, st, i)
            lay = L.compute(context, area, region)
        model.REVEAL[0] = None
    st.last = lay
    C = Colors(context)
    ui = lay.ui
    W, H, S = lay.W, lay.H, lay.S
    fsize = lay.fsize
    viewport = (W, H)

    items = list(swatch_items(lay))
    st.visible = [m.session_uid for _i, m in items]

    used = model.used_by_selection(context)
    usage = model.usage(context.scene) if lay.list_mode else None
    hover = st.hover.index if (st.hover is not None and st.hover.is_item) else -1

    gpu.state.blend_set('ALPHA')
    P = Painter()
    P.rect(0, 0, W, H, C.back)

    textures = []
    for i, mat in items:
        x0, y0, x1, y1 = L.cell_rect(lay, i)
        sel, act = model.is_selected(mat), model.is_active(mat)
        r = 4 * ui
        if sel:
            P.round_rect(x0 + 1, y0 + 1, x1 - 1, y1 - 1, r, C.act if act else C.sel)
        elif i == hover:
            P.round_rect(x0 + 1, y0 + 1, x1 - 1, y1 - 1, r, C.hover)
        elif lay.list_mode and i % 2:
            P.rect(x0, y0, x1, y1, C.well)
        sx0, sy0, sx1, sy1 = L.swatch_rect(lay, i)
        tex = previews.texture(mat)
        if tex is None:
            placeholder(P, mat, sx0, sy0, S)
        else:
            textures.append((tex, sx0, sy0))
    P.flush(viewport)

    for tex, sx, sy in textures:
        draw_texture_2d(tex, (sx, sy), S, S)
    gpu.state.blend_set('ALPHA')

    # Markers: used by the selected objects (orange dot), V-Ray / linked badges.
    badges = []
    for i, mat in items:
        sx0, sy0, sx1, sy1 = L.swatch_rect(lay, i)
        if mat.session_uid in used:
            rr = max(2.5, 3.5 * ui) if not lay.list_mode else max(2.0, 2.5 * ui)
            P.circle(sx1 - rr - 1, sy1 - rr - 1, rr, C.accent, seg=12)
        tag = "V" if model.is_vray(mat) else ("L" if mat.library is not None else "")
        if tag and not lay.list_mode and S >= 40 * ui:
            bs = round(11 * ui)
            P.round_rect(sx0, sy0, sx0 + bs, sy0 + bs, 2 * ui, C.vray if tag == "V" else C.dim)
            badges.append((sx0, sy0, bs, tag))

    # Scrollbar.
    if lay.has_scrollbar:
        track_h = H - 4
        bar_h = max(20 * ui, track_h * H / lay.content_h)
        t = lay.scroll / lay.max_scroll if lay.max_scroll else 0.0
        top = H - 2 - t * (track_h - bar_h)
        P.round_rect(W - lay.sb_w - 1, top - bar_h, W - 2, top, lay.sb_w / 2,
                     (C.text[0], C.text[1], C.text[2], 0.30))

    # Box select.
    ov = st.overlay
    if ov is not None and ov.get("kind") == 'BOX':
        (ax, ay), (bx, by) = ov["start"], ov["mouse"]
        P.rect(min(ax, bx), min(ay, by), max(ax, bx), max(ay, by), (C.sel[0], C.sel[1], C.sel[2], 0.18))
        P.rect_outline(min(ax, bx), min(ay, by), max(ax, bx), max(ay, by), C.sel, 1.0)
    P.flush(viewport)

    # Text.
    for bx, by, bs, tag in badges:
        size = fsize * 0.62
        tw = text_width(tag, size)
        draw_text(bx + (bs - tw) / 2, by + bs * 0.22, tag, (1, 1, 1, 1), size)

    for i, mat in items:
        nx0, ny0, nx1, ny1 = L.name_rect(lay, i)
        sel = model.is_selected(mat)
        col = C.text_hi if sel else C.text
        if lay.list_mode:
            size = fsize
            blf.size(FONT, size)
            right = ""
            objs = usage.get(mat.session_uid, ())
            if objs:
                right = objs[0].name if len(objs) == 1 else "%d objects" % len(objs)
            elif mat.use_fake_user:
                right = "not used"
            rw = text_width(right, size * 0.9) if right else 0
            name = fit_text(mat.name, nx1 - nx0 - rw - 3 * lay.pad)
            ty = ny0 + (ny1 - ny0 - size * 0.75) / 2
            draw_text(nx0, ty, name, col, size)
            if right:
                draw_text(nx1 - rw, ty, right, C.dim, size * 0.9)
        elif lay.show_names:
            size = fsize * 0.9
            blf.size(FONT, size)
            name = fit_text(mat.name, nx1 - nx0 - 2)
            tw = blf.dimensions(FONT, name)[0]
            ty = ny0 + (ny1 - ny0 - size * 0.75) / 2 + lay.pad * 0.3
            draw_text(nx0 + (nx1 - nx0 - tw) / 2, ty, name, col, size)

    if not lay.mats:
        msg = "No material matches the search" if lay.filtered else \
            "No materials. Double-click here to create one."
        size = fsize
        tw = text_width(msg, size)
        draw_text(max(lay.pad, (W - tw) / 2), H / 2, msg, C.dim, size)

    # Tooltip.
    if st.tip and st.hover is not None and st.hover.is_item and st.hover.index < len(lay.mats):
        draw_tooltip(context, lay, st, C, lay.mats[st.hover.index])

    gpu.state.blend_set('NONE')


def tooltip_lines(context, mat):
    lines = [mat.name]
    kind = "V-Ray material" if model.is_vray(mat) else ("Grease Pencil material" if model.is_pencil(mat) else "")
    if mat.library is not None:
        kind = (kind + ", " if kind else "") + "linked from " + mat.library.name
    if kind:
        lines.append(kind)
    objs = model.objects_using(context.scene, mat)
    if objs:
        names = ", ".join(o.name for o in objs[:4]) + (", …" if len(objs) > 4 else "")
        lines.append("Used by %s" % names)
    else:
        lines.append("Not used by any object in this scene")
    return lines


def draw_tooltip(context, lay, st, C, mat):
    ui = lay.ui
    size = lay.fsize * 0.9
    lines = tooltip_lines(context, mat)
    blf.size(FONT, size)
    w = max(blf.dimensions(FONT, t)[0] for t in lines) + 16 * ui
    lh = size * 1.45
    h = lh * len(lines) + 8 * ui
    mx, my = st.hover_xy if st.hover_xy else (0, 0)
    x = min(max(2, mx + 14 * ui), lay.W - w - 2)
    y = my - 20 * ui - h
    if y < 2:
        y = my + 20 * ui
    P = Painter()
    P.round_rect(x, y, x + w, y + h, 4 * ui, C.tip_back)
    P.flush((lay.W, lay.H))
    for k, t in enumerate(lines):
        col = C.tip_text if k == 0 else (C.tip_text[0], C.tip_text[1], C.tip_text[2], 0.7)
        draw_text(x + 8 * ui, y + h - 4 * ui - lh * (k + 1) + lh * 0.3, t, col, size)


# --------------------------------------------------------------------------------------
# Drag feedback, drawn in any editor while a material is being dragged
# --------------------------------------------------------------------------------------

def draw_drag_overlay():
    if not DRAG["active"]:
        return
    context = bpy.context
    area, region = context.area, context.region
    if area is None or region is None:
        return
    try:
        _draw_drag_overlay(context, area, region)
    except Exception:
        traceback.print_exc()
        DRAG["active"] = False


def _draw_drag_overlay(context, area, region):
    mx, my = DRAG["mouse"]
    rx, ry = mx - region.x, my - region.y
    if not (0 <= rx < region.width and 0 <= ry < region.height):
        return
    ui = context.preferences.system.ui_scale
    C = Colors(context)
    viewport = (region.width, region.height)
    gpu.state.blend_set('ALPHA')
    P = Painter()

    hl = DRAG["highlight"]
    if hl is not None and hl[0] == area.as_pointer():
        x0, y0, x1, y1 = hl[1]
        P.rect(x0, y0, x1, y1, (C.accent[0], C.accent[1], C.accent[2], 0.18))
        P.rect_outline(x0 + 1, y0 + 1, x1 - 1, y1 - 1, C.accent, 2.0)

    s = round(44 * ui)
    sx, sy = rx + 14 * ui, ry - 10 * ui - s
    mat = next((m for m in bpy.data.materials if m.session_uid == DRAG["uid"]), None)
    tex = previews.texture(mat) if mat is not None else None
    if tex is None and mat is not None:
        placeholder(P, mat, sx, sy, s)
    size = L.text_size(context) * 0.9
    label = DRAG["label"]
    if label:
        tw = text_width(label, size)
        lx, ly = sx + s + 6 * ui, sy + s / 2 - size * 0.9
        P.round_rect(lx - 5 * ui, ly - 5 * ui, lx + tw + 5 * ui, ly + size * 1.3, 4 * ui, C.tip_back)
    P.flush(viewport)
    if tex is not None:
        draw_texture_2d(tex, (sx, sy), s, s)
        gpu.state.blend_set('ALPHA')
    if label:
        col = C.tip_text if DRAG["valid"] else (C.invalid[0], C.invalid[1], C.invalid[2], 1.0)
        draw_text(lx, ly, label, col, size)
    gpu.state.blend_set('NONE')


_DRAG_SPACES = ("SpaceView3D", "SpaceTextEditor", "SpaceProperties", "SpaceOutliner",
                "SpaceNodeEditor", "SpaceImageEditor", "SpaceDopeSheetEditor")


def begin_drag_overlay():
    _remove_drag_handlers()
    for name in _DRAG_SPACES:
        space = getattr(bpy.types, name, None)
        if space is None:
            continue
        try:
            h = space.draw_handler_add(draw_drag_overlay, (), 'WINDOW', 'POST_PIXEL')
            _drag_handles.append((space, h))
        except (TypeError, ValueError, RuntimeError):
            pass


def _remove_drag_handlers():
    while _drag_handles:
        space, h = _drag_handles.pop()
        try:
            space.draw_handler_remove(h, 'WINDOW')
        except (ValueError, RuntimeError):
            pass


def end_drag_overlay():
    _remove_drag_handlers()
    DRAG["active"] = False
    DRAG["highlight"] = None


def register():
    global _handle
    _handle = bpy.types.SpaceTextEditor.draw_handler_add(draw_callback, (), 'WINDOW', 'POST_PIXEL')


def unregister():
    global _handle
    end_drag_overlay()
    if _handle is not None:
        bpy.types.SpaceTextEditor.draw_handler_remove(_handle, 'WINDOW')
        _handle = None
