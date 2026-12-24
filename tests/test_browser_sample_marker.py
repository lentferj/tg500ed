# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The main browser marks sample voices, sorts them and shows their detail."""

from __future__ import annotations

import pytest
from textual.widgets import DataTable

from tg500 import dumps
from tg500ed import app as app_module
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.recorddetail import RecordDetailScreen


def _marks(app: Tg500edApp) -> list[str]:
    table = app.query_one("#slot-table", DataTable)
    return [str(table.get_row_at(row)[2]) for row in range(table.row_count)]


def _names(app: Tg500edApp) -> list[str]:
    table = app.query_one("#slot-table", DataTable)
    return [str(table.get_row_at(row)[1]) for row in range(table.row_count)]


def test_user_wave_reads_the_bank_byte() -> None:
    payload = bytearray(206)
    assert app_module._user_wave(bytes(payload)) is None
    payload[119] = 3
    assert app_module._user_wave(bytes(payload)) is not None


@pytest.mark.asyncio
async def test_sample_voice_is_marked_sorted_and_detailed() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        view = next(b for b in app.banks if b.key == "int1-voices")
        app.current_bank_index = app.banks.index(view)
        view.slots[2].wave = 4
        app._populate_slots()
        await pilot.pause()
        assert app_module.SAMPLE_MARKER in _marks(app)[2]
        assert app_module.SAMPLE_MARKER not in _marks(app)[0]

        await pilot.press("O")  # name order
        await pilot.press("O")  # sample voices first
        await pilot.pause()
        assert _names(app)[0] == view.slots[2].name
        await pilot.press("O")
        await pilot.pause()
        assert app.sort_mode == app_module.SORT_SLOT

        table = app.query_one("#slot-table", DataTable)
        table.move_cursor(row=0)
        await pilot.pause()
        app.query_one("#slot-table", DataTable).focus()
        await pilot.press("d")
        await pilot.pause()
        assert isinstance(app.screen, RecordDetailScreen)
        assert any(line.startswith("voice:") for line in app.screen.lines)
        assert dumps.VOICE == "voice"


@pytest.mark.asyncio
async def test_home_and_end_move_the_main_browser_slot_cursor() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        slots = app.query_one("#slot-table", DataTable)
        slots.focus()
        await pilot.press("end")
        await pilot.pause()
        assert slots.cursor_row == slots.row_count - 1
        await pilot.press("home")
        await pilot.pause()
        assert slots.cursor_row == 0


@pytest.mark.asyncio
async def test_home_and_end_move_the_main_browser_bank_cursor() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        banks = app.query_one("#bank-table", DataTable)
        banks.focus()
        await pilot.press("end")
        await pilot.pause()
        assert banks.cursor_row == banks.row_count - 1
        await pilot.press("home")
        await pilot.pause()
        assert banks.cursor_row == 0


def test_manual_l_i_ambiguity_is_not_a_name_disagreement() -> None:
    assert not Tg500edApp._names_disagree("Fl Lip", "FI Lip")
    assert not Tg500edApp._names_disagree("BA Syn 10", "BA Syn10")
    assert Tg500edApp._names_disagree("FI Lip", "FI Sitar")
