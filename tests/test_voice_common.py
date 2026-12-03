# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Voice common and oscillator page smoke tests."""

from __future__ import annotations

from tg500 import dumps, initial
from tg500ed.screens.voice_common import VoiceCommonScreen, _literal
from tg500ed.screens.voice_osc import VoiceOscScreen


def test_voice_common_literal_and_rows() -> None:
    record = initial.initial_record(dumps.VOICE)
    screen = VoiceCommonScreen(record=record)
    assert _literal("abc") == "abc"
    assert screen.rows()
    assert screen.values()


def test_voice_osc_bindings() -> None:
    screen = VoiceOscScreen()
    assert screen.BINDINGS
