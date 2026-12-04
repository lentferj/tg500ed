# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Browser shell navigation tests."""

from __future__ import annotations

from textual.widgets import DataTable, Input, Static

from tg500ed.app import HelpModal, Tg500edApp
from tg500ed.demo import DemoDevice


class TestAppNav:
    async def test_screen_stack(self) -> None:
        app = Tg500edApp(device=DemoDevice(), demo=True)
        async with app.run_test() as pilot:
            await pilot.pause()
            assert len(app.screen_stack) == 1

    async def test_search_filters_and_clears(self) -> None:
        app = Tg500edApp(device=DemoDevice(), demo=True)
        async with app.run_test() as pilot:
            await pilot.pause()
            search = app.query_one("#search", Input)
            search.focus()
            await pilot.press("D", "e", "m", "o")
            await pilot.pause()
            assert "Demo" in app._filtered_slots()[0].name
            await pilot.press("escape")
            await pilot.pause()
            assert search.value == ""

    async def test_favourites_toggle(self) -> None:
        app = Tg500edApp(device=DemoDevice(), demo=True)
        async with app.run_test() as pilot:
            await pilot.pause()
            slot_table = app.query_one("#slot-table", DataTable)
            slot_table.focus()
            await pilot.pause()
            before = app.banks[0].slots[0].favourite
            await pilot.press("f")
            await pilot.pause()
            assert app.banks[0].slots[0].favourite is (not before)

    async def test_help_action_safe(self) -> None:
        app = Tg500edApp(device=DemoDevice(), demo=True)
        async with app.run_test() as pilot:
            await pilot.pause()
            base = len(app.screen_stack)
            # `?` opens the help modal; pressing it inside help must not stack.
            await pilot.press("question_mark")
            await pilot.pause()
            assert isinstance(app.screen, HelpModal)
            await pilot.press("escape")
            await pilot.pause()
            assert len(app.screen_stack) == base
            assert not isinstance(app.screen, HelpModal)

    async def test_backup_undo_transition_if_reachable(self) -> None:
        app = Tg500edApp(device=DemoDevice(), demo=True)
        async with app.run_test() as pilot:
            await pilot.pause()
            # Undo action is safe in demo mode (no session); `u` says nothing to undo.
            await pilot.press("u")
            await pilot.pause()
            status = str(app.query_one("#status", Static).render()).lower()
            assert "nothing to undo" in status
