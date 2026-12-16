# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""User-wave library roots reach plan review instead of raising in planning.

The roots exercised here are the real ``SourceRecord`` objects built by
``_library_import_records`` (``mn=None`` for a library root), not stand-ins
with an integer ``mn`` that would mask the ``int(None)`` failure.  A voice
payload is 206 bytes: its name sits in ``dumps.NAME_SLICE``, the wave bank
byte is payload[119] (3 = user RAM) and the wave number is the 14-bit field
in payload[120:122].
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

sys.path.insert(0, "tests")
from test_app_import_write import _make_app, _memory_bridge, _writes

from tg500 import dumps, importplan, model
from tg500.importer import ImportSource, SourceRecord
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.import_plan import ImportPlanScreen


def _voice_payload(name: str, *, wave_bank: int = 3, wave_number: int = 7) -> bytes:
    payload = bytearray(206)
    payload[dumps.NAME_SLICE] = dumps.encode_name(name)
    payload[119] = wave_bank
    payload[120] = (wave_number >> 7) & 0x7F
    payload[121] = wave_number & 0x7F
    return bytes(payload)


def _performance_payload(voice_number: int) -> bytes:
    data = bytearray(dumps.FORMATS[dumps.FMT_PERF][1] or 256)
    data[dumps.NAME_SLICE] = dumps.encode_name("LibPerf")
    bindings = model.PERF_BINDINGS[1]
    bindings.binding("layer_memory_bank").set(data, 2)  # voice3
    bindings.binding("layer_memory").set(data, 0)
    bindings.binding("layer_voice_number").set(data, voice_number)
    bindings.binding("layer_switch").set(data, 1)
    return bytes(data)


def _row(  # noqa: PLR0913 - a compact test-row builder
    kind: str,
    record: bytes,
    *,
    name: str,
    row_id: int = 1,
    source_label: str | None = None,
    source_slot: int | None = None,
    source_path: str = "VINTAGE.G01",
    source_kind: str = "g01",
) -> Any:
    """A sysex-library row shaped like the ones the library screen hands over."""
    return SimpleNamespace(
        id=row_id,
        kind=kind,
        record=record,
        name=name,
        source_label=source_label,
        source_slot=source_slot,
        source_path=source_path,
        source_kind=source_kind,
        favourite=False,
    )


def _demo_app(tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=DemoDevice(),
        demo=True,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )


def _use_library_source(app: Tg500edApp, kind: str, records: list[Any]) -> None:
    app._import_source = ImportSource(
        path=f"sysex library · {kind}",
        container="library",
        records=tuple(records),
        device=None,
    )
    app._import_source_bank = kind
    app._import_from_library = True


def _link_wave_assets(app: Tg500edApp, rows: list[Any]) -> None:
    """Attach the linked-asset metadata ``request_library_import`` captures."""
    app._library_import_rows = list(rows)
    app._library_wave_ids = [int(row.id) for row in rows]
    app._library_wave_sets = [SimpleNamespace(set_digest="set-1")]
    app._library_wave_row_set_digests = ["set-1" for _ in rows]


def test_real_library_roots_with_mn_none_do_not_raise_in_sample_phase(
    tmp_path: Path,
) -> None:
    rows = [
        _row("voice", _voice_payload("First", wave_number=7), name="First", row_id=1),
        _row("voice", _voice_payload("Second", wave_number=9), name="Second", row_id=2),
    ]
    app = _demo_app(tmp_path)
    app._library_source_rows = {"voice": rows}
    roots, records = app._library_import_records("voice", rows)

    # The bug was masked by stand-ins: these are real SourceRecords whose
    # mn is genuinely None, with the row ordinal carried by index.
    assert all(isinstance(root, SourceRecord) for root in roots)
    assert [root.mn for root in roots] == [None, None]
    assert [root.index for root in roots] == [0, 1]
    assert [root.raw[119] for root in roots] == [3, 3]

    _use_library_source(app, "voice", records)
    _link_wave_assets(app, rows)

    app._prepare_sample_phase(SimpleNamespace(steps=()))

    assert app._pending_unresolved_waves == (("voice", 0, 7), ("voice", 1, 9))
    warning = app._pending_sample_warnings[0]
    assert "library import cannot resolve sample assets" in warning
    assert "voice 000 -> wave 07" in warning
    assert "voice 001 -> wave 09" in warning


@pytest.mark.asyncio
async def test_dependency_voice_with_explicit_mn_zero_is_not_missed(
    tmp_path: Path,
) -> None:
    voice_row = _row(
        "voice",
        _voice_payload("LibWave", wave_number=4),
        name="LibWave",
        row_id=1,
        source_label="voice3",
        source_slot=0,
    )
    perf_row = _row(
        "performance",
        _performance_payload(voice_number=0),
        name="LibPerf",
        row_id=2,
        source_label="perf1",
        source_slot=0,
    )
    # The demo snapshot has free slots, so the planner can allocate the
    # pulled-in voice even though its wave bytes match nothing on target.
    app = _demo_app(tmp_path)
    app._library_source_rows = {"voice": [voice_row], "performance": [perf_row]}
    roots, records = app._library_import_records("performance", [perf_row])

    dependency = next(record for record in records if record.kind == dumps.VOICE)
    assert isinstance(dependency, SourceRecord)
    assert roots[0].mn is None
    assert roots[0].index == 0
    # Explicit mn=0 must be retained even though the ordinal index is 1.
    assert dependency.mn == 0
    assert dependency.index == 1
    assert dependency.source_bank == "voice3"

    _use_library_source(app, "performance", records)
    app._import_target_bank = "int1-performances"

    async with app.run_test() as pilot:
        await pilot.pause()
        plan = app._build_single_plan([(roots[0], 0)])
        assert any(step.kind == dumps.VOICE for step in plan.steps)
        app._prepare_sample_phase(plan)

    # _import_records() alone would see only the performance root (the
    # source bank filter); the planned voice dependency is still caught.
    assert app._pending_unresolved_waves == (("voice3", 0, 4),)
    assert "voice3 000 -> wave 04" in app._pending_sample_warnings[0]


@pytest.mark.asyncio
async def test_single_plan_worker_shows_review_for_user_wave_root(
    tmp_path: Path,
) -> None:
    row = _row(
        "voice", _voice_payload("UserWave", wave_number=7), name="UserWave", row_id=11
    )
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    app._library_source_rows = {"voice": [row]}
    roots, records = app._library_import_records("voice", [row])
    assert isinstance(roots[0], SourceRecord)
    assert roots[0].mn is None

    _use_library_source(app, "voice", records)
    _link_wave_assets(app, [row])
    app._import_target_bank = "int1-voices"
    app._import_mode = "single"

    async with app.run_test() as pilot:
        mem.sent.clear()
        app._single_mapping_done_now([(roots[0], 0)])
        for _ in range(300):
            if isinstance(app.screen, ImportPlanScreen):
                break
            await asyncio.sleep(0.01)
        await pilot.pause()

        assert isinstance(app.screen, ImportPlanScreen)
        steps = [
            (step.kind, step.source_name, step.target.bank, step.target.slot)
            for step in app.screen.plan.steps
        ]
        assert steps == [("voice", "UserWave", "int1-voices", 0)]
        assert app._pending_unresolved_waves == (("voice", 0, 7),)
        assert "NoneType" not in getattr(app, "_status_text", "")
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_missing_assets_still_refuse_at_execution_for_mn_none_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = _row(
        "voice", _voice_payload("UserWave", wave_number=7), name="UserWave", row_id=11
    )
    app = Tg500edApp(
        device=cast(Any, SimpleNamespace(transport=object(), channel=0)),
        demo=False,
        port="fake",
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )
    app._library_source_rows = {"voice": [row]}
    roots, records = app._library_import_records("voice", [row])
    assert isinstance(roots[0], SourceRecord)
    assert roots[0].mn is None

    _use_library_source(app, "voice", records)
    # No linked wave assets: the conservative refusal must survive.
    app._library_import_rows = []
    app._library_wave_ids = None
    app._library_wave_sets = []
    app._library_wave_row_set_digests = None

    step = importplan.Step(
        kind=dumps.VOICE,
        target=importplan.Target("int1-voices", 0),
        data=roots[0].raw,
        source_bank=roots[0].source_bank or "",
        source_number=roots[0].index,
        source_name=roots[0].name,
        root=True,
    )
    plan = importplan.ImportPlan(steps=(step,))

    sessions: list[Any] = []
    monkeypatch.setattr(
        app, "_armed_gate_for_write", lambda _op: SimpleNamespace(armed=True)
    )
    monkeypatch.setattr(app, "_bulk_protect_on", lambda: False)
    monkeypatch.setattr(
        app,
        "_fresh_safety",
        lambda *a, **k: SimpleNamespace(directory=str(tmp_path / "safety")),
    )

    def _session(_device: Any, _gate: Any) -> Any:
        sessions.append(True)
        return SimpleNamespace(write=lambda record, action: SimpleNamespace(name="x"))

    monkeypatch.setattr(app, "_shared_session", _session)

    async with app.run_test() as pilot:
        await pilot.pause()
        app._prepare_sample_phase(plan)
        assert app._pending_unresolved_waves == (("voice", 0, 7),)

        ok = app._import_plan_write(plan)

    assert ok is False
    assert sessions == []
    assert "not in the sample plan" in app._status_text
    assert "voice 000 -> wave 07" in app._status_text
