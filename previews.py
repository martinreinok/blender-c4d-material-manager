# SPDX-License-Identifier: GPL-3.0-or-later
"""Material preview swatches.

Blender renders a material's preview (with the scene's render engine, e.g. EEVEE, Cycles
or V-Ray) only when its user interface draws that material's icon.  The Material Manager
draws its swatches with ``gpu`` instead, so its header contains an invisible column of
``template_icon`` items for the visible materials: that asks Blender to (re)render the
previews it is missing or that changed, in the background like everywhere else.

A timer then reads the finished pixels and the draw callback turns them into textures.
"""

import time

import bpy
import gpu
import numpy as np

# session_uid -> Entry
ENTRIES = {}
# session_uid -> time until which the preview is checked for new pixels
PENDING = {}

WATCH_SECONDS = 30.0


class Entry:
    __slots__ = ("sig", "pixels", "size", "tex")

    def __init__(self):
        self.sig = None
        self.pixels = None   # float32 RGBA waiting for upload (done in the draw callback)
        self.size = (0, 0)
        self.tex = None


def clear():
    ENTRIES.clear()
    PENDING.clear()


def mark_pending(mat, seconds=WATCH_SECONDS):
    PENDING[mat.session_uid] = time.monotonic() + seconds


def mark_all_pending(seconds=WATCH_SECONDS):
    until = time.monotonic() + seconds
    for m in bpy.data.materials:
        PENDING[m.session_uid] = until


def rerender(mats):
    """Throw the previews away so Blender renders them again."""
    for m in mats:
        p = m.preview
        if p is not None and not getattr(p, "is_image_custom", False):
            try:
                p.reload()
            except (AttributeError, RuntimeError):
                pass
        mark_pending(m)


def draw_trigger(layout, mats):
    """Invisible preview icons: makes Blender render the previews of ``mats`` if needed."""
    col = layout.column()
    col.scale_x = 0.001
    col.scale_y = 0.001
    for m in mats:
        try:
            if m.preview is None:
                m.preview_ensure()
            col.template_icon(icon_value=m.preview.icon_id)
        except (AttributeError, ReferenceError, RuntimeError):
            pass


def _read(mat):
    p = mat.preview
    if p is None:
        return None
    w, h = p.image_size
    if not w or not h:
        return None
    a = np.empty(w * h, dtype=np.int32)
    p.image_pixels.foreach_get(a)
    if not a.any():
        return None  # not rendered (yet)
    return w, h, a


def poll(mats):
    """Pick up finished previews of ``mats``.  Returns True if anything new arrived."""
    now = time.monotonic()
    changed = False
    for m in mats:
        uid = m.session_uid
        e = ENTRIES.get(uid)
        watching = PENDING.get(uid, 0.0) > now
        if e is not None and e.sig is not None and not watching:
            continue
        try:
            got = _read(m)
        except (AttributeError, ReferenceError, RuntimeError):
            got = None
        if got is None:
            continue
        w, h, a = got
        sig = (w, h, hash(a.tobytes()))
        if e is None:
            e = ENTRIES[uid] = Entry()
        if e.sig == sig:
            continue
        e.sig = sig
        e.size = (w, h)
        e.pixels = a.view(np.uint8).astype(np.float32) * (1.0 / 255.0)
        changed = True
    for uid in [u for u, t in PENDING.items() if t <= now]:
        del PENDING[uid]
    return changed


def has_preview(mat):
    e = ENTRIES.get(mat.session_uid)
    return e is not None and (e.tex is not None or e.pixels is not None)


def texture(mat):
    """GPU texture of the preview of ``mat`` (call from a draw callback), or None."""
    e = ENTRIES.get(mat.session_uid)
    if e is None:
        return None
    if e.pixels is not None:
        w, h = e.size
        buf = gpu.types.Buffer('FLOAT', w * h * 4, e.pixels)
        e.pixels = None
        for fmt in ('RGBA8', 'RGBA16F', 'RGBA32F'):
            try:
                e.tex = gpu.types.GPUTexture((w, h), format=fmt, data=buf)
                break
            except (TypeError, ValueError):
                continue
    return e.tex


def forget_missing():
    existing = {m.session_uid for m in bpy.data.materials}
    for uid in [u for u in ENTRIES if u not in existing]:
        del ENTRIES[uid]
