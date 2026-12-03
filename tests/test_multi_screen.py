# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Multi editor smoke tests."""

from __future__ import annotations

from tg500 import dumps, initial
from tg500ed.screens.multi import MultiScreen, _literal


def test_multi_literal_and_rows() -> None:
    record = initial.initial_record(dumps.MULTI)
    screen = MultiScreen(record=record)
    assert _literal("abc") == "abc"
    assert screen.rows()
    assert screen.values()


def test_multi_bindings() -> None:
    screen = MultiScreen()
    assert screen.BINDINGS
