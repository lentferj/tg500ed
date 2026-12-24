"""The help modal is responsive and wraps descriptions under their column."""

from __future__ import annotations

import pytest
from textual.containers import VerticalScroll
from textual.widgets import Static

from tg500ed.app import HelpModal, Tg500edApp
from tg500ed.screens.help import HELP_SECTIONS, format_help


def test_help_text_wraps_with_hanging_indent() -> None:
    text = format_help(width=60)
    continuations = [line for line in text.splitlines() if line.startswith(" " * 16)]
    assert continuations
    for line in continuations:
        assert line[16:].strip(), line


def test_help_sections_cover_the_main_entry_points() -> None:
    text = format_help()
    for token in (
        "MIDI channel",
        "import a file",
        "sysex library browser",
        "dedupe",
        "effects editor",
        "export focused slot",
        "send a file",
        "store edit buffer",
        "remote panel",
        "reload banks and live names",
        "clear search",
    ):
        assert token in text


@pytest.mark.asyncio
async def test_help_modal_fits_and_scrolls_in_a_small_terminal() -> None:
    app = Tg500edApp(demo=True)
    async with app.run_test(size=(46, 18)) as pilot:
        await pilot.pause()
        await pilot.press("?")
        await pilot.pause()
        assert isinstance(app.screen, HelpModal)
        scroll = app.screen.query_one("#help-scroll", VerticalScroll)
        assert scroll.size.width <= 46
        assert scroll.size.height <= 18
        assert scroll.size.width > 20
        assert scroll.max_scroll_y > 0
        assert isinstance(app.screen.query_one("#help", Static), Static)


@pytest.mark.asyncio
async def test_help_modal_uses_more_width_in_a_large_terminal() -> None:
    app = Tg500edApp(demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("?")
        await pilot.pause()
        scroll = app.screen.query_one("#help-scroll", VerticalScroll)
        assert scroll.size.width > 60


def test_help_sections_are_structured_rows() -> None:
    assert HELP_SECTIONS
    for title, rows in HELP_SECTIONS:
        assert title
        assert rows
        for key, description in rows:
            assert key and description
