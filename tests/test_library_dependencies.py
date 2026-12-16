# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Library performance imports pull in the voices their layers reference."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tg500 import banks, bundle, dumps, model

sys.path.insert(0, "tests")
from test_app_import_write import _make_app, _memory_bridge


def _voice(name: str = "LibVoice") -> bytes:
    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def _performance(voice_number: int = 3, bank_index: int = 2) -> bytes:
    data = bytearray(256)
    data[dumps.NAME_SLICE] = dumps.encode_name("LibPerf")
    bindings = model.PERF_BINDINGS[1]
    bindings.binding("layer_memory_bank").set(data, bank_index)  # voice3
    bindings.binding("layer_memory").set(data, 0)
    bindings.binding("layer_voice_number").set(data, voice_number)
    bindings.binding("layer_switch").set(data, 1)
    return bytes(data)


def _row(  # noqa: PLR0913 - a compact test-row builder
    kind: str,
    record: bytes,
    *,
    name: str,
    source_label: str,
    source_slot: int,
    source_path: str = "VINTAGE.G01",
    source_kind: str = "g01",
    row_id: int = 1,
    favourite: bool = False,
) -> Any:
    return SimpleNamespace(
        id=row_id,
        kind=kind,
        record=record,
        name=name,
        source_label=source_label,
        source_slot=source_slot,
        source_path=source_path,
        source_kind=source_kind,
        favourite=favourite,
    )


def _app_with(rows: dict[str, list[Any]], tmp_path: Path) -> Any:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    app._library_source_rows = rows
    return app


def test_a_g01_performance_pulls_a_voice_from_another_bank(
    tmp_path: Path,
) -> None:
    voice = _row(
        "voice",
        _voice(),
        name="LibVoice",
        source_label="voice3",
        source_slot=3,
    )
    performance = _row(
        "performance",
        _performance(voice_number=3),
        name="LibPerf",
        source_label="perf1",
        source_slot=0,
        row_id=2,
    )
    app = _app_with({"voice": [voice], "performance": [performance]}, tmp_path)
    roots, records = app._library_import_records("performance", [performance])
    assert len(roots) == 1
    dependency = next(record for record in records if record.kind == "voice")
    assert dependency.source_bank == "voice3"
    assert dependency.mn == 3
    assert dependency.name == "LibVoice"


@pytest.mark.asyncio
async def test_the_plan_rewrites_the_cross_bank_pointer(tmp_path: Path) -> None:
    from tg500.importer import ImportSource

    voice = _row(
        "voice",
        _voice(),
        name="LibVoice",
        source_label="voice3",
        source_slot=3,
    )
    performance = _row(
        "performance",
        _performance(voice_number=3),
        name="LibPerf",
        source_label="perf1",
        source_slot=0,
        row_id=2,
    )
    app = _app_with({"voice": [voice], "performance": [performance]}, tmp_path)
    roots, records = app._library_import_records("performance", [performance])
    app._import_source = ImportSource(
        path="sysex library · performance",
        container="library",
        records=tuple(records),
        device=None,
    )
    app._import_target_bank = "int1-performances"
    async with app.run_test() as pilot:
        await pilot.pause()
        plan = app._build_single_plan([(roots[0], 0)])
        steps = [(step.kind, step.target.bank, step.target.slot) for step in plan.steps]
        assert ("voice", "int1-voices", 0) in steps
        assert ("performance", "int1-performances", 0) in steps
        voice_step = next(step for step in plan.steps if step.kind == "voice")
        perf_step = next(step for step in plan.steps if step.kind == "performance")
        refs = bundle.performance_references(perf_step.data, "tg500")
        assert (refs[0].bank, refs[0].number) == (
            voice_step.target.bank,
            voice_step.target.slot,
        )


@pytest.mark.asyncio
async def test_a_missing_voice_is_left_as_a_warning(tmp_path: Path) -> None:
    from tg500.importer import ImportSource

    performance = _row(
        "performance",
        _performance(voice_number=3),
        name="LibPerf",
        source_label="perf1",
        source_slot=0,
    )
    app = _app_with({"performance": [performance]}, tmp_path)
    roots, records = app._library_import_records("performance", [performance])
    app._import_source = ImportSource(
        path="sysex library · performance",
        container="library",
        records=tuple(records),
        device=None,
    )
    app._import_target_bank = "int1-performances"
    async with app.run_test() as pilot:
        await pilot.pause()
        plan = app._build_single_plan([(roots[0], 0)])
        assert any("not in the source" in warning for warning in plan.warnings)
        assert [step.kind for step in plan.steps] == ["performance"]


async def _missing_dependency_screen(app: Any):
    from tg500.importer import ImportSource

    performance = _row(
        "performance",
        _performance(voice_number=3),
        name="LibPerf",
        source_label="perf1",
        source_slot=0,
    )
    app._library_source_rows = {"performance": [performance]}
    roots, records = app._library_import_records("performance", [performance])
    app._import_source = ImportSource(
        path="sysex library · performance",
        container="library",
        records=tuple(records),
        device=None,
    )
    app._import_target_bank = "int1-performances"
    app._import_mode = "single"
    app._single_mapping_result = [(roots[0], 0)]
    app._import_from_library = True
    return roots


@pytest.mark.asyncio
async def test_missing_dependency_asks_before_showing_the_plan(
    tmp_path: Path,
) -> None:
    from tg500ed.screens.import_plan import ImportPlanScreen
    from vinsynlib.ui.confirm import ConfirmScreen

    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        roots = await _missing_dependency_screen(app)
        plan = app._build_single_plan([(roots[0], 0)])
        app._planning_ready(plan)
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)
        assert "not in the library selection" in app.screen.prompt_text
        await pilot.press("n")
        await pilot.pause()
        assert not isinstance(app.screen, ConfirmScreen)
        # Back to the mapping step; the plan was not shown.
        from tg500ed.screens.import_single import ImportSingleScreen

        assert isinstance(app.screen, ImportSingleScreen)
        assert not isinstance(app.screen, ImportPlanScreen)


@pytest.mark.asyncio
async def test_missing_dependency_can_still_be_confirmed(tmp_path: Path) -> None:
    from tg500ed.screens.import_plan import ImportPlanScreen
    from vinsynlib.ui.confirm import ConfirmScreen

    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        roots = await _missing_dependency_screen(app)
        plan = app._build_single_plan([(roots[0], 0)])
        app._planning_ready(plan)
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.press("y")
        await pilot.pause()
        assert isinstance(app.screen, ImportPlanScreen)


def _performance_with_rom_and_ram_refs() -> bytes:
    data = bytearray(256)
    data[dumps.NAME_SLICE] = dumps.encode_name("TwoRefs")
    first = model.PERF_BINDINGS[1]
    first.binding("layer_memory_bank").set(data, 0)
    first.binding("layer_memory").set(data, 0)  # int1-voices (RAM)
    first.binding("layer_voice_number").set(data, 3)
    first.binding("layer_switch").set(data, 1)
    second = model.PERF_BINDINGS[2]
    second.binding("layer_memory_bank").set(data, 0)
    second.binding("layer_memory").set(data, 1)  # pre1-voices (ROM)
    second.binding("layer_voice_number").set(data, 4)
    second.binding("layer_switch").set(data, 1)
    return bytes(data)


@pytest.mark.asyncio
async def test_mapping_shows_the_non_rom_voice_count(tmp_path: Path) -> None:
    from textual.widgets import DataTable

    from tg500.importer import SourceRecord
    from tg500ed.screens.import_single import ImportSingleScreen

    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    target = banks.bank(banks.TG500, "int1-performances")
    perf = SourceRecord(
        index=0,
        kind="performance",
        name="TwoRefs",
        raw=_performance_with_rom_and_ram_refs(),
        fmt=dumps.FMT_PERF,
        mt=None,
        mn=None,
        device=None,
        source_bank="performance",
        source_profile="tg500",
    )
    voice = SourceRecord(
        index=1,
        kind="voice",
        name="ALibVoice",
        raw=_voice(),
        fmt=dumps.FMT_VOICE,
        mt=None,
        mn=None,
        device=None,
        source_bank="voice",
        source_profile="tg500",
    )
    screen = ImportSingleScreen(
        [perf, voice],
        bank_key=target.key,
        bank_label=target.label,
        first=target.first,
        count=target.count,
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        table = screen.query_one("#source-table", DataTable)
        # Source columns are #, name, target, state, non-ROM.
        assert str(list(table.columns.values())[4].label) == "non-ROM"
        assert table.get_row_at(0)[4] == "1"
        assert table.get_row_at(1)[4] == "-"


def _prelisten_app(tmp_path: Path, *, free_slot: bool = False) -> tuple[Any, Any, Any]:
    from tg500 import messages
    from tg500.importer import ImportSource

    bridge, mem = _memory_bridge("Orig")
    # Make the target voices distinct from the source voice so the planner
    # cannot satisfy the dependency by digest reuse.
    for key, frame in list(mem.records.items()):
        if key[0] != dumps.FMT_VOICE or key[1] != 0:
            continue
        record = dumps.parse_dump(frame)
        data = bytearray(record.data)
        data[0] = 0x22
        mem.records[key] = messages.bulk_dump(0, record.fmt, 0, key[2], bytes(data))
    if free_slot:
        init = bytearray(206)
        init[0] = 0x22
        init[dumps.NAME_SLICE] = dumps.encode_name("Init Vce")
        mem.records[(dumps.FMT_VOICE, 0, 3)] = messages.bulk_dump(
            0, dumps.FMT_VOICE, 0, 3, bytes(init)
        )
    app = _make_app(bridge, tmp_path)
    voice = _row(
        "voice",
        _voice(),
        name="LibVoice",
        source_label="voice3",
        source_slot=3,
    )
    performance = _row(
        "performance",
        _performance(voice_number=3),
        name="LibPerf",
        source_label="perf1",
        source_slot=0,
        row_id=2,
    )
    app._library_source_rows = {"voice": [voice], "performance": [performance]}
    roots, records = app._library_import_records("performance", [performance])
    app._import_source = ImportSource(
        path="sysex library · performance",
        container="library",
        records=tuple(records),
        device=None,
    )
    app._import_target_bank = "int1-performances"
    return app, mem, roots[0]


@pytest.mark.asyncio
async def test_performance_prelisten_strict_needs_a_free_slot(tmp_path: Path) -> None:
    app, _mem, performance = _prelisten_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        result = app._preview_import_record(performance)
        assert "needs free voice slots" in result
        assert "press L" in result


@pytest.mark.asyncio
async def test_performance_prelisten_strict_uses_a_free_slot(tmp_path: Path) -> None:
    app, mem, performance = _prelisten_app(tmp_path, free_slot=True)
    original = bytes(mem.records[(dumps.FMT_VOICE, 0, 3)])
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        result = app._preview_import_record(performance)
        assert result.startswith("pre-listen: verified")
        assert "auditioned" in result
        assert "0 slot(s) borrowed" in result
        assert app.session is not None and len(app.session.log) == 0
        assert (
            dumps.parse_dump(mem.records[(dumps.FMT_VOICE, 0, 3)]).data
            == dumps.parse_dump(original).data
        )


@pytest.mark.asyncio
async def test_performance_prelisten_overwrite_restores_borrowed_slot(
    tmp_path: Path,
) -> None:
    app, mem, performance = _prelisten_app(tmp_path)
    original = bytes(mem.records[(dumps.FMT_VOICE, 0, 62)])
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        result = app._preview_import_record(performance, overwrite=True)
        assert result.startswith("pre-listen: verified")
        assert "auditioned" in result
        assert "restored" in result
        assert "1 slot(s) borrowed" in result
        assert app.session is not None and len(app.session.log) == 0
        assert (
            dumps.parse_dump(mem.records[(dumps.FMT_VOICE, 0, 62)]).data
            == dumps.parse_dump(original).data
        )
