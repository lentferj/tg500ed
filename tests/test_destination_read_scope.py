# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""The pre-mapping destination read covers the target bank only.

A single/multiple voice import reads ``int1-voices`` (63 slot reads)
before the mapping screen and nothing more on confirm.  A performance
whose in-source voice dependency lives in ``int2-voices`` reads its
64-slot target bank before the mapping and only that dependency bank
(63 reads) after ``ctrl+s`` -- never the other writable banks.  A
cancelled pre-read opens no mapping, and a raising or cancelled
dependency read refuses through the plan-failure path with no writes.
All devices are synthetic fakes.
"""

from __future__ import annotations

import asyncio
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from textual.widgets import Static

sys.path.insert(0, "tests")
from test_app_import_write import (
    MemoryDevice,
    _all_records,
    _make_app,
    _memory_bridge,
    _raw_file,
    _writes,
)

from tg500 import banks, dumps, importplan, messages, model
from tg500.bridge import Bridge
from tg500.importer import ImportSource, SourceRecord
from tg500ed.screens.import_single import ImportSingleScreen


def _read_requests(
    mem: Any, fmt: str | None = None, mt: int | None = None
) -> list[tuple[str, int, int]]:
    """Bulk-request (slot read) frames the fake unit has been sent.

    Filtered by format/memory type when given, so unrelated browser
    bank-name loads (e.g. the one-slot setup bank) never pollute the
    destination-read counts.
    """
    out: list[tuple[str, int, int]] = []
    for frame in mem.sent:
        try:
            parsed = messages.parse(frame)
        except Exception:
            continue
        if parsed.kind == messages.KIND_BULK_REQUEST:
            if fmt is not None and parsed.fmt != fmt:
                continue
            if mt is not None and parsed.mt != mt:
                continue
            out.append((str(parsed.fmt), int(parsed.mt), int(parsed.mn)))
    return out


def _status(app: Any) -> str:
    try:
        return str(app.query_one("#status", Static).render())
    except Exception:
        return str(getattr(app, "_status_text", "") or "")


async def _wait_for_screen(app: Any, screen_type: type) -> bool:
    for _ in range(500):
        if isinstance(app.screen, screen_type):
            return True
        await asyncio.sleep(0.01)
    return isinstance(app.screen, screen_type)


async def _wait_for_status(app: Any, text: str) -> None:
    for _ in range(500):
        if text in _status(app):
            return
        await asyncio.sleep(0.01)


def _dependency_voice() -> SourceRecord:
    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name("DepVoice")
    return SourceRecord(
        index=3,
        kind=dumps.VOICE,
        name="DepVoice",
        raw=bytes(data),
        fmt=dumps.FMT_VOICE,
        mt=None,
        mn=3,
        device=None,
        source_bank="int2-voices",
        source_profile="tg500",
    )


def _root_performance() -> SourceRecord:
    data = bytearray(256)
    data[dumps.NAME_SLICE] = dumps.encode_name("RootPerf")
    binding = model.PERF_BINDINGS[1]
    binding.binding("layer_memory_bank").set(data, 1)  # int2-voices
    binding.binding("layer_memory").set(data, 0)
    binding.binding("layer_voice_number").set(data, 3)
    binding.binding("layer_switch").set(data, 1)
    return SourceRecord(
        index=0,
        kind=dumps.PERFORMANCE,
        name="RootPerf",
        raw=bytes(data),
        fmt=dumps.FMT_PERF,
        mt=None,
        mn=0,
        device=None,
        source_bank="perf1",
        source_profile="tg500",
    )


def _performance_app(app: Any) -> None:
    """Stage a performance root plus its int2 voice dependency."""
    app._import_source = ImportSource(
        path="perf.syx",
        container="raw",
        records=(_dependency_voice(), _root_performance()),
        device=None,
    )
    app._import_source_bank = "perf1"
    app._import_mode = "single"
    app._import_target_bank = "int1-performances"


@pytest.mark.asyncio
async def test_voice_import_reads_only_target_before_mapping(tmp_path: Path) -> None:
    from tg500ed.screens.import_plan import ImportPlanScreen

    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Gamma",))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        mem.sent.clear()
        await pilot.press("down", "down", "enter")  # Single / multiple
        await pilot.pause()
        await pilot.press("enter")  # first target bank: int1-voices
        assert await _wait_for_screen(app, ImportSingleScreen)
        await pilot.pause()
        requests = _read_requests(mem, dumps.FMT_VOICE, 0)
        assert len(requests) == 63
        assert [mn for _fmt, _mt, mn in requests] == list(range(63))
        assert _read_requests(mem, dumps.FMT_PERF, 0) == []
        assert _read_requests(mem, dumps.FMT_VOICE, 3) == []
        assert app._import_destination_bank == "int1-voices"
        assert set(app._import_destination.records) == {"int1-voices"}

        await pilot.press("5", "enter")
        await pilot.pause()
        app.action_arm_write()
        await pilot.pause()
        mem.sent.clear()
        await pilot.press("ctrl+s")
        assert await _wait_for_screen(app, ImportPlanScreen)
        await pilot.pause()
        assert _read_requests(mem, dumps.FMT_VOICE, 0) == []
        assert _read_requests(mem, dumps.FMT_VOICE, 3) == []
        assert _read_requests(mem, dumps.FMT_PERF, 0) == []
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_performance_reads_dependency_bank_after_mapping(
    tmp_path: Path,
) -> None:
    from tg500ed.screens.import_plan import ImportPlanScreen

    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    _performance_app(app)
    target = banks.bank(banks.TG500, "int1-performances")
    async with app.run_test() as pilot:
        await pilot.pause()
        mem.sent.clear()
        app._open_import_single(target)
        assert await _wait_for_screen(app, ImportSingleScreen)
        await pilot.pause()
        requests = _read_requests(mem, dumps.FMT_PERF, 0)
        assert len(requests) == 64
        assert [mn for _fmt, _mt, mn in requests] == list(range(64))
        assert _read_requests(mem, dumps.FMT_VOICE, 0) == []
        assert _read_requests(mem, dumps.FMT_VOICE, 3) == []
        assert set(app._import_destination.records) == {"int1-performances"}

        await pilot.press("0", "enter")
        await pilot.pause()
        app.action_arm_write()
        await pilot.pause()
        mem.sent.clear()
        await pilot.press("ctrl+s")
        assert await _wait_for_screen(app, ImportPlanScreen)
        await pilot.pause()
        requests = _read_requests(mem, dumps.FMT_VOICE, 3)
        assert len(requests) == 63
        assert [mn for _fmt, _mt, mn in requests] == list(range(63))
        assert _read_requests(mem, dumps.FMT_PERF, 0) == []
        assert _read_requests(mem, dumps.FMT_VOICE, 0) == []
        assert _writes(mem) == []
        # Only the target and the needed dependency bank were read; the
        # other writable banks stay unread (and refused by the planner).
        assert set(app._plan_destination.records) == {
            "int1-performances",
            "int2-voices",
        }
        assert "int1-voices" in app._plan_destination.unread
        assert app._import_destination is app._plan_destination
        plan = app.screen.plan
        steps = [(step.kind, step.target.bank) for step in plan.steps]
        assert (dumps.VOICE, "int2-voices") in steps
        assert (dumps.PERFORMANCE, "int1-performances") in steps


@pytest.mark.asyncio
async def test_escape_during_pre_read_opens_no_mapping(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_snapshot = importplan.snapshot
    started = threading.Event()
    release = threading.Event()

    def cancelling_snapshot(*args: Any, **kwargs: Any) -> Any:
        started.set()
        release.wait(10)
        cancel = kwargs.get("cancel")
        if cancel is not None and cancel():
            raise importplan.PlanError("snapshot cancelled")
        return real_snapshot(*args, **kwargs)

    monkeypatch.setattr(importplan, "snapshot", cancelling_snapshot)
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    target = banks.bank(banks.TG500, "int1-voices")
    app._import_source = ImportSource(
        path="voice.syx",
        container="raw",
        records=(_dependency_voice(),),
        device=None,
    )
    app._import_source_bank = ""
    app._import_mode = "single"
    async with app.run_test() as pilot:
        await pilot.pause()
        mem.sent.clear()
        app._open_import_single(target)
        try:
            for _ in range(500):
                if started.is_set():
                    break
                await asyncio.sleep(0.01)
            assert started.is_set()
            await pilot.press("escape")
            await pilot.pause()
            assert app._import_cancelled
            assert app._import_read_cancel is not None
            assert app._import_read_cancel.is_set()
            release.set()
            await _wait_for_status(app, "import refused: snapshot cancelled")
            await pilot.pause()
        finally:
            release.set()
        assert "import refused: snapshot cancelled" in _status(app)
        assert not app._import_running
        assert not any(
            isinstance(screen, ImportSingleScreen) for screen in app.screen_stack
        )
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_raising_dependency_read_refuses_with_no_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tg500ed.screens.import_plan import ImportPlanScreen

    real_snapshot = importplan.snapshot
    calls: list[int] = []

    def flaky_snapshot(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) > 1:
            raise RuntimeError("boom dependency read")
        return real_snapshot(*args, **kwargs)

    monkeypatch.setattr(importplan, "snapshot", flaky_snapshot)
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    _performance_app(app)
    target = banks.bank(banks.TG500, "int1-performances")
    async with app.run_test() as pilot:
        await pilot.pause()
        mem.sent.clear()
        app._open_import_single(target)
        assert await _wait_for_screen(app, ImportSingleScreen)
        await pilot.pause()
        await pilot.press("0", "enter")
        await pilot.pause()
        app.action_arm_write()
        await pilot.pause()
        mem.sent.clear()
        await pilot.press("ctrl+s")
        await _wait_for_status(app, "import refused: boom dependency read")
        await pilot.pause()
        assert "import refused: boom dependency read" in _status(app)
        assert not app._import_running
        assert len(calls) == 2
        assert _writes(mem) == []
        assert not any(
            isinstance(screen, ImportPlanScreen) for screen in app.screen_stack
        )


class _CancelDependencyDevice(MemoryDevice):
    """Sets the app cancel flag on the first int2-voices read request."""

    app: Any = None
    armed: bool = False

    def send(self, frame: bytes) -> None:
        super().send(frame)
        if not self.armed or self.app is None:
            return
        try:
            parsed = messages.parse(frame)
        except Exception:
            return
        if (
            parsed.kind == messages.KIND_BULK_REQUEST
            and parsed.fmt == dumps.FMT_VOICE
            and parsed.mt == 3
            and parsed.mn == 0
        ):
            self.armed = False
            self.app._import_cancelled = True


@pytest.mark.asyncio
async def test_cancelled_dependency_read_refuses_with_no_writes(
    tmp_path: Path,
) -> None:
    from tg500ed.screens.import_plan import ImportPlanScreen

    mem = _CancelDependencyDevice(_all_records("Orig"))
    bridge = Bridge(banks.TG500, mem, device_number=15)
    app = _make_app(bridge, tmp_path)
    mem.app = app
    _performance_app(app)
    target = banks.bank(banks.TG500, "int1-performances")
    async with app.run_test() as pilot:
        await pilot.pause()
        mem.sent.clear()
        app._open_import_single(target)
        assert await _wait_for_screen(app, ImportSingleScreen)
        await pilot.pause()
        await pilot.press("0", "enter")
        await pilot.pause()
        app.action_arm_write()
        await pilot.pause()
        mem.sent.clear()
        mem.armed = True
        await pilot.press("ctrl+s")
        await _wait_for_status(app, "snapshot cancelled")
        await pilot.pause()
        assert "import refused: snapshot cancelled" in _status(app)
        assert not app._import_running
        assert _writes(mem) == []
        assert not any(
            isinstance(screen, ImportPlanScreen) for screen in app.screen_stack
        )
        # The dependency read honoured the flag between slots: it
        # stopped well short of the whole 63-slot bank.
        assert 0 < len(_read_requests(mem, dumps.FMT_VOICE, 3)) < 63


@pytest.mark.asyncio
async def test_build_single_plan_reads_only_missing_dependency_banks(
    tmp_path: Path,
) -> None:
    # Direct-call path: a target-only stash gains just the dependency
    # bank, and a second build against the merged stash reads nothing.
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    _performance_app(app)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_destination = importplan.snapshot(
            bridge, banks.TG500, banks=["int1-performances"]
        )
        app._import_destination_bank = "int1-performances"
        perf = app._import_source.records[1]
        mem.sent.clear()
        plan = app._build_single_plan([(perf, 0)])
        requests = _read_requests(mem, dumps.FMT_VOICE, 3)
        assert len(requests) == 63
        assert set(app._plan_destination.records) == {
            "int1-performances",
            "int2-voices",
        }
        assert app._import_destination is app._plan_destination
        assert (dumps.VOICE, "int2-voices") in [
            (step.kind, step.target.bank) for step in plan.steps
        ]
        mem.sent.clear()
        app._build_single_plan([(perf, 0)])
        assert _read_requests(mem, dumps.FMT_VOICE, 3) == []
        assert _read_requests(mem, dumps.FMT_PERF, 0) == []
