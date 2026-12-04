# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Voice common and oscillator page tests."""

from __future__ import annotations

from tg500 import dumps, initial
from tg500ed.screens.voice_common import VoiceCommonScreen, _literal
from tg500ed.screens.voice_osc import VoiceOscScreen


def test_voice_common_literal_and_rows() -> None:
    record = initial.initial_record(dumps.VOICE)
    screen = VoiceCommonScreen(record=record)
    assert _literal("abc") == "abc"
    rows = screen.rows()
    values = screen.values()
    assert len(rows) == len(values) == 129
    assert rows[0] == "effect mode"
    assert values[0] == 2
    assert screen.title == "Voice common"


def test_voice_common_empty_state() -> None:
    screen = VoiceCommonScreen()
    assert len(screen.rows()) == 129
    assert screen.values() == []


def test_voice_osc_bindings() -> None:
    screen = VoiceOscScreen()
    assert screen.BINDINGS
