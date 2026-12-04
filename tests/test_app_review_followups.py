# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""A26b review follow-ups: key dispatch, slot truth, status accuracy.

Drives keys with ``run_test()`` + ``pilot.press``; no MIDI port is opened;
invented names only.  Shared-app changes are covered here and by the suite.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import DataTable, Static

from tg500ed.app import Tg500edApp, _Slot
from tg500ed.demo import DemoDevice
from vinsynlib.ui.confirm import ConfirmScreen

pytestmark = pytest.mark.asyncio


def _app(tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=DemoDevice(),
        demo=True,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )


async def test_app_level_priority_keys_do_not_leak_into_modals(tmp_path: Path) -> None:
    """`j`/`k`/`h`/`l`/arrows inside a modal must reach the modal, not the app."""
    app = _app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        before = app.current_bank_index
        app.push_screen(ConfirmScreen("noop?"))
        await pilot.pause()
        for key in ("j", "k", "h", "l", "up", "down"):
            await pilot.press(key)
        await pilot.pause()
        assert app.current_bank_index == before  # app cursor untouched
        assert isinstance(app.screen, ConfirmScreen)  # nothing dismissed
        await pilot.press("n")
        await pilot.pause()


async def test_enter_inside_confirm_screen_confirms(tmp_path: Path) -> None:
    """`enter` inside ConfirmScreen activates the focused button (blocker)."""
    app = _app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        result: list[bool | None] = []
        app.push_screen(ConfirmScreen("ok?"), result.append)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert result == [True]


async def test_slot_identity_not_equality(tmp_path: Path) -> None:
    """Duplicate rows key to distinct slots; `_Slot` is not eq-compared."""
    a = _Slot(name="SAME")
    b = _Slot(name="SAME")
    assert a != b  # eq disabled
    app = _app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        bank = app.banks[0]
        bank.slots[0] = _Slot(name="DUP", printed="DUP")
        bank.slots[1] = _Slot(name="DUP", printed="DUP")
        app.current_bank_index = 0
        app._populate_slots()
        await pilot.pause()
        slot_table = app.query_one("#slot-table", DataTable)
        slot_table.move_cursor(row=1)
        await pilot.pause()
        detail = str(app.query_one("#detail", Static).content)
        assert "Index: 1" in detail  # not keyed to first duplicate
        assert app._slot_number(bank, bank.slots[1]) == 1


async def test_detail_tracks_cursor_not_always_first(tmp_path: Path) -> None:
    app = _app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        slot_table = app.query_one("#slot-table", DataTable)
        slot_table.move_cursor(row=2)
        app._update_detail()
        await pilot.pause()
        assert "Index: 2" in str(app.query_one("#detail", Static).content)


async def test_set_channel_persists_and_keeps_selection(tmp_path: Path) -> None:
    """`]` updates channel, persists, and does not reset slot selection."""
    from tg500 import config

    app = _app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.query_one("#slot-table", DataTable).move_cursor(row=1)
        await pilot.pause()
        await pilot.press("]")
        await pilot.pause()
        assert app.channel == 1
        assert "Channel: 2" in str(app.query_one("#detail", Static).content)
        assert "Index: 1" in str(app.query_one("#detail", Static).content)
        assert config.load_channel(app._config_path) == 1
        assert "MIDI channel 2" in str(app.query_one("#status", Static).content)
