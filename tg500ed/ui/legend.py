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

"""A small helper that renders key hints and enforces the legend cap.

The family caps the main legend so a narrow terminal cannot hide the last
keys behind a wall of text. This module wraps :mod:`vinsynlib.ui.hints` and
adds an explicit cap: a list longer than ``cap`` is either trimmed to the
first ``cap`` hints (the default, documented behaviour) or, when
``strict`` is set, raises :class:`LegendCapExceeded` so a caller that
promised a short legend fails loudly instead of silently dropping keys.
"""

from __future__ import annotations

from collections.abc import Sequence

from vinsynlib.ui.hints import KeyHints, wrap_blocks

__all__ = [
    "BrowserLegend",
    "Legend",
    "LegendCapExceeded",
    "LegendWidget",
    "enforce_cap",
    "render_key_hints",
]


class LegendCapExceeded(ValueError):
    """Raised when a legend has more hints than the configured cap."""


def enforce_cap(
    blocks: Sequence[str], *, cap: int = 10, strict: bool = False
) -> tuple[str, ...]:
    """Return ``blocks`` trimmed to at most ``cap`` hints.

    With ``strict=True`` an over-long list raises :class:`LegendCapExceeded`
    instead of being trimmed. Trimming keeps whole hints only; it never
    splits one.
    """
    items = tuple(blocks)
    if len(items) <= cap:
        return items
    if strict:
        raise LegendCapExceeded(f"legend has {len(items)} hints, cap is {cap}")
    return items[:cap]


def render_key_hints(
    blocks: Sequence[str], *, cap: int = 10, width: int = 80, strict: bool = False
) -> str:
    """Render ``blocks`` as wrapped, capped hint text."""
    capped = enforce_cap(blocks, cap=cap, strict=strict)
    return wrap_blocks(capped, width)


class Legend(KeyHints):
    """A legend widget that enforces the cap at construction time."""

    def __init__(
        self,
        blocks: Sequence[str] | None = None,
        *,
        cap: int = 10,
        strict: bool = False,
        **kwargs: object,
    ) -> None:
        chosen = None if blocks is None else enforce_cap(blocks, cap=cap, strict=strict)
        super().__init__(blocks=chosen, **kwargs)  # type: ignore[arg-type]
        self._cap = cap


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
