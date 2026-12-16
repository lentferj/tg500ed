# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Whole/append imports open the mapping pre-filled from the planner.

The whole-bank and append modes route through the same two-pane
mapping screen as a selective import, pre-filled with
:func:`tg500.importplan.propose_whole` / ``propose_append``
assignments.  Accepting the map (``ctrl+s`` through the fence) writes
exactly the slots ``plan_bank`` / ``plan_append`` would have written.
All devices are synthetic fakes; no MIDI port is opened.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest
from textual.widgets import DataTable

sys.path.insert(0, str(Path(__file__).parent))
from test_app_import_write import (
    _fire_import_fence,
    _make_app,
    _memory_bridge,
    _raw_file,
    _writes,
)

from tg500 import banks, dumps, importplan, messages
from tg500ed.screens.import_single import ImportSingleScreen
from vinsynlib.ui.modals import ChoiceScreen

_TARGET = "int1-voices"


async def _wait_for_screen(app: Any, screen_type: type) -> Any:
    for _ in range(500):
        if isinstance(app.screen, screen_type):
            return app.screen
        await asyncio.sleep(0.01)
    return app.screen


async def _drive_to_mapping(app: Any, pilot: Any, mode_index: int) -> Any:
    """Pick *mode_index* (0 whole, 1 append, 2 single) and the first target."""
    await pilot.press(*(["down"] * mode_index), "enter")
    await pilot.pause()
    await pilot.press("enter")  # first target bank: int1-voices
    screen = await _wait_for_screen(app, ImportSingleScreen)
    assert isinstance(screen, ImportSingleScreen)
    await pilot.pause()
    return screen


def _free_slot(mem: Any, slot: int, name: str = "") -> None:
    """Make one int1-voices slot on the fake unit blank (or INIT-named)."""
    data = bytearray(dumps.FORMATS[dumps.FMT_VOICE][1] or 206)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    mem.records[(dumps.FMT_VOICE, 0, slot)] = messages.bulk_dump(
        0, dumps.FMT_VOICE, 0, slot, bytes(data)
    )


async def _accept_mapping_and_write(app: Any, pilot: Any) -> None:
    """Arm, ctrl+s to the plan, ctrl+s to the fence, then fire the fence."""
    from tg500ed.screens.import_plan import ImportPlanScreen

    app.action_arm_write()
    await pilot.press("ctrl+s")
    plan_screen = await _wait_for_screen(app, ImportPlanScreen)
    assert isinstance(plan_screen, ImportPlanScreen)
    await pilot.press("ctrl+s")
    await _fire_import_fence(pilot)


async def _wait_for_writes(mem: Any, names: tuple[str, ...]) -> list[Any]:
    for _ in range(300):
        found = [w for w in _writes(mem) if w.name in names]
        if [w.name for w in found] == list(names):
            return found
        await asyncio.sleep(0.01)
    return [w for w in _writes(mem) if w.name in names]


def _written_slots(mem: Any, names: tuple[str, ...]) -> list[tuple[str, int]]:
    return [
        (w.name, w.mn)
        for w in _writes(mem)
        if w.name in names and w.fmt == dumps.FMT_VOICE and w.mt == 0
    ]


@pytest.mark.asyncio
async def test_whole_mode_opens_mapping_with_propose_whole_assignments(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    names = ("Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta")
    path = _raw_file(tmp_path / "rec.bin", names)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        screen = await _drive_to_mapping(app, pilot, 0)  # Whole bank

        bank = banks.bank(banks.TG500, _TARGET)
        proposal = importplan.propose_whole(app._import_records(), bank)
        assert screen._assignments == dict(proposal.pairs)
        assert screen._assignments == {0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 5}
        assert app._status_text == (
            f"proposed {len(proposal.pairs)} of {proposal.total}; "
            f"{proposal.unplaced} did not fit; "
            f"{proposal.skipped_empty} empty skipped"
        )
        # Slot ids, not bare numbers, in the mapping targets.
        assert screen.bank_kind == "voice"
        source_table = screen.query_one("#source-table", DataTable)
        assert str(source_table.get_row_at(5)[2]) == "I1-05"
        assert str(source_table.get_row_at(0)[2]) == "I1-00"
        slot_table = screen.query_one("#slot-table", DataTable)
        assert "I1-05" in str(slot_table.get_row_at(5)[0])
    assert _writes(mem) == []


@pytest.mark.asyncio
async def test_append_mode_opens_mapping_with_free_slot_assignments(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    _free_slot(mem, 2)
    _free_slot(mem, 5, "INIT VCE")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Alpha", "Beta", "Gamma"))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        bank = banks.bank(banks.TG500, _TARGET)
        destination = importplan.snapshot(bridge, banks.TG500, banks=[_TARGET])
        proposal = importplan.propose_append(
            app._import_records(), bank, destination
        )
        screen = await _drive_to_mapping(app, pilot, 1)  # Append

        assert proposal.pairs == ((0, 2), (1, 5))
        assert screen._assignments == dict(proposal.pairs)
        # Gamma did not fit: only two slots were free.
        assert app._status_text == (
            "proposed 2 of 3; 1 did not fit; 0 empty skipped"
        )
        source_table = screen.query_one("#source-table", DataTable)
        assert str(source_table.get_row_at(0)[2]) == "I1-02"
        assert str(source_table.get_row_at(1)[2]) == "I1-05"
        assert str(source_table.get_row_at(2)[2]) == "--"


@pytest.mark.asyncio
async def test_whole_accepted_mapping_writes_what_plan_bank_writes(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Alpha", "Beta"))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        # Direct planner reference, from the same untouched destination.
        destination = importplan.snapshot(bridge, banks.TG500)
        direct = importplan.Planner(
            app._import_source, destination, target_profile=banks.TG500
        ).plan_bank("", _TARGET)
        expected = [
            (step.source_name, step.target.slot) for step in direct.steps
        ]

        screen = await _drive_to_mapping(app, pilot, 0)
        assert screen._assignments == {0: 0, 1: 1}
        mem.sent.clear()
        await _accept_mapping_and_write(app, pilot)
        await _wait_for_writes(mem, ("Alpha", "Beta"))
        assert _written_slots(mem, ("Alpha", "Beta")) == expected


@pytest.mark.asyncio
async def test_append_accepted_mapping_writes_what_plan_append_writes(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    _free_slot(mem, 2)
    _free_slot(mem, 5, "INIT VCE")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Alpha", "Beta", "Gamma"))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        destination = importplan.snapshot(bridge, banks.TG500)
        direct = importplan.Planner(
            app._import_source, destination, target_profile=banks.TG500
        ).plan_append("", _TARGET)
        expected = [
            (step.source_name, step.target.slot) for step in direct.steps
        ]
        assert expected == [("Alpha", 2), ("Beta", 5)]

        screen = await _drive_to_mapping(app, pilot, 1)
        assert screen._assignments == {0: 2, 1: 5}
        mem.sent.clear()
        await _accept_mapping_and_write(app, pilot)
        await _wait_for_writes(mem, ("Alpha", "Beta"))
        assert _written_slots(mem, ("Alpha", "Beta", "Gamma")) == expected


@pytest.mark.asyncio
async def test_empty_records_are_counted_in_the_proposal_status(
    tmp_path: Path,
) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Alpha", "", "Beta"))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        screen = await _drive_to_mapping(app, pilot, 0)

        # The blank middle record is not a mapping row, but the
        # whole-bank proposal counts it (and keeps Beta at slot 02,
        # exactly as plan_bank does).
        assert [r.name for r in screen._records] == ["Alpha", "Beta"]
        assert screen._assignments == {0: 0, 1: 2}
        assert app._status_text == (
            "proposed 2 of 3; 0 did not fit; 1 empty skipped"
        )


@pytest.mark.asyncio
async def test_whole_mapping_escape_returns_to_the_target_chooser(
    tmp_path: Path,
) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Alpha", "Beta"))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        await _drive_to_mapping(app, pilot, 0)
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Target bank"


@pytest.mark.asyncio
async def test_single_mode_opens_the_mapping_unfilled(tmp_path: Path) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Alpha", "Beta"))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        screen = await _drive_to_mapping(app, pilot, 2)  # Single / multiple

        assert screen._assignments == {}
        assert not app._status_text.startswith("proposed ")
        source_table = screen.query_one("#source-table", DataTable)
        assert str(source_table.get_row_at(0)[2]) == "--"
        # ... but slot ids still apply once a slot is assigned.
        await pilot.press("5", "enter")
        await pilot.pause()
        assert str(source_table.get_row_at(0)[2]) == "I1-05"
