# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The two-pane import mapping screen: layout, focus and assignment."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from rich.text import Text
from textual.widgets import DataTable, Static

from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.import_single import ImportSingleScreen
from tg500ed.ui.legend import Legend


def _record(name: str, index: int = 0, **kwargs: Any) -> Any:
    return SimpleNamespace(name=name, mn=index, index=index, **kwargs)


def _screen(  # noqa: PLR0913 - the test seams mirror the screen's
    records: list[Any],
    *,
    first: int = 0,
    count: int = 63,
    bank_key: str = "int1-voices",
    bank_kind: str = "",
    slot_names: list[str] | None = None,
    armed: bool = True,
    **kwargs: Any,
) -> ImportSingleScreen:
    if slot_names is None:
        slot_names = ["INIT VOICE"] * count
    return ImportSingleScreen(
        records,
        bank_key=bank_key,
        bank_label="Internal 1 voices",
        bank_kind=bank_kind,
        first=first,
        count=count,
        slot_names=slot_names,
        source_label="test source",
        gate=SimpleNamespace(armed=armed),
        title="Import test",
        **kwargs,
    )


def _source(screen: ImportSingleScreen) -> DataTable:
    return screen.query_one("#source-table", DataTable)


def _slots(screen: ImportSingleScreen) -> DataTable:
    return screen.query_one("#slot-table", DataTable)


def _status(screen: ImportSingleScreen) -> str:
    return str(screen.query_one("#single-import-status", Static).content)


def _cell(table: DataTable, row: int, column: int) -> str:
    return str(table.get_row_at(row)[column])


def _style_of(table: DataTable, row: int, column: int) -> str:
    """The rendered style of a cell: Text spans, markup, or plain."""
    cell = table.get_row_at(row)[column]
    if isinstance(cell, Text):
        return str(cell.style or "")
    if isinstance(cell, str) and "[" in cell:
        rendered = Text.from_markup(cell)
        return " ".join(str(span.style) for span in rendered.spans)
    return ""


@pytest.mark.asyncio
async def test_voice_bank_panes_hold_the_expected_rows() -> None:
    records = [_record("Alpha", 0), _record("Beta", 1)]
    screen = _screen(
        records,
        slot_names=[f"Current {i:02d}" for i in range(63)],
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        source, slots = _source(screen), _slots(screen)
        assert source.row_count == 2
        assert slots.row_count == 63
        assert [str(c.label) for c in source.columns.values()] == [
            "#",
            "name",
            "target",
            "state",
            "non-ROM",
            "source",
        ]
        assert [str(c.label) for c in slots.columns.values()] == [
            "#",
            "current program",
        ]
        # `#` is the 1-based row number, not the record number (`mn`).
        assert _cell(source, 0, 0) == "1"
        assert _cell(source, 1, 0) == "2"
        assert _cell(source, 0, 1) == "Alpha"
        assert _cell(source, 0, 2) == "--"
        assert _cell(source, 0, 3) == "unassigned"
        assert _cell(slots, 0, 0) == "00"
        assert _cell(slots, 0, 1) == "Current 00"
        assert _cell(slots, 62, 0) == "62"
        assert _cell(slots, 62, 1) == "Current 62"
        assert source.has_focus


@pytest.mark.asyncio
async def test_drum_bank_has_one_destination_row_numbered_63() -> None:
    screen = _screen(
        [_record("Kit", 0)],
        first=63,
        count=1,
        slot_names=["Room Kit"],
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        slots = _slots(screen)
        assert slots.row_count == 1
        assert _cell(slots, 0, 0) == "63"
        assert _cell(slots, 0, 1) == "Room Kit"


@pytest.mark.asyncio
async def test_space_assigns_the_lowest_unused_free_slot() -> None:
    record = _record("Alpha", 0)
    screen = _screen(
        [record],
        count=4,
        slot_names=["Named zero", "", "INIT VOICE", "Named three"],
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("space")
        await pilot.pause()
        assert screen.assignments == [(record, 1)]
        assert _cell(_source(screen), 0, 2) == "01"
        assert _cell(_source(screen), 0, 3) == "write"


@pytest.mark.asyncio
async def test_space_without_a_free_slot_says_so() -> None:
    screen = _screen([_record("Alpha", 0)], count=2, slot_names=["One", "Two"])
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("space")
        await pilot.pause()
        assert screen.assignments == []
        assert "no free destination slot" in _status(screen)


@pytest.mark.asyncio
async def test_assign_all_skips_used_and_non_free_slots() -> None:
    first, second, third = _record("A", 0), _record("B", 1), _record("C", 2)
    screen = _screen(
        [first, second, third],
        count=5,
        slot_names=["Named", "", "INIT VOICE", "Named again", ""],
        initial_assignments={0: 4},
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("A")
        await pilot.pause()
        assert screen.assignments == [(first, 4), (second, 1), (third, 2)]


@pytest.mark.asyncio
async def test_u_unassigns_and_U_clears() -> None:
    first, second = _record("A", 0), _record("B", 1)
    screen = _screen(
        [first, second],
        count=5,
        initial_assignments={0: 0, 1: 1},
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("u")
        await pilot.pause()
        assert screen.assignments == [(second, 1)]
        assert _cell(_source(screen), 0, 2) == "--"
        await pilot.press("down", "U")
        await pilot.pause()
        assert screen.assignments == []
        assert _cell(_source(screen), 1, 2) == "--"


@pytest.mark.asyncio
async def test_digits_then_enter_assigns_that_slot() -> None:
    record = _record("Alpha", 0)
    screen = _screen([record, _record("Beta", 1)])
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("0", "5", "enter")
        await pilot.pause()
        assert screen.assignments == [(record, 5)]
        assert _cell(_source(screen), 0, 2) == "05"


@pytest.mark.asyncio
async def test_typed_digits_are_cleared_when_the_cursor_moves() -> None:
    screen = _screen([_record("A", 0), _record("B", 1)])
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("5")
        await pilot.pause()
        await pilot.press("down", "enter")
        await pilot.pause()
        assert screen.assignments == []


@pytest.mark.asyncio
async def test_enter_in_the_destination_pane_assigns_the_highlighted_slot() -> None:
    record = _record("Alpha", 0)
    screen = _screen([record])
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("tab")
        await pilot.pause()
        assert _slots(screen).has_focus
        await pilot.press("down", "down", "down", "enter")
        await pilot.pause()
        assert screen.assignments == [(record, 3)]


@pytest.mark.asyncio
async def test_a_slot_held_by_another_row_is_refused_and_named() -> None:
    beta = _record("Beta", 1)
    screen = _screen(
        [_record("Alpha", 0), beta],
        initial_assignments={1: 5},
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("0", "5", "enter")
        await pilot.pause()
        assert screen.assignments == [(beta, 5)]
        assert (
            "slot 05 is assigned to row 2 (Beta); unassign it first with u"
            in _status(screen)
        )


@pytest.mark.asyncio
async def test_enter_refuses_a_destination_slot_held_by_another_row() -> None:
    beta = _record("Beta", 1)
    screen = _screen(
        [_record("Alpha", 0), beta],
        initial_assignments={1: 5},
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("down", "down", "down", "down", "down", "enter")
        await pilot.pause()
        assert screen.assignments == [(beta, 5)]
        assert (
            "slot 05 is assigned to row 2 (Beta); unassign it first with u"
            in _status(screen)
        )


@pytest.mark.asyncio
async def test_tab_moves_focus_and_home_end_move_the_focused_cursor() -> None:
    screen = _screen([_record("A", 0), _record("B", 1), _record("C", 2)])
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        assert _source(screen).has_focus
        assert not _slots(screen).has_focus
        await pilot.press("tab")
        await pilot.pause()
        assert _slots(screen).has_focus
        assert not _source(screen).has_focus
        await pilot.press("end")
        await pilot.pause()
        assert _slots(screen).cursor_row == 62
        await pilot.press("tab")
        await pilot.pause()
        assert _source(screen).has_focus
        await pilot.press("end")
        await pilot.pause()
        assert _source(screen).cursor_row == 2
        await pilot.press("home")
        await pilot.pause()
        assert _source(screen).cursor_row == 0
        await pilot.press("shift+tab")
        await pilot.pause()
        assert _slots(screen).has_focus


@pytest.mark.asyncio
async def test_source_cursor_follows_its_slot_without_stealing_focus() -> None:
    screen = _screen(
        [_record("A", 0), _record("B", 1)],
        initial_assignments={1: 7},
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        assert _slots(screen).cursor_row == 0
        await pilot.press("down")
        await pilot.pause()
        assert _slots(screen).cursor_row == 7
        assert _source(screen).has_focus
        assert not _slots(screen).has_focus


@pytest.mark.asyncio
async def test_ctrl_s_dismisses_with_the_pairs_in_source_order() -> None:
    first, second, third = _record("A", 0), _record("B", 1), _record("C", 2)
    screen = _screen(
        [first, second, third],
        initial_assignments={2: 10, 0: 3},
    )
    results: list[Any] = []
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen, results.append)
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert len(results) == 1
        pairs = results[0]
        assert isinstance(pairs, list)
        assert pairs == [(first, 3), (third, 10)]
        assert pairs[0][0] is first
        assert pairs[1][0] is third
        assert isinstance(pairs[0][1], int)
        assert isinstance(pairs[1][1], int)
        assert app.screen is not screen


@pytest.mark.asyncio
async def test_ctrl_s_is_refused_while_the_gate_is_locked() -> None:
    screen = _screen(
        [_record("A", 0)],
        armed=False,
        initial_assignments={0: 0},
    )
    results: list[Any] = []
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen, results.append)
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert results == []
        assert app.screen is screen
        assert "write gate is locked; press w to arm it" in _status(screen)


@pytest.mark.asyncio
async def test_ctrl_s_is_refused_while_bulkpr_is_on() -> None:
    screen = _screen(
        [_record("A", 0)],
        initial_assignments={0: 0},
        protect_check=lambda: True,
    )
    results: list[Any] = []
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen, results.append)
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert results == []
        assert app.screen is screen
        assert (
            "BulkPr is on; bulk writes are ignored. Press p to turn it off."
            in _status(screen)
        )


@pytest.mark.asyncio
async def test_escape_cancels_with_none() -> None:
    screen = _screen([_record("A", 0)])
    results: list[Any] = []
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen, results.append)
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert results == [None]


@pytest.mark.asyncio
async def test_favourites_filter_rebuilds_only_the_source_rows() -> None:
    screen = _screen(
        [
            _record("Alpha", 0, favourite=True),
            _record("Beta", 1, favourite=False),
            _record("Gamma", 2, favourite=True),
        ]
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        source = _source(screen)
        assert source.row_count == 3
        await pilot.press("F")
        await pilot.pause()
        assert source.row_count == 2
        assert _cell(source, 1, 1) == "Gamma ♥"
        await pilot.press("F")
        await pilot.pause()
        assert source.row_count == 1
        assert _cell(source, 0, 1) == "Beta"
        await pilot.press("F")
        await pilot.pause()
        assert source.row_count == 3


@pytest.mark.asyncio
async def test_a_large_source_scrolls_without_moving_the_destination_cursor() -> (
    None
):
    records = [_record(f"Rec {i}", i) for i in range(3000)]
    screen = _screen(records)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        source, slots = _source(screen), _slots(screen)
        assert source.row_count == 3000
        # Park the destination cursor at row 4, then return to the source.
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("down", "down", "down", "down")
        await pilot.pause()
        assert slots.cursor_row == 4
        await pilot.press("tab")
        await pilot.pause()
        assert source.has_focus
        await pilot.press("end")
        await pilot.pause()
        assert source.cursor_row == 2999
        assert slots.cursor_row == 4
        assert source.has_focus


@pytest.mark.asyncio
async def test_a_record_name_containing_markup_is_displayed_literally() -> None:
    screen = _screen(
        [_record("[b]Gold", 0)],
        count=3,
        slot_names=["[b]Current", "INIT VOICE", ""],
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        # DataTable stores the escaped markup source; Rich renders the
        # brackets literally instead of interpreting them as styling.
        source_cell = _cell(_source(screen), 0, 1)
        assert source_cell == r"\[b]Gold"
        assert Text.from_markup(source_cell).plain == "[b]Gold"
        slot_cell = _cell(_slots(screen), 0, 1)
        assert Text.from_markup(slot_cell).plain == "[b]Current"


@pytest.mark.asyncio
async def test_each_review_state_word_and_style_appears() -> None:
    records = [
        _record("Unassigned", 0, raw=b"rec-0"),
        _record("Blank", 1, raw=b"rec-1"),
        _record("InitRec", 2, raw=b"rec-2"),
        _record("New Name", 3, raw=b"rec-3"),
        _record("Different Name", 4, raw=b"same-bytes"),
        _record("Nowhere", 5, raw=b"rec-5"),
    ]
    screen = _screen(
        records,
        count=5,
        slot_names=["", "INIT VOICE", "Old Name", "Held Name", "Unused"],
        slot_payloads=[None, None, b"old-bytes", b"same-bytes", None],
        initial_assignments={1: 0, 2: 1, 3: 2, 4: 3, 5: 99},
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        source, slots = _source(screen), _slots(screen)
        # Unassigned: dim.
        assert _cell(source, 0, 2) == "--"
        assert _cell(source, 0, 3) == "unassigned"
        assert _style_of(source, 0, 3) == "dim"
        # Blank and INIT destinations: plain writes, never identical
        # (no destination bytes were supplied for them).
        assert _cell(source, 1, 3) == "write"
        assert _style_of(source, 1, 3) == ""
        assert _cell(source, 2, 3) == "write"
        assert _style_of(source, 2, 3) == ""
        # Named destination: bold red overwrite.
        assert _cell(source, 3, 2) == "02"
        assert _cell(source, 3, 3) == "overwrite"
        assert _style_of(source, 3, 3) == "bold red"
        # Equal bytes under a different name field: dim identical.
        assert _cell(source, 4, 3) == "identical"
        assert _style_of(source, 4, 3) == "dim"
        # Out-of-bank target: red refused.
        assert _cell(source, 5, 2) == "99"
        assert _cell(source, 5, 3) == "refused"
        assert _style_of(source, 5, 3) == "red"
        assert "outside the destination bank" in screen._state_for(
            5, records[5]
        ).reason
        # Destination numbers: bold when mapped, bold red on
        # overwrite, plain when unmapped.
        assert _style_of(slots, 0, 0) == "bold"
        assert _style_of(slots, 1, 0) == "bold"
        assert _style_of(slots, 2, 0) == "bold red"
        assert _style_of(slots, 3, 0) == "bold"
        assert _style_of(slots, 4, 0) == ""


@pytest.mark.asyncio
async def test_identical_is_byte_based_and_one_changed_byte_is_not() -> None:
    blank_changed = _record("BlankChanged", 0, raw=b"same-bytes?")
    named_changed = _record("NamedChanged", 1, raw=b"same-bytes?")
    screen = _screen(
        [blank_changed, named_changed],
        count=3,
        slot_names=["", "Unused", "Kept"],
        slot_payloads=[b"same-bytes!", None, b"same-bytes!"],
        initial_assignments={0: 0, 1: 2},
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        source = _source(screen)
        # One changed byte: a write into the blank slot and an
        # overwrite of the named one -- never identical.
        assert _cell(source, 0, 3) == "write"
        assert _cell(source, 1, 3) == "overwrite"
        assert screen._state_for(0, blank_changed).state != "identical"
        assert screen._state_for(1, named_changed).state != "identical"


@pytest.mark.asyncio
async def test_overwrite_status_names_the_slot_and_both_programs() -> None:
    record = _record("New Name", 0, raw=b"new-bytes")
    slot_names = ["INIT VOICE"] * 8
    slot_names[5] = "Old Name"
    screen = _screen(
        [record],
        count=8,
        slot_names=slot_names,
        initial_assignments={0: 5},
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        assert _status(screen) == 'will overwrite slot 05: "Old Name" -> "New Name"'
        assert _style_of(_slots(screen), 5, 0) == "bold red"


@pytest.mark.asyncio
async def test_assignment_into_a_blank_slot_says_writes_into_empty_slot() -> None:
    record = _record("Alpha", 0, raw=b"alpha-bytes")
    screen = _screen([record, _record("Beta", 1)], count=10)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("0", "7")
        await pilot.pause()
        assert "target 07  (enter commits" in _status(screen)
        await pilot.press("enter")
        await pilot.pause()
        assert screen.assignments == [(record, 7)]
        assert _status(screen) == "writes into empty slot 07"
        assert _cell(_source(screen), 0, 3) == "write"


@pytest.mark.asyncio
async def test_refused_row_shows_its_reason_and_blocks_review() -> None:
    record = _record("Nowhere", 0, raw=b"nowhere-bytes")
    screen = _screen(
        [record],
        count=5,
        slot_names=["INIT VOICE"] * 5,
        initial_assignments={0: 99},
    )
    results: list[Any] = []
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen, results.append)
        await pilot.pause()
        assert _cell(_source(screen), 0, 3) == "refused"
        assert "slot 99 is outside the destination bank 00-04" in _status(screen)
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert results == []
        assert app.screen is screen
        assert "slot 99 is outside the destination bank 00-04" in _status(screen)


@pytest.mark.asyncio
async def test_assignment_never_clears_a_table(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = _record("Alpha", 0, raw=b"alpha-bytes")
    screen = _screen([record, _record("Beta", 1)], count=4)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        source, slots = _source(screen), _slots(screen)
        calls: list[str] = []

        def _clear(self: Any, *args: Any, **kwargs: Any) -> None:
            calls.append("clear")
            raise AssertionError("DataTable.clear must not be called")

        with monkeypatch.context() as patched:
            patched.setattr(DataTable, "clear", _clear)
            await pilot.press("space")
            await pilot.pause()
        assert calls == []
        assert screen.assignments == [(record, 0)]
        assert source.row_count == 2
        assert slots.row_count == 4
        assert _cell(source, 0, 2) == "00"
        assert _cell(source, 0, 3) == "write"


@pytest.mark.asyncio
async def test_cursor_follow_and_status_do_not_change_assignments() -> None:
    first = _record("A", 0, raw=b"a-bytes")
    second = _record("B", 1, raw=b"b-bytes")
    slot_names = ["INIT VOICE"] * 8
    slot_names[1] = ""
    slot_names[7] = "Old Seven"
    screen = _screen(
        [first, second],
        count=8,
        slot_names=slot_names,
        initial_assignments={0: 7, 1: 1},
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        assert _slots(screen).cursor_row == 7
        assert _status(screen) == 'will overwrite slot 07: "Old Seven" -> "A"'
        await pilot.press("down")
        await pilot.pause()
        assert _slots(screen).cursor_row == 1
        assert _source(screen).has_focus
        assert _status(screen) == "writes into empty slot 01"
        assert screen.assignments == [(first, 7), (second, 1)]
        await pilot.press("up")
        await pilot.pause()
        assert _slots(screen).cursor_row == 7
        assert _status(screen) == 'will overwrite slot 07: "Old Seven" -> "A"'
        assert screen.assignments == [(first, 7), (second, 1)]


@pytest.mark.asyncio
async def test_a_markup_record_assigned_to_a_markup_slot_stays_literal() -> None:
    record = _record("[b]Gold", 0, raw=b"gold-bytes")
    screen = _screen(
        [record],
        count=3,
        slot_names=["[b]Current", "INIT VOICE", ""],
        initial_assignments={0: 0},
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        source_cell = _cell(_source(screen), 0, 1)
        assert Text.from_markup(source_cell).plain == "[b]Gold"
        slot_cell = _cell(_slots(screen), 0, 1)
        assert Text.from_markup(slot_cell).plain == "[b]Current"
        assert _status(screen) == 'will overwrite slot 00: "[b]Current" -> "[b]Gold"'
        assert _style_of(_slots(screen), 0, 0) == "bold red"


@pytest.mark.asyncio
async def test_a_refusal_status_survives_a_cursor_note() -> None:
    screen = _screen(
        [_record("A", 0, raw=b"a-bytes"), _record("B", 1, raw=b"b-bytes")],
        count=4,
        armed=False,
        initial_assignments={0: 0, 1: 1},
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert "write gate is locked; press w to arm it" in _status(screen)
        await pilot.press("down")
        await pilot.pause()
        # The cursor note for the write row must not overwrite the
        # gate refusal with a stale sentence.
        assert "write gate is locked; press w to arm it" in _status(screen)
        assert screen.assignments != []


@pytest.mark.asyncio
async def test_ctrl_s_is_labelled_review() -> None:
    screen = _screen([_record("A", 0)])
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        binding = next(
            item for item in ImportSingleScreen.BINDINGS if item.key == "ctrl+s"
        )
        assert binding.description == "review"
        legend = screen.query_one(Legend)
        assert "ctrl+s review" in str(legend.render())


@pytest.mark.asyncio
async def test_source_column_shows_provenance_and_rows_are_1_based() -> None:
    # Library root (`mn is None`): the `source` column falls back to the
    # record index.  File record (no source bank): the 1-based file
    # position.  Stored slot: bank plus memory number.  The `#` column
    # is none of those: it is the 1-based row number in this list.
    records = [
        SimpleNamespace(name="LibVoice", mn=None, index=2, source_bank="voice"),
        SimpleNamespace(name="FileVoice", mn=5, index=9, source_bank=None),
        SimpleNamespace(name="Stored", mn=7, index=0, source_bank="voice1"),
        SimpleNamespace(name="Markup", mn=3, index=1, source_bank="[b]voice1"),
    ]
    screen = _screen(records, count=4)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        source = _source(screen)
        assert [str(c.label) for c in source.columns.values()][5] == "source"
        assert [_cell(source, row, 0) for row in range(4)] == ["1", "2", "3", "4"]
        assert _cell(source, 0, 5) == "voice 02"
        assert _cell(source, 1, 5) == "#10"
        assert _cell(source, 2, 5) == "voice1 07"
        # Markup in the provenance is escaped like names are.
        markup_cell = _cell(source, 3, 5)
        assert Text.from_markup(markup_cell).plain == "[b]voice1 03"
        # Assigning a row never changes its provenance (or row number).
        await pilot.press("space")
        await pilot.pause()
        assert screen.assignments == [(records[0], 0)]
        assert _cell(source, 0, 0) == "1"
        assert _cell(source, 0, 5) == "voice 02"
        assert _cell(source, 0, 2) == "00"


@pytest.mark.asyncio
async def test_slot_ids_render_and_dismissal_stays_plain_ints() -> None:
    record = _record("New Name", 0, raw=b"new-bytes")
    slot_names = ["INIT VOICE"] * 8
    slot_names[5] = "Old Name"
    screen = _screen(
        [record],
        count=8,
        slot_names=slot_names,
        bank_key="int2-voices",
        bank_kind="voice",
        initial_assignments={0: 5},
    )
    results: list[Any] = []
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen, results.append)
        await pilot.pause()
        assert _cell(_slots(screen), 5, 0) == "I2-05"
        assert _cell(_source(screen), 0, 2) == "I2-05"
        assert _status(screen) == 'will overwrite slot I2-05: "Old Name" -> "New Name"'
        header = str(screen.query_one("#single-import-source", Static).content)
        assert "I2-00-I2-07" in header
        await pilot.press("ctrl+s")
        await pilot.pause()
        # Presentation only: the dismissal still carries the plain slot.
        assert results == [[(record, 5)]]
        assert isinstance(results[0][0][1], int)


@pytest.mark.asyncio
async def test_slot_id_status_and_refusal_sentences() -> None:
    beta = _record("Beta", 1)
    screen = _screen(
        [_record("Alpha", 0), beta],
        bank_key="int2-voices",
        bank_kind="voice",
        initial_assignments={1: 5},
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        assert _cell(_slots(screen), 5, 0) == "I2-05"
        # Held-slot refusal names the slot by its browser id.
        await pilot.press("0", "5", "enter")
        await pilot.pause()
        assert screen.assignments == [(beta, 5)]
        assert (
            "slot I2-05 is assigned to row 2 (Beta); unassign it first with u"
            in _status(screen)
        )
        # Out-of-range refusal gives the range by slot id too.
        await pilot.press("9", "9", "enter")
        await pilot.pause()
        assert "target must be I2-00-I2-62" in _status(screen)
        # A successful write into an empty slot.
        await pilot.press("0", "7", "enter")
        await pilot.pause()
        assert _cell(_source(screen), 0, 2) == "I2-07"
        assert _status(screen) == "writes into empty slot I2-07"


@pytest.mark.asyncio
async def test_slot_id_out_of_bank_reason() -> None:
    record = _record("Nowhere", 0, raw=b"nowhere-bytes")
    screen = _screen(
        [record],
        count=5,
        slot_names=["INIT VOICE"] * 5,
        bank_key="int2-voices",
        bank_kind="voice",
        initial_assignments={0: 99},
    )
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        assert _cell(_source(screen), 0, 2) == "I2-99"
        assert _status(screen) == (
            "slot I2-99 is outside the destination bank I2-00-I2-04"
        )


@pytest.mark.asyncio
async def test_ctrl_s_refuses_uncommitted_typed_target() -> None:
    record = _record("Alpha", 0)
    screen = _screen([record], initial_assignments={0: 3})
    results: list[Any] = []
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen, results.append)
        await pilot.pause()
        await pilot.press("0", "5")
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert results == []
        assert app.screen is screen
        assert _status(screen) == "target 05 is not committed; press enter first"
        assert screen.query_one("#single-import-status", Static).has_class("refused")
        assert screen.assignments == [(record, 3)]
        # Committing with enter first lets the same review through.
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert results == [[(record, 5)]]


@pytest.mark.asyncio
async def test_stray_keys_are_captured_and_refused_on_enter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = _record("Alpha", 0)
    screen = _screen([record], initial_assignments={0: 3})
    app = Tg500edApp(device=DemoDevice(), demo=True)
    calls: list[str] = []
    pushed: list[Any] = []
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        depth = len(app.screen_stack)
        for name in ("restore", "init", "backup", "send", "store"):
            monkeypatch.setattr(
                app,
                f"action_{name}",
                (lambda captured=name: calls.append(captured)),
            )
        real_push = app.push_screen

        def _push_spy(*args: Any, **kwargs: Any) -> Any:
            pushed.append(args[0] if args else kwargs.get("screen"))
            return real_push(*args, **kwargs)

        monkeypatch.setattr(app, "push_screen", _push_spy)
        # A single stray character is held, then refused by enter.
        await pilot.press("x")
        await pilot.pause()
        assert app.screen is screen
        assert screen._entry == "x"
        await pilot.press("enter")
        await pilot.pause()
        assert _status(screen) == "'x' is not a number"
        assert screen.query_one("#single-import-status", Static).has_class("refused")
        assert screen._entry == ""
        # The app's own keys fire nothing while this modal is open.
        for key in ("R", "N", "b", "k", "o"):
            await pilot.press(key)
            await pilot.pause()
            assert app.screen is screen
        assert calls == []
        assert pushed == []
        assert len(app.screen_stack) == depth
        assert screen.assignments == [(record, 3)]
        assert screen._entry == "RNbko"
        await pilot.press("enter")
        await pilot.pause()
        assert _status(screen) == "'RNbko' is not a number"
        assert app.screen is screen


@pytest.mark.asyncio
async def test_panes_stay_on_an_80_column_terminal() -> None:
    assert "width: 96%; max-width: 98%" in ImportSingleScreen.CSS
    assert "width: 62%" in ImportSingleScreen.CSS
    assert "width: 38%" in ImportSingleScreen.CSS
    screen = _screen([_record("Alpha", 0)], count=4)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        outer = screen.query_one("#single-import")
        assert outer.region.width <= 80
        assert outer.region.x + outer.region.width <= 80
        source, slots = _source(screen), _slots(screen)
        assert source.region.width > 0
        assert slots.region.width > 0
        assert source.region.x + source.region.width <= 80
        assert slots.region.x + slots.region.width <= 80
        assert source.row_count == 1
        assert slots.row_count == 4


def _assert_tables_fit(screen: ImportSingleScreen) -> None:
    for table in (_source(screen), _slots(screen)):
        assert table.virtual_size.width <= table.size.width
        rendered = sum(
            column.get_render_width(table) for column in table.columns.values()
        )
        assert rendered <= table.scrollable_content_region.width


@pytest.mark.asyncio
async def test_search_enter_ends_search_keeps_filter_and_space_assigns() -> None:
    gamma = _record("Gamma", 1)
    screen = _screen([_record("Alpha", 0), gamma, _record("Beta", 2)], count=4)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("/")
        await pilot.press("g", "a", "m")
        await pilot.pause()
        assert screen._search_active
        assert screen._search_query == "gam"
        assert _source(screen).row_count == 1
        await pilot.press("enter")
        await pilot.pause()
        # Enter ends the search without committing anything, and the
        # ``gam`` filter stays in force.
        assert not screen._search_active
        assert screen._search_query == "gam"
        assert _source(screen).row_count == 1
        assert _cell(_source(screen), 0, 1) == "Gamma"
        assert screen.assignments == []
        await pilot.press("space")
        await pilot.pause()
        # Space now assigns instead of appending to the query.
        assert screen._search_query == "gam"
        assert screen.assignments == [(gamma, 0)]
        assert _cell(_source(screen), 0, 2) == "00"


@pytest.mark.asyncio
async def test_search_enter_then_digits_are_a_target_not_query() -> None:
    gamma = _record("Gamma", 1)
    screen = _screen([_record("Alpha", 0), gamma, _record("Beta", 2)])
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("/", "g", "a", "m", "enter")
        await pilot.pause()
        assert not screen._search_active
        assert screen._search_query == "gam"
        await pilot.press("0", "5")
        await pilot.pause()
        # Digits buffer a target slot; they are not appended to the query.
        assert screen._search_query == "gam"
        assert screen._entry == "05"
        assert screen.assignments == []
        await pilot.press("enter")
        await pilot.pause()
        assert screen.assignments == [(gamma, 5)]
        assert screen._search_query == "gam"


@pytest.mark.asyncio
async def test_search_escape_still_clears_query_and_filter() -> None:
    screen = _screen([_record("Alpha", 0), _record("Gamma", 1), _record("Beta", 2)])
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("/", "g", "a", "m")
        await pilot.pause()
        assert _source(screen).row_count == 1
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is screen
        assert not screen._search_active
        assert screen._search_query == ""
        assert _source(screen).row_count == 3


def _search_line(screen: ImportSingleScreen) -> Static:
    return screen.query_one("#single-import-search", Static)


@pytest.mark.asyncio
async def test_search_text_lives_on_its_own_line_not_the_status_line() -> None:
    records = [_record("Alpha", 0), _record("Gamma", 1), _record("Gamut", 2)]
    screen = _screen(records)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        assert _search_line(screen).has_class("hidden")
        await pilot.press("/", "g", "a", "m")
        await pilot.pause()
        line = _search_line(screen)
        assert not line.has_class("hidden")
        assert "gam" in str(line.content)
        # A cursor move rewrites the status line ("... is unassigned"); it
        # must not touch the search line the user is typing into.
        await pilot.press("down")
        await pilot.pause()
        assert "unassigned" in _status(screen)
        assert "gam" in str(_search_line(screen).content)
        assert "gam" not in _status(screen)
        await pilot.press("enter")
        await pilot.pause()
        # The accepted filter stays visible for as long as it applies.
        assert not _search_line(screen).has_class("hidden")
        assert "filter: gam" in str(_search_line(screen).content)
        await pilot.press("/", "escape")
        await pilot.pause()
        assert _search_line(screen).has_class("hidden")
        assert _source(screen).row_count == 3


@pytest.mark.asyncio
async def test_s_cycles_the_sort_and_is_not_a_target_digit() -> None:
    records = [_record("Charlie", 0), _record("Alpha", 1), _record("Bravo", 2)]
    screen = _screen(records)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        def names() -> list[str]:
            return [_cell(_source(screen), row, 1) for row in range(3)]

        assert names() == ["Charlie", "Alpha", "Bravo"]
        await pilot.press("s")
        await pilot.pause()
        assert names() == ["Alpha", "Bravo", "Charlie"]
        assert "is not a number" not in _status(screen)
        assert screen._entry == ""
        await pilot.press("s")
        await pilot.pause()
        assert screen._sort_mode == "target"
        await pilot.press("s")
        await pilot.pause()
        assert names() == ["Charlie", "Alpha", "Bravo"]


@pytest.mark.asyncio
async def test_repeated_names_get_numbered_like_the_library() -> None:
    records = [
        _record("SP Big", 0),
        _record("Solo", 1),
        _record("SP Big", 2),
        _record("sp big", 3),
    ]
    screen = _screen(records)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        names = [_cell(_source(screen), row, 1) for row in range(4)]
        assert names == ["SP Big #1", "Solo", "SP Big #2", "sp big #3"]
        # Searching still uses the real name, and the plan keeps it too.
        await pilot.press("/", "s", "o", "l")
        await pilot.pause()
        assert [_cell(_source(screen), 0, 1)] == ["Solo"]
        assert records[0].name == "SP Big"


@pytest.mark.asyncio
async def test_library_favourites_show_a_heart_in_the_source_list() -> None:
    records = [_record("Plain", 0), _record("Loved", 1, favourite=True)]
    screen = _screen(records)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        assert _cell(_source(screen), 0, 1) == "Plain"
        assert _cell(_source(screen), 1, 1) == "Loved ♥"


@pytest.mark.asyncio
async def test_home_and_end_move_the_focused_mapping_pane_cursor() -> None:
    screen = _screen([_record(f"Voice {i}", i) for i in range(3)])
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        source = _source(screen)
        source.focus()
        await pilot.press("end")
        await pilot.pause()
        assert source.cursor_row == source.row_count - 1
        await pilot.press("home")
        await pilot.pause()
        assert source.cursor_row == 0

        slots = _slots(screen)
        slots.focus()
        await pilot.press("end")
        await pilot.pause()
        assert slots.cursor_row == slots.row_count - 1
        await pilot.press("home")
        await pilot.pause()
        assert slots.cursor_row == 0


@pytest.mark.asyncio
async def test_search_line_reports_no_match() -> None:
    screen = _screen([_record("Alpha", 0)])
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("/", "z", "z")
        await pilot.pause()
        assert "no match" in str(_search_line(screen).content)


@pytest.mark.asyncio
async def test_tables_fit_at_120_and_after_terminal_resizes() -> None:
    # Twenty source rows overflow both panes vertically at 80 columns,
    # so the vertical-scrollbar reservation is exercised there too.
    records = [_record(f"Rec {index:02d}", index) for index in range(20)]
    screen = _screen(records)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.push_screen(screen)
        for _ in range(3):
            await pilot.pause()
        _assert_tables_fit(screen)
        wide_name = _source(screen).columns["name"].width
        wide_current = _slots(screen).columns["current"].width
        await pilot.resize_terminal(80, 24)
        for _ in range(3):
            await pilot.pause()
        _assert_tables_fit(screen)
        assert _source(screen).columns["name"].width < wide_name
        assert _slots(screen).columns["current"].width < wide_current
        await pilot.resize_terminal(120, 40)
        for _ in range(3):
            await pilot.pause()
        _assert_tables_fit(screen)
        assert _source(screen).columns["name"].width == wide_name
        assert _slots(screen).columns["current"].width == wide_current
