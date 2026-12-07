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
        assert table.get_row_at(0)[0] == "I1-00"
        assert table.get_row_at(3)[0] == "I1-03"
        assert list(table.get_row_at(0)[3:]) == ["0", "0", "0"]
        assert list(table.get_row_at(3)[3:]) == ["3", "0", "0"]


def test_slot_ids_name_the_bank_and_memory_number() -> None:
    from tg500ed.app import _Bank, _slot_id

    assert _slot_id(_Bank("Pre1 voices", "voice", "pre1-voices"), 4) == "P1-04"
    assert _slot_id(_Bank("Pre1 voices", "voice", "pre1-voices"), 63) == "P1-63"
    assert _slot_id(_Bank("Int2 voices", "voice", "int2-voices"), 7) == "I2-07"
    assert (
        _slot_id(_Bank("Int1 performances", "performance", "int1-performances"), 3)
        == "I1P-03"
    )
    assert _slot_id(_Bank("Card1 voices", "voice", "card1-voices"), 0) == "C1-00"
    assert _slot_id(_Bank("Multi", "multi", "multi"), 15) == "M-15"
    assert _slot_id(_Bank("Setup", "setup", "setup"), 0) == "S-00"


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
        assert table.get_row_at(0)[0] == "I1-63"
        assert list(table.get_row_at(0)[3:]) == ["63", "0", "0"]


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
        assert table.get_row_at(0)[0] == "S-00"
        assert list(table.get_row_at(0)[3:]) == ["-", "-", "-"]
