# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Voice filter EG and controller page smoke tests."""

from __future__ import annotations

from tg500 import dumps, initial
from tg500ed.screens.voice_ctrl import VoiceCtrlScreen
from tg500ed.screens.voice_feg import VoiceFegScreen, _literal


def test_voice_feg_literal_and_rows() -> None:
    record = initial.initial_record(dumps.VOICE)
    screen = VoiceFegScreen(record=record)
    assert _literal("abc") == "abc"
    assert screen.rows()
    assert screen.values()


def test_voice_ctrl_bindings() -> None:
    screen = VoiceCtrlScreen()
    assert screen.BINDINGS
