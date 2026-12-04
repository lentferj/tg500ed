# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Focused tests for the A26b2 cheap UX minors.

These cover help/legend wording, the editor title/backspace contract, export
hints and the persistent gate state in the detail line.  Everything runs
through ``run_test()`` with the in-memory demo device; no MIDI port opens and
nothing is written to a unit.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from textual.binding import Binding
from textual.widgets import Static

from tg500ed.app import HelpModal, Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.editor import EditorScreen
from tg500ed.screens.export import EXPORT_HINTS, ExportScreen
from tg500ed.screens.help import HELP_TEXT
from tg500ed.ui.legend import Legend


def test_help_text_refresh_and_escape_are_documented() -> None:
    assert "reload banks and live names" in HELP_TEXT
    assert "Esc" in HELP_TEXT and "clear search" in HELP_TEXT


@pytest.mark.asyncio
async def test_help_modal_uses_the_shared_legend() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("?")
        await pilot.pause()
        assert isinstance(app.screen, HelpModal)
        hints = app.screen.query_one(Legend)
        assert hints is not None
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, HelpModal)


def test_editor_title_alias_matches_title_text() -> None:
    screen = EditorScreen(title="Invented editor")
    assert screen.title == screen.title_text == "Invented editor"
    back = [
        b
        for b in EditorScreen.BINDINGS
        if isinstance(b, Binding) and b.key == "backspace"
    ]
    assert back and back[0].description == "Back (close)"


def test_export_legend_does_not_advertise_a_shadowed_q_cancel() -> None:
    assert "q cancel" not in EXPORT_HINTS
    assert "esc cancel" in EXPORT_HINTS


@pytest.mark.asyncio
async def test_export_screen_escape_still_cancels() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(ExportScreen(title="Export", suggested_output="x.syx"))
        await pilot.pause()
        assert isinstance(app.screen, ExportScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, ExportScreen)


@pytest.mark.asyncio
async def test_detail_line_shows_the_gate_state() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        detail = str(app.query_one("#detail", Static).content)
        assert "Gate: locked" in detail
        app.gate = SimpleNamespace(armed=True)
        app._update_detail()
        detail = str(app.query_one("#detail", Static).content)
        assert "Gate: armed" in detail
