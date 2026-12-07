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

from tg500 import banks, dumps, messages
from tg500ed import app as app_module
from tg500ed.app import (
    HelpModal,
    Tg500edApp,
    _stable_port_name,
    cache_bank_names,
    cached_banks,
    load_banks,
    scan_for_tg500,
)
from vinsynlib import midi


def _record(fmt: str, mt: int, mn: int, name: str) -> dumps.Record:
    width = dumps.FORMATS[fmt][1]
    assert width is not None
    data = bytearray(width)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))


def test_load_banks_reads_the_direct_banks() -> None:
    class FakeDevice:
        def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
            return _record(fmt, mt, mn, f"Slot{mn:03d}")

    loaded = load_banks(banks.TG500, FakeDevice())

    names = [bank.name for bank in loaded]
    assert "Int1 voices" in names
    int1 = next(bank for bank in loaded if bank.name == "Int1 voices")
    assert len(int1.slots) == 63
    assert int1.slots[0].name == "Slot000"


def test_cached_banks_use_the_last_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        app_module.livenames,
        "load",
        lambda: {app_module.livenames.key("int1-voices", 0): "Cached Voice"},
    )

    loaded = cached_banks(banks.TG500)
    int1 = next(bank for bank in loaded if bank.key == "int1-voices")

    assert int1.slots[0].name == "Cached Voice"
    assert int1.slots[1].name == "001"


def test_cache_bank_names_writes_the_sidecar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved: list[dict[str, str]] = []
    monkeypatch.setattr(
        app_module.livenames, "save", lambda names: saved.append(dict(names))
    )
    bank = app_module._Bank(
        name="Int1 voices",
        kind="voice",
        key="int1-voices",
        slots=[app_module._Slot(name="Alpha"), app_module._Slot(name="Beta")],
    )

    cache_bank_names([bank])

    assert saved == [
        {
            app_module.livenames.key("int1-voices", 0): "Alpha",
            app_module.livenames.key("int1-voices", 1): "Beta",
        }
    ]


def test_stable_port_name_drops_the_alsa_number() -> None:
    assert (
        _stable_port_name("ESI M4U XT:ESI M4U XT MIDI 4 68:3")
        == "ESI M4U XT:ESI M4U XT MIDI 4"
    )
    assert _stable_port_name("plain port") == "plain port"


def test_scan_refuses_when_no_bidirectional_ports(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(app_module, "bidirectional_ports", lambda: [])

    assert scan_for_tg500() is None
    assert "no bidirectional MIDI ports" in capsys.readouterr().err


def test_scan_remembers_the_first_answering_port(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class FakeTransport:
        def close(self) -> None:
            pass

    class FakeBridge:
        def __init__(
            self, profile: object, transport: object, **kwargs: object
        ) -> None:
            self.transport = transport

        def detect(self) -> object:
            return banks.TG500

    saved: list[str] = []

    class FakeSettings:
        def update(self, **changes: object) -> None:
            saved.append(str(changes["port"]))

    monkeypatch.setattr(app_module, "bidirectional_ports", lambda: ["Fake:Port 1:2"])
    monkeypatch.setattr(app_module, "RtMidiTransport", lambda name: FakeTransport())
    monkeypatch.setattr(app_module, "Bridge", FakeBridge)
    monkeypatch.setattr(app_module.config, "settings", FakeSettings)

    assert scan_for_tg500() == "Fake:Port"
    assert saved == ["Fake:Port"]
    assert "found tg500" in capsys.readouterr().out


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

    async def test_native_footer_is_not_used(self, app):
        async with app.run_test() as pilot:
            await pilot.pause()
            assert len(app.query("Footer")) == 0

    async def test_bank_row_changes_the_slot_pane(self, app):
        async with app.run_test() as pilot:
            await pilot.pause()
            bank = app.query_one("#bank-table", DataTable)
            slots = app.query_one("#slot-table", DataTable)
            bank.focus()
            await pilot.pause()
            before = slots.get_row_at(0)
            await pilot.press("down")
            await pilot.press("down")
            await pilot.pause()
            after = slots.get_row_at(0)
            assert after != before
            assert "performances" in str(app.query_one("#detail", Static).content)

    async def test_help_opens_and_closes(self, app):
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("question_mark")
            await pilot.pause()
            assert isinstance(app.screen, HelpModal)
            await pilot.press("escape")
            await pilot.pause()
            assert not isinstance(app.screen, HelpModal)

    async def test_search_filters_the_slot_pane(self, app):
        async with app.run_test() as pilot:
            await pilot.pause()
            search = app.query_one("#search", Input)
            slots = app.query_one("#slot-table", DataTable)
            search.value = "Voice 2"
            await pilot.pause()
            assert slots.row_count == 1
            assert "Voice 2" in str(slots.get_row_at(0))

    async def test_favourite_marks_the_slot(self, app):
        async with app.run_test() as pilot:
            await pilot.pause()
            slots = app.query_one("#slot-table", DataTable)
            slots.focus()
            await pilot.pause()
            await pilot.press("f")
            await pilot.pause()
            assert slots.get_row_at(0)[2] == "♥"

    async def test_reload_keeps_the_browser_populated(self, app):
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("r")
            await pilot.pause()
            assert app.query_one("#bank-table", DataTable).row_count == 6
            assert app.query_one("#slot-table", DataTable).row_count > 0

    async def test_tab_switches_panes(self, app):
        async with app.run_test() as pilot:
            await pilot.pause()
            bank = app.query_one("#bank-table", DataTable)
            slots = app.query_one("#slot-table", DataTable)
            bank.focus()
            await pilot.pause()
            await pilot.press("tab")
            await pilot.pause()
            assert app.focused is slots

    async def test_enter_on_a_bank_focuses_its_slots(self, app):
        async with app.run_test() as pilot:
            await pilot.pause()
            bank = app.query_one("#bank-table", DataTable)
            slots = app.query_one("#slot-table", DataTable)
            bank.focus()
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
            assert app.focused is slots
            assert slots.row_count > 0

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
