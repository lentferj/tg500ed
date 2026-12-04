# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Performance editor tests."""

from __future__ import annotations

from tg500 import dumps, initial
from tg500ed.screens.performance import PerformanceScreen, _literal


def test_performance_literal_and_rows() -> None:
    record = initial.initial_record(dumps.PERFORMANCE)
    screen = PerformanceScreen(record=record)
    assert _literal("abc") == "abc"
    rows = screen.rows()
    values = screen.values()
    assert len(rows) == len(values) == 165
    assert rows[0] == "effect mode"
    assert values[0] == 2
    assert screen.title == "Performance"


def test_performance_empty_state() -> None:
    screen = PerformanceScreen()
    assert len(screen.rows()) == 165
    assert screen.values() == []


def test_performance_bindings() -> None:
    screen = PerformanceScreen()
    assert screen.BINDINGS
