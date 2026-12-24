# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The legend module keeps no copy of the cap and its exports are unchanged."""

from __future__ import annotations

import inspect

from tg500ed.ui import legend


def test_no_copy_of_the_cap_remains() -> None:
    source = inspect.getsource(legend)
    assert "class Legend(" not in source
    assert "class LegendCapExceeded" not in source
    assert "def enforce_cap" not in source


def test_the_exports_are_unchanged() -> None:
    assert legend.__all__ == [
        "BrowserLegend",
        "Legend",
        "LegendCapExceeded",
        "LegendWidget",
        "enforce_cap",
        "render_key_hints",
    ]


def test_the_browser_legend_keeps_its_cap_argument() -> None:
    widget = legend.BrowserLegend(["a one", "b two", "c three"], cap=2)
    assert widget.blocks == ("a one", "b two")
