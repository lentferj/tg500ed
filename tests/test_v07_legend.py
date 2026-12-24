# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""vinsynlib 0.7.0: the legend cap is the shared one."""

from __future__ import annotations

import pytest

from tg500ed.ui import legend
from vinsynlib.ui import hints


def test_the_cap_is_re_exported_from_vinsynlib() -> None:
    assert legend.Legend is hints.Legend
    assert legend.LegendCapExceeded is hints.LegendCapExceeded
    assert legend.enforce_cap is hints.enforce_cap
    assert legend.LegendWidget is hints.Legend


def test_the_browser_legend_stays_tg500eds_and_taller() -> None:
    assert issubclass(legend.BrowserLegend, hints.Legend)
    assert legend.BrowserLegend.MAX_LINES == 4


def test_render_key_hints_caps_and_wraps() -> None:
    blocks = [f"{key} k{key}" for key in "abcdef"]
    assert legend.render_key_hints(blocks, cap=3, width=80) == hints.wrap_blocks(
        blocks[:3], 80
    )
    with pytest.raises(legend.LegendCapExceeded):
        legend.render_key_hints(blocks, cap=3, strict=True)
