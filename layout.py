# SPDX-License-Identifier: GPL-3.0-or-later
"""Geometry of the Material Manager: swatch grid / list, hit testing.

Coordinates are region pixels with the origin at the bottom-left, like Blender's.
"""

import math

from . import model
from .prefs import get_prefs


class AreaState:
    """Per-area UI state that is not saved."""

    def __init__(self):
        self.scroll = 0.0
        self.hover = None       # Hit under the mouse
        self.hover_xy = None
        self.hover_t = 0.0      # when the hovered item changed (tooltip delay)
        self.tip = False        # tooltip shown
        self.overlay = None     # box select feedback
        self.last = None        # Layout of the last draw
        self.visible = []       # session_uids of the materials drawn last
        self.triggered = set()  # session_uids whose preview icons the header asked for


STATES = {}


def area_state(area):
    key = area.as_pointer()
    st = STATES.get(key)
    if st is None:
        st = STATES[key] = AreaState()
    return st


def clear_hover_everywhere(except_area=None):
    changed = False
    skip = except_area.as_pointer() if except_area is not None else None
    for key, st in STATES.items():
        if key != skip and st.hover is not None:
            st.hover = None
            st.hover_xy = None
            st.tip = False
            changed = True
    return changed


def any_hover():
    return any(st.hover is not None for st in STATES.values())


def text_size(context):
    try:
        points = context.preferences.ui_styles[0].widget.points
    except (AttributeError, IndexError):
        points = 11.0
    return points * context.preferences.system.ui_scale


def get_filter_text(context):
    settings = getattr(context.window_manager, "c4dmm", None)
    return settings.filter_text if settings is not None else ""


class Layout:
    pass


def compute(context, area, region):
    st = area_state(area)
    prefs = get_prefs()
    ui = context.preferences.system.ui_scale

    lay = Layout()
    lay.ui = ui
    lay.W = region.width
    lay.H = region.height
    lay.fsize = text_size(context)
    lay.pad = round(6 * ui)
    lay.sb_w = round(6 * ui)
    lay.list_mode = prefs.view_mode == 'LIST'
    lay.show_names = prefs.show_names
    lay.mats = model.material_list(prefs, get_filter_text(context))
    lay.filtered = bool(get_filter_text(context))
    n = len(lay.mats)

    avail = max(1, lay.W - lay.sb_w - lay.pad)
    if lay.list_mode:
        lay.S = round(max(20.0, min(64.0, prefs.swatch_size * 0.4)) * ui)
        lay.cell_w = avail - lay.pad
        lay.cell_h = lay.S + round(4 * ui)
        lay.name_h = 0
        lay.cols = 1
    else:
        lay.S = round(prefs.swatch_size * ui)
        lay.name_h = round(lay.fsize * 1.6) if lay.show_names else 0
        lay.cell_w = lay.S + 2 * lay.pad
        lay.cell_h = lay.S + lay.name_h + 2 * lay.pad
        lay.cols = max(1, int((avail - lay.pad) // lay.cell_w))
    lay.n_rows = int(math.ceil(n / lay.cols)) if n else 0

    lay.content_h = lay.n_rows * lay.cell_h + 2 * lay.pad
    lay.max_scroll = max(0, lay.content_h - lay.H)
    st.scroll = max(0.0, min(st.scroll, float(lay.max_scroll)))
    lay.scroll = st.scroll
    lay.has_scrollbar = lay.content_h > lay.H

    r0 = max(0, int((lay.scroll - lay.pad) // lay.cell_h))
    r1 = int((lay.scroll + lay.H) // lay.cell_h) + 1
    lay.i0 = min(n, r0 * lay.cols)
    lay.i1 = min(n, (r1 + 1) * lay.cols)
    return lay


def cell_rect(lay, i):
    r, c = divmod(i, lay.cols)
    x0 = lay.pad + c * lay.cell_w
    top = lay.H - lay.pad - r * lay.cell_h + lay.scroll
    return x0, top - lay.cell_h, x0 + lay.cell_w, top


def swatch_rect(lay, i):
    x0, y0, x1, y1 = cell_rect(lay, i)
    S = lay.S
    if lay.list_mode:
        sx = x0 + round(4 * lay.ui)
        sy = y0 + (lay.cell_h - S) / 2
        return sx, sy, sx + S, sy + S
    sx = x0 + lay.pad
    return sx, y1 - lay.pad - S, sx + S, y1 - lay.pad


def name_rect(lay, i):
    x0, y0, x1, y1 = cell_rect(lay, i)
    sx0, sy0, sx1, sy1 = swatch_rect(lay, i)
    if lay.list_mode:
        return sx1 + lay.pad, y0, x1 - lay.pad, y1
    return x0 + 2, y0, x1 - 2, sy0


# --------------------------------------------------------------------------------------
# Hit testing
# --------------------------------------------------------------------------------------

class Hit:
    __slots__ = ("kind", "index")

    def __init__(self, kind, index=-1):
        self.kind = kind      # 'SWATCH', 'NAME', 'EMPTY', 'SCROLLBAR'
        self.index = index

    def key(self):
        return (self.kind, self.index)

    @property
    def is_item(self):
        return self.kind in {'SWATCH', 'NAME'}


def hit_test(lay, mx, my):
    if lay.has_scrollbar and mx >= lay.W - lay.sb_w - 2:
        return Hit('SCROLLBAR')
    cy = (lay.H - my) + lay.scroll - lay.pad
    if cy < 0 or mx < lay.pad:
        return Hit('EMPTY')
    r = int(cy // lay.cell_h)
    c = int((mx - lay.pad) // lay.cell_w)
    if c >= lay.cols:
        return Hit('EMPTY')
    i = r * lay.cols + c
    if i >= len(lay.mats):
        return Hit('EMPTY')
    if lay.list_mode:
        sx0, sy0, sx1, sy1 = swatch_rect(lay, i)
        return Hit('SWATCH' if mx < sx1 + lay.pad / 2 else 'NAME', i)
    fy = cy - r * lay.cell_h
    if lay.show_names and fy > lay.pad + lay.S:
        return Hit('NAME', i)
    return Hit('SWATCH', i)


def indices_in_box(lay, x0, y0, x1, y1):
    xa, xb = min(x0, x1), max(x0, x1)
    ya, yb = min(y0, y1), max(y0, y1)
    out = []
    n = len(lay.mats)
    # Only the rows the box can touch.
    top_cy = (lay.H - yb) + lay.scroll - lay.pad
    bot_cy = (lay.H - ya) + lay.scroll - lay.pad
    r0 = max(0, int(top_cy // lay.cell_h))
    r1 = int(bot_cy // lay.cell_h)
    for r in range(r0, r1 + 1):
        for c in range(lay.cols):
            i = r * lay.cols + c
            if i >= n:
                break
            cx0, cy0, cx1, cy1 = cell_rect(lay, i)
            if cx1 >= xa and cx0 <= xb and cy1 >= ya and cy0 <= yb:
                out.append(i)
    return out


def find_index(lay, mat):
    uid = mat.session_uid
    for i, m in enumerate(lay.mats):
        if m.session_uid == uid:
            return i
    return -1


def ensure_visible(lay, st, i):
    if i < 0:
        return
    x0, y0, x1, y1 = cell_rect(lay, i)
    if y1 > lay.H:
        st.scroll -= (y1 - lay.H) + lay.pad
    elif y0 < 0:
        st.scroll += -y0 + lay.pad
    st.scroll = max(0.0, min(float(lay.max_scroll), st.scroll))
    lay.scroll = st.scroll


def forget_area_states():
    STATES.clear()
