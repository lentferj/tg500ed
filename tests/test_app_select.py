# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import DataTable, Static

from tg500ed.app import Tg500edApp


class FakeDevice:
    def __init__(self) -> None:
        self.sent: list[bytes] = []

    def send(self, frame: bytes) -> None:
        self.sent.append(frame)


@pytest.mark.asyncio
async def test_select_demo_refuses_and_sends_nothing(tmp_path: Path) -> None:
    device = FakeDevice()
    app = Tg500edApp(
        device=device,  # type: ignore[arg-type]
        demo=True,
        port="",
        config_path=str(tmp_path / "config.toml"),
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        slots = app.query_one("#slot-table", DataTable)
        slots.focus()
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert "demo mode" in str(app.query_one("#status", Static).content).lower()
        assert device.sent == []


@pytest.mark.asyncio
async def test_select_sends_exact_bytes(tmp_path: Path) -> None:
    device = FakeDevice()
    app = Tg500edApp(
        device=device,  # type: ignore[arg-type]
        demo=False,
        port="fakeport",
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._set_channel(2)
        await pilot.pause()
        bank_table = app.query_one("#bank-table", DataTable)
        for i in range(bank_table.row_count):
            if "Int1 voices" in str(bank_table.get_row_at(i)):
                bank_table.move_cursor(row=i)
                break
        await pilot.pause()
        bank_table.focus()
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        slots = app.query_one("#slot-table", DataTable)
        slots.focus()
        await pilot.pause()
        slots.move_cursor(row=5)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert device.sent == [
            bytes([0xB2, 0, 0]),
            bytes([0xB2, 32, 0]),
            bytes([0xC2, 5]),
        ]
        # Enter selects only; the editor is a separate key (p).
        from tg500ed.screens.editor import EditorScreen

        assert not isinstance(app.screen, EditorScreen)
        assert "CC0 0, CC32 0, program 5" in str(
            app.query_one("#status", Static).content
        )


@pytest.mark.asyncio
async def test_select_drum_maps_to_voice_bank(tmp_path: Path) -> None:
    device = FakeDevice()
    app = Tg500edApp(
        device=device,  # type: ignore[arg-type]
        demo=False,
        port="fakeport",
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        bank_table = app.query_one("#bank-table", DataTable)
        for i in range(bank_table.row_count):
            if "drum" in str(bank_table.get_row_at(i)).lower():
                bank_table.move_cursor(row=i)
                break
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
        status = str(app.query_one("#status", Static).content)
        assert "program 63" in status


@pytest.mark.asyncio
async def test_select_channel_change_updates_bytes(tmp_path: Path) -> None:
    device = FakeDevice()
    app = Tg500edApp(
        device=device,  # type: ignore[arg-type]
        demo=False,
        port="fakeport",
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._set_channel(15)
        await pilot.pause()
        bank_table = app.query_one("#bank-table", DataTable)
        for i in range(bank_table.row_count):
            if "Int1 voices" in str(bank_table.get_row_at(i)):
                bank_table.move_cursor(row=i)
                break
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
        assert device.sent[0][0] == 0xBF
        status = str(app.query_one("#status", Static).content)
        assert "channel 16" in status.lower()


@pytest.mark.asyncio
async def test_double_click_selects_the_row_like_enter(tmp_path: Path) -> None:
    from types import SimpleNamespace

    device = FakeDevice()
    app = Tg500edApp(
        device=device,  # type: ignore[arg-type]
        demo=False,
        port="fakeport",
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._set_channel(2)
        await pilot.pause()
        bank_table = app.query_one("#bank-table", DataTable)
        for i in range(bank_table.row_count):
            if "Int1 voices" in str(bank_table.get_row_at(i)):
                bank_table.move_cursor(row=i)
                break
        await pilot.pause()
        slots = app.query_one("#slot-table", DataTable)
        slots.focus()
        slots.move_cursor(row=5)
        await pilot.pause()
        event = SimpleNamespace(data_table=slots, cursor_row=5)
        await app.on_data_table_row_selected(event)  # type: ignore[arg-type]
        await pilot.pause()
        assert device.sent == [
            bytes([0xB2, 0, 0]),
            bytes([0xB2, 32, 0]),
            bytes([0xC2, 5]),
        ]
