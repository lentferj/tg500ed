from __future__ import annotations

import pytest
from textual.widgets import DataTable

from tg500ed.app import EditorScreen, Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.multi import MultiScreen


@pytest.mark.asyncio
async def test_multi_editor_common_page() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[3], 0, page="common")
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, MultiScreen)
        sd = screen.screen_data
        assert len(sd.rows()) == 24
        assert len(sd.rows()) == len(sd.values())
        assert screen.armed is False
        await pilot.pause()


@pytest.mark.asyncio
async def test_multi_editor_part_page() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[3], 0, page="1")
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, MultiScreen)
        sd = screen.screen_data
        assert len(sd.rows()) == 15
        assert len(sd.rows()) == len(sd.values())
        assert screen.armed is False
        await pilot.pause()


@pytest.mark.asyncio
async def test_multi_editor_part_text_page() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[3], 0, page="part 2")
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, MultiScreen)
        sd = screen.screen_data
        assert len(sd.rows()) == 15
        assert screen.armed is False
        await pilot.pause()


@pytest.mark.asyncio
async def test_multi_editor_no_port_opened() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        slots = app.query_one("#slot-table", DataTable)
        bank_table = app.query_one("#bank-table", DataTable)
        # multi bank is the fourth bank (index 3)
        bank_table.move_cursor(row=3)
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
