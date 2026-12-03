# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Performance editor smoke tests."""

from __future__ import annotations

from tg500 import dumps, initial
from tg500ed.screens.performance import PerformanceScreen, _literal


def test_performance_literal_and_rows() -> None:
    record = initial.initial_record(dumps.PERFORMANCE)
    screen = PerformanceScreen(record=record)
    assert _literal("abc") == "abc"
    assert screen.rows()
    assert screen.values()


def test_performance_bindings() -> None:
    screen = PerformanceScreen()
    assert screen.BINDINGS
