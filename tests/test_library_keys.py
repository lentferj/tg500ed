# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""The sysex-library window's keys reach their adapters.

The library is the shared ``vinsynlib`` screen; these tests drive its real
keys through the application's wiring.  ``i`` no longer writes directly:
it hands the frozen visible selection to the reviewed import flow
(target bank -> mapping -> plan review -> fence), refusing on the
library's own status line when the gate is locked or there is no port.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from textual.widgets import DataTable, Static

sys.path.insert(0, "tests")
from test_app_import_write import _fire_import_fence, _make_app, _memory_bridge, _writes

from tg500 import dumps, model
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.import_choice import ImportChoiceScreen
from tg500ed.screens.import_plan import ImportPlanScreen
from tg500ed.screens.import_single import ImportSingleScreen
from vinsynlib.ui.library import LibraryScreen


def _voice(name: str) -> bytes:
    data = bytearray((index * 7 + 3) & 0x7F for index in range(206))
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def _plain_voice(name: str) -> bytes:
    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def _performance() -> bytes:
    data = bytearray(256)
    data[dumps.NAME_SLICE] = dumps.encode_name("LibPerf")
    bindings = model.PERF_BINDINGS[1]
    bindings.binding("layer_memory_bank").set(data, 2)  # voice3
    bindings.binding("layer_memory").set(data, 0)
    bindings.binding("layer_voice_number").set(data, 3)
    bindings.binding("layer_switch").set(data, 1)
    return bytes(data)


def _status(screen: LibraryScreen) -> str:
    return str(screen.query_one("#library-status", Static).content)


async def _wait_for_screen(pilot: Any, screen_type: type) -> Any:
    for _ in range(300):
        if isinstance(pilot.app.screen, screen_type):
            return pilot.app.screen
        await asyncio.sleep(0.01)
    return pilot.app.screen


@pytest.mark.asyncio
async def test_library_send_key_refuses_in_demo_before_mapping(
    tmp_path: Path,
) -> None:
    app = Tg500edApp(
        device=DemoDevice(),
        demo=True,
        library_path=str(tmp_path / "library.db"),
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        screen._library.insert_record(_voice("Alpha"), kind=dumps.VOICE, name="Alpha")
        screen._refill_keeping_place()
        await pilot.pause()
        screen.query_one("#library-table", DataTable).focus()

        await pilot.press("i")
        await pilot.pause()

        # The demo app has no port, so the reviewed flow refuses by name
        # before any target choice or mapping screen opens.
        assert "no real MIDI port" in _status(screen)
        assert app.screen is screen


@pytest.mark.asyncio
async def test_library_send_key_opens_target_choice_and_mapping(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        await pilot.pause()
        mem.sent.clear()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        screen._library.insert_record(_voice("Alpha"), kind=dumps.VOICE, name="Alpha")
        screen._refill_keeping_place()
        await pilot.pause()
        screen.query_one("#library-table", DataTable).focus()

        await pilot.press("i")
        await pilot.pause()

        assert isinstance(app.screen, ImportChoiceScreen)
        assert _writes(mem) == []

        await pilot.press("enter")
        mapping = await _wait_for_screen(pilot, ImportSingleScreen)
        assert isinstance(mapping, ImportSingleScreen)
        # The snapshot read the destination (requests only): nothing was
        # written, and the named destination slot shows as overwrite.
        assert _writes(mem) == []
        assert "Orig" in mapping._slot_names[0]
        await pilot.press("0", "enter")
        await pilot.pause()
        state = mapping._state_for(0, mapping._records[0])
        assert state.state == "overwrite"
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_library_send_key_refuses_when_gate_locked(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        screen._library.insert_record(_voice("Alpha"), kind=dumps.VOICE, name="Alpha")
        screen._refill_keeping_place()
        await pilot.pause()
        screen.query_one("#library-table", DataTable).focus()
        mem.sent.clear()

        await pilot.press("i")
        await pilot.pause()

        assert app.screen is screen
        assert "gate" in _status(screen)
        assert "no real MIDI port" not in _status(screen)
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_library_performance_import_pulls_its_voice_dependency(
    tmp_path: Path,
) -> None:
    from tg500 import bundle

    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        screen._library.insert_record(
            _plain_voice("LibVoice"),
            kind=dumps.VOICE,
            name="LibVoice",
            source_kind="g01",
            source_path="VINTAGE.G01",
            source_label="voice3",
            source_slot=3,
        )
        screen._library.insert_record(
            _performance(),
            kind=dumps.PERFORMANCE,
            name="LibPerf",
            source_kind="g01",
            source_path="VINTAGE.G01",
            source_label="perf1",
            source_slot=0,
        )
        screen._refill_keeping_place()
        await pilot.pause()
        performance = next(
            row
            for row in screen._library.list_records()
            if row.kind == dumps.PERFORMANCE
        )

        app.request_library_import(screen, [performance])
        await pilot.pause()
        assert isinstance(app.screen, ImportChoiceScreen)
        await pilot.press("enter")
        mapping = await _wait_for_screen(pilot, ImportSingleScreen)
        assert isinstance(mapping, ImportSingleScreen)
        assert [record.kind for record in mapping._records] == [dumps.PERFORMANCE]

        await pilot.press("0", "enter")
        await pilot.pause()
        await pilot.press("ctrl+s")
        plan_screen = await _wait_for_screen(pilot, ImportPlanScreen)
        assert isinstance(plan_screen, ImportPlanScreen)
        plan = plan_screen.plan
        steps = [(step.kind, step.target.bank, step.target.slot) for step in plan.steps]
        assert (dumps.VOICE, "int1-voices", 0) in steps
        assert (dumps.PERFORMANCE, "int1-performances", 0) in steps
        voice_step = next(step for step in plan.steps if step.kind == dumps.VOICE)
        perf_step = next(
            step for step in plan.steps if step.kind == dumps.PERFORMANCE
        )
        refs = bundle.performance_references(perf_step.data, "tg500")
        assert (refs[0].bank, refs[0].number) == (
            voice_step.target.bank,
            voice_step.target.slot,
        )


@pytest.mark.asyncio
async def test_library_wave_send_reaches_send_selection_after_fence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)

    wave_set = SimpleNamespace(set_digest="set-1")

    class FakeStore:
        closed = False

        def sets_for_records(self, ids: list[int]) -> list[Any]:
            return [wave_set] if ids else []

        def set_for_record(self, record_id: int) -> Any:
            return wave_set

        def close(self) -> None:
            self.closed = True

    fake_store = FakeStore()
    monkeypatch.setattr(
        "tg500ed.librarywavesend.asset_store_for", lambda _app: fake_store
    )
    calls: list[dict[str, Any]] = []

    def fake_send_selection(_app: Any, _store: Any, rows: Any, **kwargs: Any) -> Any:
        calls.append({"rows": list(rows), "kwargs": kwargs})
        return SimpleNamespace(
            panel=(),
            plan=SimpleNamespace(base=0),
            sent_samples=2,
            reused_samples=0,
            panel_warning="",
        )

    monkeypatch.setattr(
        "tg500ed.librarywavesend.send_selection", fake_send_selection
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        await pilot.pause()
        mem.sent.clear()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        voice_id = screen._library.insert_record(
            _voice("Alpha"), kind=dumps.VOICE, name="Alpha"
        )
        screen._refill_keeping_place()
        await pilot.pause()
        screen.query_one("#library-table", DataTable).focus()

        await pilot.press("i")
        await pilot.pause()
        assert isinstance(app.screen, ImportChoiceScreen)
        await pilot.press("enter")
        mapping = await _wait_for_screen(pilot, ImportSingleScreen)
        assert isinstance(mapping, ImportSingleScreen)
        await pilot.press("0", "enter")
        await pilot.pause()
        await pilot.press("ctrl+s")
        plan_screen = await _wait_for_screen(pilot, ImportPlanScreen)
        assert isinstance(plan_screen, ImportPlanScreen)
        await pilot.press("ctrl+s")
        await _fire_import_fence(pilot)
        for _ in range(300):
            if calls:
                break
            await asyncio.sleep(0.01)
        await pilot.pause()

        assert len(calls) == 1
        rows = calls[0]["rows"]
        assert len(rows) == 1
        assert rows[0].slot == 0
        assert bytes(rows[0].record) == _voice("Alpha")
        assert calls[0]["kwargs"].get("ids") == [voice_id]
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_library_preview_key_reaches_the_previewer(tmp_path: Path) -> None:
    app = Tg500edApp(
        device=DemoDevice(),
        demo=True,
        library_path=str(tmp_path / "library.db"),
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        screen._library.insert_record(_voice("Alpha"), kind=dumps.VOICE, name="Alpha")
        screen._refill_keeping_place()
        await pilot.pause()
        screen.query_one("#library-table", DataTable).focus()

        await pilot.press("l")
        await pilot.pause()

        assert "preview:" in _status(screen)
        assert "gate" in _status(screen) or "MIDI" in _status(screen)
