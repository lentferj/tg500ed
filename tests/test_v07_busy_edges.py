# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""No trace of the old busy copy; the planning popup keeps its wording."""

from __future__ import annotations

import inspect
from pathlib import Path

from tg500ed.screens import import_planning
from tg500ed.screens.import_planning import ImportPlanningScreen

ROOT = Path(__file__).resolve().parents[1]


def test_nothing_imports_the_old_module() -> None:
    offenders = [
        str(path.relative_to(ROOT))
        for folder in ("tg500", "tg500ed", "tests", "tools", "quality")
        for path in (ROOT / folder).rglob("*.py")
        if not path.name.startswith("test_v07_")
        and "tg500ed.ui.busy" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


def test_the_planning_popup_keeps_its_title_and_waiting_text() -> None:
    screen = ImportPlanningScreen("Reading bank A ...")
    assert screen.message == "Reading bank A ..."
    screen.action_wait()
    assert screen.message == "Still resolving the destination banks; please wait ..."
    assert screen._title == "Import"


def test_the_reason_for_letting_esc_through_is_written_down() -> None:
    source = inspect.getsource(import_planning)
    assert "Esc" in source
    assert 'swallow=("q", "w")' in source
