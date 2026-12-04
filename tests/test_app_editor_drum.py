from __future__ import annotations

import pytest
from textual.widgets import DataTable

from tg500ed.app import EditorScreen, Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.drum import DrumScreen


@pytest.mark.asyncio
async def test_drum_editor_common_page() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[4], 0, page="common")
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, DrumScreen)
        sd = screen.screen_data
        assert len(sd.rows()) == 28
        assert len(sd.rows()) == len(sd.values())
        assert screen.armed is False
        await pilot.pause()


@pytest.mark.asyncio
async def test_drum_editor_key_page() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[4], 0, page="36")
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, DrumScreen)
        sd = screen.screen_data
        assert len(sd.rows()) == 14
        assert len(sd.rows()) == len(sd.values())
        assert screen.armed is False
        await pilot.pause()


@pytest.mark.asyncio
async def test_drum_editor_key_text_page() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[4], 0, page="key 36")
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, DrumScreen)
        sd = screen.screen_data
        assert len(sd.rows()) == 14
        assert screen.armed is False
        await pilot.pause()


@pytest.mark.asyncio
async def test_drum_editor_no_port_opened() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        slots = app.query_one("#slot-table", DataTable)
        bank_table = app.query_one("#bank-table", DataTable)
        # drum bank is the fifth bank (index 4)
        bank_table.move_cursor(row=4)
        await pilot.pause()
        bank_table.focus()
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        slots.focus()
        await pilot.pause()
        slots.move_cursor(row=0)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, EditorScreen)
        await pilot.press("escape")
        await pilot.pause()
