# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Drum editor tests."""

from __future__ import annotations

from tg500 import dumps, initial
from tg500ed.screens.drum import DrumScreen, _literal


def test_drum_literal_and_rows() -> None:
    record = initial.initial_record(dumps.DRUM)
    screen = DrumScreen(record=record)
    assert _literal("abc") == "abc"
    rows = screen.rows()
    values = screen.values()
    assert len(rows) == len(values) == 714
    assert rows[0] == "effect mode"
    assert values[1] == 6
    assert screen.title == "Drum"


def test_drum_empty_state() -> None:
    screen = DrumScreen()
    assert len(screen.rows()) == 714
    assert screen.values() == []


def test_drum_bindings() -> None:
    screen = DrumScreen()
    assert screen.BINDINGS
