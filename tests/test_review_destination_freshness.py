# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""A reviewed import re-reads its targets freshly before any mutation.

The reviewed snapshot a plan was built from is compared byte-for-byte
with a fresh complete targeted backup taken at write time, before the
library wave sender, the sample phase or any record write.  Drift --
including a same-name body change -- refuses the whole import with zero
sample/record mutations; an unchanged identical record is skipped from
the fresh payload with zero dumps.  All devices are synthetic fakes.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from textual.widgets import Static

sys.path.insert(0, "tests")
from test_app_import_write import MemoryDevice, _make_app, _memory_bridge, _raw_file

from tg500 import banks, dumps, importer, importplan, messages
from tg500.importer import ImportSource
from tg500ed.screens.library_send import Tg500LibrarySender

FMT_VOICE = dumps.FMT_VOICE


def _status(app: Any) -> str:
    try:
        return str(app.query_one("#status", Static).render())
    except Exception:
        return str(getattr(app, "_status_text", "") or "")


def _writes(mem: Any) -> list[dumps.Record]:
    out: list[dumps.Record] = []
    for frame in mem.sent:
        try:
            if messages.parse(frame).kind == messages.KIND_BULK_DUMP:
                out.append(dumps.parse_dump(frame))
        except Exception:
            continue
    return out


def _voice_payload(name: str, marker: int = 0) -> bytes:
    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[0] = marker % 256
    return bytes(data)


def _set_device_voice(mem: Any, slot: int, name: str, marker: int) -> bytes:
    payload = _voice_payload(name, marker=marker)
    mem.records[(FMT_VOICE, 0, slot)] = messages.bulk_dump(
        0, FMT_VOICE, 0, slot, payload
    )
    return payload


def _device_payload(mem: Any, slot: int) -> bytes:
    return dumps.parse_dump(mem.records[(FMT_VOICE, 0, slot)]).data


def _sparse_destination(slot: int, payload: bytes) -> importplan.Destination:
    """A reviewed snapshot holding only *slot* of the voice bank."""
    return importplan.Destination.from_profile(
        banks.TG500, {"int1-voices": {slot: payload}}
    )


def _step(slot: int, data: bytes, name: str) -> importplan.Step:
    return importplan.Step(
        kind=dumps.VOICE,
        target=importplan.Target("int1-voices", slot),
        data=data,
        source_bank="voice1",
        source_number=slot,
        source_name=name,
        root=True,
    )


def _single_plan(app: Any, tmp_path: Path, names: tuple[str, ...]) -> Any:
    path = _raw_file(tmp_path / "rec.bin", names)
    source = importer.read_import(str(path))
    app._import_source = source
    app._import_target_bank = "int1-voices"
    return app._build_single_plan(
        [(record, slot) for slot, record in enumerate(source.records)]
    )


@pytest.mark.asyncio
async def test_drift_after_review_refuses_before_samples_and_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    sample_calls: list[Any] = []
    monkeypatch.setattr(
        app,
        "_run_sample_phase",
        lambda device, progress=None: sample_calls.append(device) or True,
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        plan = _single_plan(app, tmp_path, ("Alpha", "Beta"))
        app.action_arm_write()
        mem.sent.clear()
        # Same name, different body, after the reviewed snapshot was taken.
        _set_device_voice(mem, 0, "Orig000", marker=0x55)
        assert app._import_plan_write(plan) is False
        assert _writes(mem) == []
        assert sample_calls == []
        status = _status(app)
        assert "changed since review" in status
        assert "Int1 voices 00" in status
        assert "nothing written" in status
        assert app.session is not None
        assert len(app.session.log) == 0
        fresh_backup = app._fresh_preflight_backup
        assert fresh_backup is not None
        assert Path(fresh_backup.directory).exists()
        assert len(fresh_backup.entries) == 2


@pytest.mark.asyncio
async def test_identical_at_review_then_changed_is_not_skipped(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        destination = importplan.snapshot(bridge, banks.TG500)
        app._plan_destination = destination
        app._import_destination = destination
        same = _device_payload(mem, 3)
        plan = importplan.ImportPlan(
            steps=(_step(3, same, "Orig003"),)
        )
        app.action_arm_write()
        mem.sent.clear()
        _set_device_voice(mem, 3, "Orig003", marker=0x2A)
        assert app._import_plan_write(plan) is False
        assert _writes(mem) == []
        assert "changed since review" in _status(app)
        assert "identical 1" not in _status(app)


@pytest.mark.asyncio
async def test_unchanged_identical_is_verified_skip_with_zero_dumps(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        destination = importplan.snapshot(bridge, banks.TG500)
        app._plan_destination = destination
        app._import_destination = destination
        same = _device_payload(mem, 3)
        plan = importplan.ImportPlan(
            steps=(_step(3, same, "Orig003"),)
        )
        app.action_arm_write()
        mem.sent.clear()
        assert app._import_plan_write(plan) is True
        assert _writes(mem) == []
        status = _status(app)
        assert "identical 1" in status
        assert "destination already held identical" in status
        assert app.session is not None
        assert len(app.session.log) == 0


@pytest.mark.asyncio
async def test_no_reviewed_snapshot_uses_fresh_for_identical(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._plan_destination = None
        app._import_destination = None
        same = _device_payload(mem, 3)
        plan = importplan.ImportPlan(
            steps=(_step(3, same, "Orig003"),)
        )
        app.action_arm_write()
        mem.sent.clear()
        assert app._import_plan_write(plan) is True
        assert _writes(mem) == []
        assert "identical 1" in _status(app)
        assert app._fresh_preflight_backup is not None


@pytest.mark.asyncio
async def test_sparse_reviewed_equal_to_proposed_but_live_different_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    sample_calls: list[Any] = []
    monkeypatch.setattr(
        app,
        "_run_sample_phase",
        lambda device, progress=None: sample_calls.append(device) or True,
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        # Sparse reviewed payload equals the proposed payload, but the
        # live slot (marker 0) is different: this must refuse, never
        # report an identical skip from the stale reviewed bytes.
        reviewed = _voice_payload("Orig003", marker=0x2A)
        destination = _sparse_destination(3, reviewed)
        app._plan_destination = destination
        app._import_destination = destination
        plan = importplan.ImportPlan(steps=(_step(3, reviewed, "Orig003"),))
        app.action_arm_write()
        mem.sent.clear()
        assert app._import_plan_write(plan) is False
        assert _writes(mem) == []
        assert sample_calls == []
        status = _status(app)
        assert "changed since review" in status
        assert "Int1 voices 03" in status
        assert "nothing written" in status
        assert "identical 1" not in status
        assert "destination already held identical" not in status
        assert app.session is not None
        assert len(app.session.log) == 0
        assert app._fresh_preflight_backup is not None
        assert len(app._fresh_preflight_backup.entries) == 1


@pytest.mark.asyncio
async def test_sparse_same_name_different_body_drift_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    sample_calls: list[Any] = []
    monkeypatch.setattr(
        app,
        "_run_sample_phase",
        lambda device, progress=None: sample_calls.append(device) or True,
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        # Reviewed and live share the name Orig003; only the body marker
        # differs (and the proposal differs from both).
        destination = _sparse_destination(
            3, _voice_payload("Orig003", marker=0x11)
        )
        app._plan_destination = destination
        app._import_destination = destination
        plan = importplan.ImportPlan(
            steps=(_step(3, _voice_payload("Alpha003", marker=0x22), "Alpha003"),)
        )
        app.action_arm_write()
        mem.sent.clear()
        assert app._import_plan_write(plan) is False
        assert _writes(mem) == []
        assert sample_calls == []
        status = _status(app)
        assert "changed since review" in status
        assert "Int1 voices 03" in status
        assert "nothing written" in status
        assert app.session is not None
        assert len(app.session.log) == 0


@pytest.mark.asyncio
async def test_unchanged_sparse_snapshot_skips_via_fresh_bytes(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        payload = _set_device_voice(mem, 3, "Orig003", marker=7)
        destination = _sparse_destination(3, payload)
        app._plan_destination = destination
        app._import_destination = destination
        plan = importplan.ImportPlan(steps=(_step(3, payload, "Orig003"),))
        app.action_arm_write()
        mem.sent.clear()
        assert app._import_plan_write(plan) is True
        assert _writes(mem) == []
        status = _status(app)
        assert "identical 1" in status
        assert "destination already held identical" in status
        assert app.session is not None
        assert len(app.session.log) == 0
        # The fresh read is a targeted one-slot read, not a bank sweep.
        assert app._fresh_preflight_backup is not None
        assert len(app._fresh_preflight_backup.entries) == 1


@pytest.mark.asyncio
async def test_no_reviewed_snapshot_fresh_reads_and_writes(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._plan_destination = None
        app._import_destination = None
        plan = importplan.ImportPlan(
            steps=(_step(3, _voice_payload("Alpha003", marker=5), "Alpha003"),)
        )
        app.action_arm_write()
        mem.sent.clear()
        assert app._import_plan_write(plan) is True
        assert [(w.fmt, w.mt, w.mn) for w in _writes(mem)] == [(FMT_VOICE, 0, 3)]
        status = _status(app)
        assert "written 1" in status
        assert "identical 0" in status
        assert app._fresh_preflight_backup is not None
        assert len(app._fresh_preflight_backup.entries) == 1


@pytest.mark.asyncio
async def test_failed_fresh_read_refuses_without_mutation(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        plan = _single_plan(app, tmp_path, ("Alpha",))
        app.action_arm_write()
        mem.sent.clear()
        bridge.timeout = 0.15
        del mem.records[(FMT_VOICE, 0, 0)]
        assert app._import_plan_write(plan) is False
        assert _writes(mem) == []
        status = _status(app)
        assert "fresh destination read failed" in status
        assert "nothing written" in status
        assert "fresh safety backup at" in status


@pytest.mark.asyncio
async def test_malformed_target_refused_before_samples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    sample_calls: list[Any] = []
    monkeypatch.setattr(
        app,
        "_run_sample_phase",
        lambda device, progress=None: sample_calls.append(device) or True,
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        destination = importplan.snapshot(bridge, banks.TG500)
        app._plan_destination = destination
        app._import_destination = destination
        plan = importplan.ImportPlan(
            steps=(_step(999, _voice_payload("Alpha"), "Alpha"),)
        )
        app.action_arm_write()
        mem.sent.clear()
        assert app._import_plan_write(plan) is False
        assert _writes(mem) == []
        assert sample_calls == []
        assert "outside the bank" in _status(app)


class _CancelDevice(MemoryDevice):
    """Sets the app's cancel flag after answering one voice request."""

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
            and parsed.fmt == FMT_VOICE
            and parsed.mn == 0
        ):
            self.armed = False
            self.app._import_cancelled = True


@pytest.mark.asyncio
async def test_cancellation_during_fresh_sweep_refuses(
    tmp_path: Path,
) -> None:
    from test_app_import_write import _all_records

    mem = _CancelDevice(_all_records("Orig"))
    from tg500.bridge import Bridge

    bridge = Bridge(banks.TG500, mem, device_number=15)
    app = _make_app(bridge, tmp_path)
    mem.app = app
    async with app.run_test() as pilot:
        await pilot.pause()
        plan = _single_plan(app, tmp_path, ("Alpha", "Beta"))
        app.action_arm_write()
        mem.sent.clear()
        mem.armed = True
        assert app._import_plan_write(plan) is False
        assert _writes(mem) == []
        status = _status(app)
        assert "cancelled" in status
        assert "nothing written" in status


def _wave_voice_payload(name: str, wave_number: int = 7) -> bytes:
    payload = bytearray(206)
    payload[dumps.NAME_SLICE] = dumps.encode_name(name)
    payload[119] = 3
    payload[120] = (wave_number >> 7) & 0x7F
    payload[121] = wave_number & 0x7F
    return bytes(payload)


def _linked_wave_app(bridge: Any, tmp_path: Path) -> tuple[Any, Any, Any]:
    app = _make_app(bridge, tmp_path)
    row = SimpleNamespace(
        id=11,
        kind="voice",
        record=_wave_voice_payload("WaveVoic"),
        name="WaveVoic",
        source_kind="g01",
        source_path="VINTAGE.G01",
        source_label="voice3",
        source_slot=0,
        favourite=False,
    )
    roots, records = app._library_import_records("voice", [row])
    app._import_source = ImportSource(
        path="sysex library · voice",
        container="library",
        records=tuple(records),
        device=None,
    )
    app._import_from_library = True
    app._import_target_bank = "int1-voices"
    app._library_import_rows = [row]
    app._library_wave_ids = [11]
    app._library_wave_sets = [SimpleNamespace(set_digest="set-1")]
    app._library_wave_row_set_digests = ["set-1"]
    return app, roots, row


@pytest.mark.asyncio
async def test_linked_wave_drift_refuses_before_wave_sender(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app, roots, _row = _linked_wave_app(bridge, tmp_path)
    calls: list[Any] = []

    def fake_send_planned(self_sender: Any, selection: Any, **kwargs: Any) -> Any:
        calls.append(selection)
        return SimpleNamespace(
            panel=(), plan=SimpleNamespace(base=0), sent_samples=1
        )

    monkeypatch.setattr(Tg500LibrarySender, "send_planned", fake_send_planned)
    async with app.run_test() as pilot:
        await pilot.pause()
        plan = app._build_single_plan([(roots[0], 0)])
        app.action_arm_write()
        mem.sent.clear()
        _set_device_voice(mem, 0, "Orig000", marker=0x55)
        assert app._import_plan_write(plan) is False
        assert calls == []
        assert _writes(mem) == []
        assert "changed since review" in _status(app)


@pytest.mark.asyncio
async def test_linked_wave_unchanged_reaches_wave_sender(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app, roots, _row = _linked_wave_app(bridge, tmp_path)
    calls: list[Any] = []

    def fake_send_planned(self_sender: Any, selection: Any, **kwargs: Any) -> Any:
        calls.append(selection)
        return SimpleNamespace(
            panel=(), plan=SimpleNamespace(base=0), sent_samples=1
        )

    monkeypatch.setattr(Tg500LibrarySender, "send_planned", fake_send_planned)
    async with app.run_test() as pilot:
        await pilot.pause()
        plan = app._build_single_plan([(roots[0], 0)])
        app.action_arm_write()
        mem.sent.clear()
        assert app._import_plan_write(plan) is True
        assert len(calls) == 1
        assert _writes(mem) == []
        assert app._fresh_preflight_backup is not None
        assert len(app._fresh_preflight_backup.entries) == 1
