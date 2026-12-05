"""The slot pane shows the unit selection numbers (PC / LSB / MSB)."""

from __future__ import annotations

import pytest
from textual.widgets import DataTable

from tg500ed.app import Tg500edApp


@pytest.mark.asyncio
async def test_voice_slots_show_program_and_bank_select() -> None:
    app = Tg500edApp(demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one("#slot-table", DataTable)
        assert list(table.get_row_at(0)[2:]) == ["0", "0", "0"]
        assert list(table.get_row_at(3)[2:]) == ["3", "0", "0"]


@pytest.mark.asyncio
async def test_drum_slots_use_the_voice_bank_select() -> None:
    app = Tg500edApp(demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        bank_table = app.query_one("#bank-table", DataTable)
        for row in range(bank_table.row_count):
            if "Drum" in str(bank_table.get_row_at(row)[0]):
                bank_table.move_cursor(row=row)
                break
        await pilot.pause()
        table = app.query_one("#slot-table", DataTable)
        assert list(table.get_row_at(0)[2:]) == ["63", "0", "0"]


@pytest.mark.asyncio
async def test_setup_slots_have_no_selection_numbers() -> None:
    app = Tg500edApp(demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        bank_table = app.query_one("#bank-table", DataTable)
        for row in range(bank_table.row_count):
            if "Setup" in str(bank_table.get_row_at(row)[0]):
                bank_table.move_cursor(row=row)
                break
        await pilot.pause()
        table = app.query_one("#slot-table", DataTable)
        assert list(table.get_row_at(0)[2:]) == ["-", "-", "-"]
