# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""One backup per import, recorded with ``changed.json``.

The fresh targeted backup taken by ``_fresh_destination_preflight`` is the
safety backup of the whole import: the plain path takes no second
``_fresh_safety`` dump and the wave path takes no second wave-sender
backup, and ``changed.json`` beside that one backup lists exactly the
slots whose write started.  All devices are synthetic fakes.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from textual.widgets import Static

sys.path.insert(0, "tests")
from test_app_import_write import (
    _FailSlotOneDevice,
    _make_app,
    _memory_bridge,
    _writes,
)

from tg500 import backup, banks, dumps, importplan, messages, sds
from tg500.importer import ImportSource
from tg500ed.screens.library_send import _write_rows

FMT_VOICE = dumps.FMT_VOICE


def _status(app: Any) -> str:
    try:
        return str(app.query_one("#status", Static).render())
    except Exception:
        return str(getattr(app, "_status_text", "") or "")


def _voice_payload(name: str, marker: int = 0) -> bytes:
    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[0] = marker % 256
    return bytes(data)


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


def _set_device_voice(mem: Any, slot: int, name: str, marker: int) -> bytes:
    payload = _voice_payload(name, marker=marker)
    mem.records[(FMT_VOICE, 0, slot)] = messages.bulk_dump(
        0, FMT_VOICE, 0, slot, payload
    )
    return payload


def _device_payload(mem: Any, slot: int) -> bytes:
    return dumps.parse_dump(mem.records[(FMT_VOICE, 0, slot)]).data


def _safety_dirs(tmp_path: Path) -> set[Path]:
    root = tmp_path / "safety"
    if not root.exists():
        return set()
    return {path for path in root.iterdir() if path.is_dir()}


def _new_dirs(tmp_path: Path, before: set[Path], prefix: str) -> list[Path]:
    return sorted(
        path
        for path in _safety_dirs(tmp_path) - before
        if path.name.startswith(prefix)
    )


def _bulk_requests(mem: Any) -> list[Any]:
    out: list[Any] = []
    for frame in mem.sent:
        try:
            parsed = messages.parse(frame)
        except Exception:
            continue
        if parsed.kind == messages.KIND_BULK_REQUEST:
            out.append(parsed)
    return out


@pytest.mark.asyncio
async def test_plain_import_one_fresh_backup_no_whole_unit_reads(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    plan = importplan.ImportPlan(
        steps=(
            _step(3, _voice_payload("Alpha003", marker=5), "Alpha003"),
            _step(4, _voice_payload("Beta004", marker=6), "Beta004"),
        )
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._plan_destination = None
        app._import_destination = None
        app.action_arm_write()
        before = _safety_dirs(tmp_path)
        mem.sent.clear()
        assert app._import_plan_write(plan) is True

        # Exactly one new pre-import* directory: the fresh preflight backup.
        fresh_dirs = _new_dirs(tmp_path, before, "pre-import")
        assert len(fresh_dirs) == 1
        fresh_dir = fresh_dirs[0]
        assert fresh_dir.name.startswith("pre-import-fresh-")
        assert _new_dirs(tmp_path, before, "pre-library-send-") == []
        # The targeted backup holds exactly the two targets, not the unit.
        assert app._fresh_preflight_backup is not None
        assert Path(app._fresh_preflight_backup.directory) == fresh_dir
        assert len(app._fresh_preflight_backup.entries) == 2
        assert app.backup is app._fresh_preflight_backup

        # No whole-unit reads: every bulk request after arming (the fresh
        # preflight read, the session's pre-reads and its read-backs) names
        # one of the written targets only.  The single exception is the
        # BulkPr gate check's setup read, which precedes the preflight.
        requests = _bulk_requests(mem)
        assert requests
        targets = {(FMT_VOICE, 0, 3), (FMT_VOICE, 0, 4)}
        outside = {(r.fmt, r.mt, r.mn) for r in requests} - targets
        assert outside <= {(dumps.FMT_SETUP, 0, 0)}

        assert [w.mn for w in _writes(mem)] == [3, 4]
        assert backup.read_changed(fresh_dir) == (
            ("int1-voices", 3),
            ("int1-voices", 4),
        )
        status = _status(app)
        assert str(fresh_dir) in status
        assert "written 2" in status


@pytest.mark.asyncio
async def test_plain_import_failure_changed_includes_failing_slot(
    tmp_path: Path,
) -> None:
    from test_app_import_write import _all_records

    mem = _FailSlotOneDevice(_all_records("Orig"))
    from tg500.bridge import Bridge

    bridge = Bridge(banks.TG500, mem, device_number=15)
    app = _make_app(bridge, tmp_path)
    plan = importplan.ImportPlan(
        steps=tuple(
            _step(slot, _voice_payload(f"New00{slot}", marker=slot + 1), f"New00{slot}")
            for slot in (0, 1, 2)
        )
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._plan_destination = None
        app._import_destination = None
        app.action_arm_write()
        before = _safety_dirs(tmp_path)
        mem.sent.clear()
        assert app._import_plan_write(plan) is False

        fresh_dirs = _new_dirs(tmp_path, before, "pre-import")
        assert len(fresh_dirs) == 1
        assert [w.mn for w in _writes(mem)] == [0]
        # Slot 0 verified, slot 1 failed in flight, slot 2 never started.
        assert backup.read_changed(fresh_dirs[0]) == (
            ("int1-voices", 0),
            ("int1-voices", 1),
        )
        status = _status(app)
        assert str(fresh_dirs[0]) in status
        assert "failed 1" in status
        assert app.backup is app._fresh_preflight_backup


@pytest.mark.asyncio
async def test_identical_skips_are_not_listed_in_changed(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    same = _device_payload(mem, 3)
    plan = importplan.ImportPlan(
        steps=(
            _step(3, same, "Orig003"),
            _step(4, _voice_payload("Gamma004", marker=11), "Gamma004"),
        )
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._plan_destination = None
        app._import_destination = None
        app.action_arm_write()
        before = _safety_dirs(tmp_path)
        mem.sent.clear()
        assert app._import_plan_write(plan) is True
        assert [(w.fmt, w.mt, w.mn) for w in _writes(mem)] == [(FMT_VOICE, 0, 4)]
        fresh_dirs = _new_dirs(tmp_path, before, "pre-import")
        assert len(fresh_dirs) == 1
        assert backup.read_changed(fresh_dirs[0]) == (("int1-voices", 4),)
        status = _status(app)
        assert "identical 1" in status
        assert str(fresh_dirs[0]) in status


@pytest.mark.asyncio
async def test_nothing_started_changed_absent_or_empty(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        # All-identical success: the loop ends with nothing started, so the
        # record beside the fresh backup is empty (or absent).
        app._plan_destination = None
        app._import_destination = None
        same = _device_payload(mem, 3)
        plan = importplan.ImportPlan(steps=(_step(3, same, "Orig003"),))
        app.action_arm_write()
        mem.sent.clear()
        assert app._import_plan_write(plan) is True
        assert _writes(mem) == []
        assert app._fresh_preflight_backup is not None
        assert backup.read_changed(app._fresh_preflight_backup.directory) in (
            None,
            (),
        )

        # Drift refusal: nothing was written and no changed record appears
        # beside the retained fresh backup.
        reviewed = _voice_payload("Orig003", marker=0x11)
        destination = importplan.Destination.from_profile(
            banks.TG500, {"int1-voices": {3: reviewed}}
        )
        app._plan_destination = destination
        app._import_destination = destination
        _set_device_voice(mem, 3, "Orig003", marker=7)
        drift_plan = importplan.ImportPlan(
            steps=(_step(3, _voice_payload("Alpha003", marker=0x22), "Alpha003"),)
        )
        mem.sent.clear()
        assert app._import_plan_write(drift_plan) is False
        assert _writes(mem) == []
        assert app._fresh_preflight_backup is not None
        assert backup.read_changed(app._fresh_preflight_backup.directory) is None


@pytest.mark.asyncio
async def test_changed_record_error_is_appended_and_never_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    monkeypatch.setattr(
        "tg500.backup.record_changed",
        lambda _directory, _slots: (
            "could not write changed-slot record: disk went away"
        ),
    )
    plan = importplan.ImportPlan(
        steps=(_step(3, _voice_payload("Alpha003", marker=5), "Alpha003"),)
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._plan_destination = None
        app._import_destination = None
        app.action_arm_write()
        mem.sent.clear()
        assert app._import_plan_write(plan) is True
        assert [w.mn for w in _writes(mem)] == [3]
        status = _status(app)
        assert "could not write changed-slot record" in status
        assert "read back and verified" in status


class _FakeSample:
    """A stored sample whose SDS form the wave planner consumes."""

    def __init__(self, number: int, words: tuple[int, ...]) -> None:
        self.number = number
        self.words = words
        self.frames = len(words)

    def to_sds(self) -> sds.SdsSample:
        return sds.SdsSample(
            header=sds.SampleHeader(
                channel=0,
                number=self.number,
                bits=16,
                period_ns=22676,
                frames=len(self.words),
                loop_start=0,
                loop_end=0,
                loop_type=sds.LOOP_OFF,
            ),
            words=self.words,
        )


def _wave_voice_payload(name: str, wave_number: int = 7) -> bytes:
    payload = bytearray(206)
    payload[dumps.NAME_SLICE] = dumps.encode_name(name)
    payload[119] = 3
    payload[120] = (wave_number >> 7) & 0x7F
    payload[121] = wave_number & 0x7F
    return bytes(payload)


def _wave_set() -> SimpleNamespace:
    waveform = SimpleNamespace(
        number=7, name="ProPiano", samples=(4, 5), from_sample=4, to_sample=13
    )
    return SimpleNamespace(
        id=1,
        set_digest="set-1",
        waveforms=(waveform,),
        samples=(_FakeSample(4, (10, 20, 30)), _FakeSample(5, (40, 50, 60))),
        keymaps={
            4: SimpleNamespace(payload=b"K" * 24),
            5: SimpleNamespace(payload=b"M" * 24),
        },
    )


def _linked_wave_app(bridge: Any, tmp_path: Path) -> tuple[Any, Any]:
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
    app._library_wave_sets = [_wave_set()]
    app._library_wave_row_set_digests = ["set-1"]
    return app, roots


@pytest.mark.asyncio
async def test_wave_import_one_record_backup_and_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reviewed wave import writes through the fresh backup only.

    The sample inventory/executor seams are faked (no SDS traffic); the
    record preflight, the record loop and the shared session are real, so
    the supplied fresh backup is the one record backup and ``changed.json``
    beside it lists the written slot.
    """
    slots = [SimpleNamespace(number=n, occupied=False, frames=0) for n in range(4)]
    monkeypatch.setattr("tg500.sampleplan.inventory", lambda *a, **k: list(slots))
    monkeypatch.setattr("tg500.wavedevice.target_sample_digests", lambda *a, **k: {})

    def fake_execute(*_args: Any, **kwargs: Any) -> Any:
        kwargs["record_writer"](None)
        return SimpleNamespace(failed=False, summary="ok")

    monkeypatch.setattr("tg500.sampleexec.execute_sample_import", fake_execute)
    monkeypatch.setattr("tg500.sampleexec.sample_ram_error", lambda *a, **k: None)

    bridge, mem = _memory_bridge("Orig")
    app, roots = _linked_wave_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        plan = app._build_single_plan([(roots[0], 0)])
        app.action_arm_write()
        before = _safety_dirs(tmp_path)
        mem.sent.clear()
        assert app._import_plan_write(plan) is True

        fresh_dirs = _new_dirs(tmp_path, before, "pre-import-fresh-")
        assert len(fresh_dirs) == 1
        # No second record backup from the wave sender's own preflight.
        assert _new_dirs(tmp_path, before, "pre-library-send-") == []
        assert app._fresh_preflight_backup is not None
        assert Path(app._fresh_preflight_backup.directory) == fresh_dirs[0]
        assert backup.read_changed(fresh_dirs[0]) == (("int1-voices", 0),)
        assert [(w.fmt, w.mt, w.mn) for w in _writes(mem)] == [(FMT_VOICE, 0, 0)]


@pytest.mark.asyncio
async def test_wave_record_loop_failure_changed_includes_failing_slot(
    tmp_path: Path,
) -> None:
    """A supplied backup is written through, never re-taken, on failure."""
    from test_app_import_write import _all_records

    mem = _FailSlotOneDevice(_all_records("Orig"))
    from tg500.bridge import Bridge

    bridge = Bridge(banks.TG500, mem, device_number=15)
    app = _make_app(bridge, tmp_path)
    targets = tuple(
        backup.BackupTarget(
            bank="int1-voices",
            index=slot,
            fmt=FMT_VOICE,
            mt=0,
            mn=slot,
            label=f"Int1 voices {slot:03d}",
        )
        for slot in (0, 1)
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        before = _safety_dirs(tmp_path)
        from tg500ed.safety import new_safety_dir

        fresh = backup.backup_complete_targets(
            bridge, new_safety_dir("pre-import-fresh-"), targets
        )
        rows = [
            SimpleNamespace(
                kind="voice",
                record=_voice_payload("Alpha000", marker=1),
                name="Alpha000",
                slot=0,
            ),
            SimpleNamespace(
                kind="voice",
                record=_voice_payload("Beta001", marker=2),
                name="Beta001",
                slot=1,
            ),
        ]
        with pytest.raises(RuntimeError, match="boom on slot 01"):
            _write_rows(app, rows, safety_backup=fresh)
        # The supplied backup was the one used; slot 1 failed in flight.
        assert _new_dirs(tmp_path, before, "pre-library-send-") == []
        assert backup.read_changed(fresh.directory) == (
            ("int1-voices", 0),
            ("int1-voices", 1),
        )
