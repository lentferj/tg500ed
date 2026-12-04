# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

from __future__ import annotations

import pytest
from textual.widgets import DataTable

from tg500ed.app import EditorScreen, Tg500edApp
from tg500ed.demo import DemoDevice


@pytest.mark.asyncio
async def test_editor_opens_and_closes_each_kind() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        bank_table = app.query_one("#bank-table", DataTable)
        for i in range(bank_table.row_count):
            bank_table.move_cursor(row=i)
            await pilot.pause()
            bank_table.focus()
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
            slots = app.query_one("#slot-table", DataTable)
            slots.focus()
            await pilot.pause()
            slots.move_cursor(row=0)
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
            assert isinstance(app.screen, EditorScreen)
            await pilot.press("escape")
            await pilot.pause()
            assert not isinstance(app.screen, EditorScreen)


@pytest.mark.asyncio
async def test_editor_no_port_opened() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        slots = app.query_one("#slot-table", DataTable)
        slots.focus()
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, EditorScreen)
