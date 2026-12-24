# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""vinsynlib 0.7.0: the busy popup is the shared one."""

from __future__ import annotations

from pathlib import Path

from tg500ed import app
from tg500ed.screens.import_planning import ImportPlanningScreen
from vinsynlib.ui import busy

ROOT = Path(__file__).resolve().parents[1]


def test_the_project_copy_is_gone() -> None:
    assert not (ROOT / "tg500ed" / "ui" / "busy.py").exists()
    assert app.run_busy is busy.run_busy


def test_the_planning_popup_lets_esc_through_to_cancel_the_read() -> None:
    screen = ImportPlanningScreen()
    assert isinstance(screen, busy.BusyScreen)
    assert screen.swallow == ("q", "w")
    assert screen.prefix == "import-planning"
    assert screen.message == "Resolving the import plan ..."
