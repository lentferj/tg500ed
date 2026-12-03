# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Effects editor smoke tests."""

from __future__ import annotations

from tg500 import dumps, initial
from tg500ed.screens.effects import EffectsScreen, _literal


def test_effects_literal_and_rows() -> None:
    record = initial.initial_record(dumps.VOICE)
    screen = EffectsScreen(record=record)
    assert _literal("abc") == "abc"
    assert screen.rows()
    assert screen.refused is True


def test_effects_bindings() -> None:
    screen = EffectsScreen()
    assert screen.BINDINGS
