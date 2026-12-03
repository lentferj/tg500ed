# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under
# the terms of the GNU General Public License as published by the Free
# Software Foundation, either version 2 of the License, or (at your option)
# any later version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""The application shell, exercised in demo mode."""

from __future__ import annotations

import pytest
from textual.widgets import DataTable, Input, Static

from tg500ed.app import Tg500edApp
from vinsynlib import midi


@pytest.fixture
def app(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("no MIDI port may be opened")

    monkeypatch.setattr(midi, "open_output", boom, raising=False)
    monkeypatch.setattr(midi, "open_input", boom, raising=False)
    return Tg500edApp()


class TestShell:
    async def test_both_panes_exist(self, app):
        async with app.run_test() as pilot:
            await pilot.pause()
            assert app.query_one("#bank-table", DataTable) is not None
            assert app.query_one("#slot-table", DataTable) is not None

    async def test_demo_banks_listed(self, app):
        async with app.run_test() as pilot:
            await pilot.pause()
            table = app.query_one("#bank-table", DataTable)
            assert table.row_count == 6

    async def test_moving_changes_detail(self, app):
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#slot-table", DataTable).focus()
            await pilot.pause()
            detail = app.query_one("#detail", Static)
            before = str(detail.content)
            await pilot.press("down")
            await pilot.pause()
            after = str(detail.content)
            assert after != before

    async def test_search_filters(self, app):
        async with app.run_test() as pilot:
            await pilot.pause()
            search = app.query_one("#search", Input)
            search.focus()
            await pilot.press("D", "e", "m", "o")
            await pilot.pause()
            # Esc clears
            await pilot.press("escape")
            await pilot.pause()
            assert search.value == ""

    async def test_q_exits(self, app):
        async with app.run_test() as pilot:
            await pilot.pause()
            assert app.is_running is True
            await pilot.press("q")
            await pilot.pause()
            # The quit binding must actually stop the app, not merely exist.
            assert app.is_running is False
            assert app.return_code == 0
