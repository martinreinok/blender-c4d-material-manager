# SPDX-License-Identifier: GPL-3.0-or-later
"""Draw a custom header in Text Editor areas that show a given (hidden) text.

Several add-ons (C4D Object Manager, C4D Material Manager) host their editors in Text
Editor areas, so they share one dispatcher on ``TEXT_HT_header.draw``.  The first add-on
installs it, each add-on registers its own draw function for its text name, and the last
one to unregister puts Blender's original header back, in whatever order that happens.

Keep this file identical in every add-on that uses it.
"""

import bpy


def add(text_name, draw_fn):
    cls = bpy.types.TEXT_HT_header
    hosts = cls.__dict__.get("_c4d_header_hosts")
    if hosts is None:
        hosts = {}
        original = cls.draw

        # No default arguments here: Blender crashes calling a draw function that has them.
        def dispatch(self, context):
            fn = None
            try:
                text = getattr(context.space_data, "text", None)
                if text is not None:
                    fn = hosts.get(text.name)
            except ReferenceError:
                fn = None
            if fn is not None:
                fn(self, context)
            else:
                original(self, context)

        cls._c4d_header_hosts = hosts
        cls._c4d_header_original = original
        cls.draw = dispatch
    hosts[text_name] = draw_fn


def remove(text_name):
    cls = bpy.types.TEXT_HT_header
    hosts = cls.__dict__.get("_c4d_header_hosts")
    if hosts is None:
        return
    hosts.pop(text_name, None)
    if not hosts:
        cls.draw = cls._c4d_header_original
        del cls._c4d_header_hosts
        del cls._c4d_header_original
