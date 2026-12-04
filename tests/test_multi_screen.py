# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Multi editor tests."""

from __future__ import annotations

from tg500 import dumps, initial
from tg500ed.screens.multi import MultiScreen, _literal


def test_multi_literal_and_rows() -> None:
    record = initial.initial_record(dumps.MULTI)
    screen = MultiScreen(record=record)
    assert _literal("abc") == "abc"
    rows = screen.rows()
    values = screen.values()
    assert len(rows) == len(values) == 264
    assert rows[0] == "effect mode"
    assert values[0] == 2
    assert screen.title == "Multi"


def test_multi_empty_state() -> None:
    screen = MultiScreen()
    assert len(screen.rows()) == 264
    assert screen.values() == []


def test_multi_bindings() -> None:
    screen = MultiScreen()
    assert screen.BINDINGS
