# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under
# the terms of the GNU General Public License as published by the Free
# Software Foundation, either version 2 of the License, or (at your option)
# any later version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""Render key hints and re-export the shared legend cap.

The cap (``Legend``, ``enforce_cap``, ``LegendCapExceeded``) lives in
:mod:`vinsynlib.ui.hints` and is re-exported here so tg500ed's screens keep
one import. A list longer than ``cap`` is trimmed to the first ``cap`` whole
hints, or, with ``strict``, raises ``LegendCapExceeded`` so a caller that
promised a short legend fails loudly instead of silently dropping keys.

What stays here is :class:`BrowserLegend`, :func:`render_key_hints` and the
``LegendWidget`` alias.
"""

from __future__ import annotations

from collections.abc import Sequence

from vinsynlib.ui.hints import Legend, LegendCapExceeded, enforce_cap, wrap_blocks

__all__ = [
    "BrowserLegend",
    "Legend",
    "LegendCapExceeded",
    "LegendWidget",
    "enforce_cap",
    "render_key_hints",
]


def render_key_hints(
    blocks: Sequence[str], *, cap: int = 10, width: int = 80, strict: bool = False
) -> str:
    """Render ``blocks`` as wrapped, capped hint text."""
    capped = enforce_cap(blocks, cap=cap, strict=strict)
    return wrap_blocks(capped, width)


# Alias for callers that expect the widget under a different name.
LegendWidget = Legend


class BrowserLegend(Legend):
    """The main browser's legend: most command keys, still bounded.

    The family keeps the short ``KEY_HINTS`` legend at two lines so a modal
    does not lose half its height.  The browser is the one screen where the
    user needs to see the command keys, so it is allowed four wrapped lines
    and the full hint list; anything still cut ends with the ``?`` pointer.
    """

    MAX_LINES = 4
