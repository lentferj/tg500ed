# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Explicit reviewed record targets over a fake device.

Rows carrying a nonempty ``target_bank`` bank key plus an integer absolute
``slot`` must be written exactly there, in the given order, with no
fallback to the first writable bank.  Malformed, ROM, wrong-kind,
duplicate or out-of-range explicit destinations refuse before anything
is sent.  Unannotated rows keep the legacy single-kind behaviour.  No
MIDI port is opened; names are invented.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fake_midi import FakeTransport

from tg500 import backup, banks, dumps, messages
from tg500.bridge import Bridge
from tg500ed.app import Tg500edApp
from tg500ed.screens.library_send import (
    Tg500LibrarySender,
    _plan_write_rows,
    _write_rows,
)
from vinsynlib.ui.library import SourceBank, SourceRow

VOICE_BYTES = dumps.FORMATS[dumps.FMT_VOICE][1] or 206
PERF_BYTES = dumps.FORMATS[dumps.FMT_PERF][1] or 256
MULTI_BYTES = dumps.FORMATS[dumps.FMT_MULTI][1] or 254


def _payload(length: int, name: str) -> bytes:
    data = bytearray(length)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def _voice_bytes(name: str = "Voice") -> bytes:
    return _payload(VOICE_BYTES, name)


def _perf_bytes(name: str = "Perf") -> bytes:
    return _payload(PERF_BYTES, name)


def _multi_bytes(name: str = "Multi") -> bytes:
    return _payload(MULTI_BYTES, name)


@dataclass
class Row:
    name: str
    record: bytes
    kind: str
    slot: Any = None
    target_bank: Any = None
    source_kind: str = ""
    source_label: str = ""
    source_path: str = ""


class MemoryDevice(FakeTransport):
    """A fake unit answering bulk requests from a record store."""

    def __init__(self, records: list[dumps.Record]) -> None:
        super().__init__()
        self.records: dict[tuple[str, int, int], bytes] = {
            (r.fmt, r.mt, r.mn): r.raw for r in records
        }

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))
        if not messages.is_sysex(frame):
            return
        parsed = messages.parse(frame)
        if parsed.kind == messages.KIND_BULK_DUMP:
            record = dumps.parse_dump(frame)
            self.records[(record.fmt, record.mt, record.mn)] = bytes(frame)
        elif parsed.kind == messages.KIND_BULK_REQUEST:
            if parsed.fmt is None or parsed.mt is None or parsed.mn is None:
                return
            stored = self.records.get((parsed.fmt, parsed.mt, parsed.mn))
            if stored is not None:
                self.enqueue(stored)


def _record_for(target: backup.BackupTarget) -> dumps.Record:
    length = dumps.FORMATS[target.fmt][1] or 206
    data = bytearray(length)
    data[dumps.NAME_SLICE] = dumps.encode_name(f"x{target.index:03d}")
    frame = messages.bulk_dump(0, target.fmt, target.mt, target.mn, bytes(data))
    return dumps.parse_dump(frame)


def _all_records() -> list[dumps.Record]:
    return [_record_for(t) for t in backup.default_targets()]


def _memory_bridge() -> tuple[Bridge, MemoryDevice]:
    mem = MemoryDevice(_all_records())
    bridge = Bridge(banks.TG500, mem, device_number=15)
    return bridge, mem


def _writes(mem: MemoryDevice) -> list[dumps.Record]:
    out: list[dumps.Record] = []
    for frame in mem.sent:
        try:
            if messages.parse(frame).kind == messages.KIND_BULK_DUMP:
                out.append(dumps.parse_dump(frame))
        except Exception:
            continue
    return out


def _make_app(device: Any, tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=device,
        demo=False,
        port="fake",
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )


def _spy_backups(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    real_complete = backup.backup_complete_targets
    real_targets = backup.backup_targets
    calls = {"complete": 0, "targets": 0}

    def spy_complete(*args: Any, **kwargs: Any) -> Any:
        calls["complete"] += 1
        return real_complete(*args, **kwargs)

    def spy_targets(*args: Any, **kwargs: Any) -> Any:
        calls["targets"] += 1
        return real_targets(*args, **kwargs)

    monkeypatch.setattr("tg500.backup.backup_complete_targets", spy_complete)
    monkeypatch.setattr("tg500.backup.backup_targets", spy_targets)
    return calls


@pytest.mark.asyncio
async def test_explicit_int2_voice_slot5_writes_mt3_never_int1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")
        await pilot.pause()
        assert app.gate is not None and app.gate.armed
        calls = _spy_backups(monkeypatch)
        mem.sent.clear()

        row = SourceRow(
            name="Explicit",
            record=_voice_bytes("Explicit"),
            kind=dumps.VOICE,
            slot=5,
        )
        object.__setattr__(row, "target_bank", "int2-voices")
        bank = SourceBank(label="test", rows=(row,), library_selection=True)
        Tg500LibrarySender(app).send_planned(bank)

        writes = _writes(mem)
        assert [(w.fmt, w.mt, w.mn) for w in writes] == [(dumps.FMT_VOICE, 3, 5)]
        assert not any(w.mt == 0 and w.mn == 5 for w in writes)
        # Read-back was asked for the Int2 slot, never Int1 slot 5.
        assert any(
            messages.parse(f).kind == messages.KIND_BULK_REQUEST
            and messages.parse(f).mt == 3
            and messages.parse(f).mn == 5
            for f in mem.sent
        )
        assert calls == {"complete": 1, "targets": 0}
        assert app.backup is not None
        assert len(app.backup.entries) == 1
        entry = app.backup.entries[0]
        assert (entry.bank, entry.index, entry.mt, entry.mn) == ("int2-voices", 5, 3, 5)
        assert app.session is not None
        assert app.session.log.last is not None
        assert app.session.log.last.action == (
            "library-send voice Int2 voices 005 (Explicit)"
        )


@pytest.mark.asyncio
async def test_explicit_mixed_rows_write_in_given_order(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")
        await pilot.pause()
        assert app.gate is not None and app.gate.armed

        rows = [
            Row(
                "VoiceOwn",
                _voice_bytes("VoiceOwn"),
                dumps.VOICE,
                slot=5,
                target_bank="int2-voices",
            ),
            Row(
                "PerfOwn",
                _perf_bytes("PerfOwn"),
                dumps.PERFORMANCE,
                slot=2,
                target_bank="int1-performances",
            ),
            Row(
                "MultiOwn",
                _multi_bytes("MultiOwn"),
                dumps.MULTI,
                slot=1,
                target_bank="multi",
            ),
        ]
        payloads = {1: _perf_bytes("PerfOver")}

        mem.sent.clear()
        plan = _plan_write_rows(app, rows, payloads=payloads)
        assert mem.sent == []  # planning sends nothing
        assert plan["explicit"] is True
        assert plan["kinds"] == (dumps.VOICE, dumps.PERFORMANCE, dumps.MULTI)
        assert plan["banks"] == ("int2-voices", "int1-performances", "multi")
        assert [t.bank for t in plan["targets"]] == [
            "int2-voices",
            "int1-performances",
            "multi",
        ]
        assert [(t.mt, t.mn, t.index) for t in plan["targets"]] == [
            (3, 5, 5),
            (0, 2, 2),
            (0, 1, 1),
        ]
        assert [t.label for t in plan["targets"]] == [
            "Int2 voices 005",
            "Int1 performances 002",
            "Multi 001",
        ]
        assert [step["kind"] for step in plan["details"]] == [
            dumps.VOICE,
            dumps.PERFORMANCE,
            dumps.MULTI,
        ]

        mem.sent.clear()
        result = _write_rows(app, rows, payloads=payloads, prepared=plan)
        writes = _writes(mem)
        # Voice before performance/multi, at the exact fmt/mt/mn named;
        # the positional payload override (index 1) replaced only the
        # performance bytes.
        assert [(w.fmt, w.mt, w.mn, w.name) for w in writes] == [
            (dumps.FMT_VOICE, 3, 5, "VoiceOwn"),
            (dumps.FMT_PERF, 0, 2, "PerfOver"),
            (dumps.FMT_MULTI, 0, 1, "MultiOwn"),
        ]
        assert result["slots"] == [5, 2, 1]
        assert result["banks"] == ["int2-voices", "int1-performances", "multi"]
        assert result["kinds"] == [dumps.VOICE, dumps.PERFORMANCE, dumps.MULTI]
        assert app.session is not None
        assert [entry.action for entry in app.session.log] == [
            "library-send voice Int2 voices 005 (VoiceOwn)",
            "library-send performance Int1 performances 002 (PerfOwn)",
            "library-send multi Multi 001 (MultiOwn)",
        ]
        assert app.backup is not None
        assert [(e.bank, e.index, e.mt, e.mn) for e in app.backup.entries] == [
            ("int2-voices", 5, 3, 5),
            ("int1-performances", 2, 0, 2),
            ("multi", 1, 0, 1),
        ]


@pytest.mark.asyncio
async def test_explicit_refusals_write_nothing(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")
        await pilot.pause()
        assert app.gate is not None and app.gate.armed

        def voice(
            name: str = "V",
            *,
            slot: Any = 5,
            bank: Any = "int2-voices",
            record: bytes | None = None,
        ) -> Row:
            return Row(
                name,
                _voice_bytes(name) if record is None else record,
                dumps.VOICE,
                slot=slot,
                target_bank=bank,
            )

        bad_seven = bytearray(_voice_bytes("Bad7"))
        bad_seven[10] = 0x80
        cases: list[tuple[str, list[Row], str]] = [
            (
                "partial annotation",
                [voice("A"), voice("B", bank="")],
                "partial explicit annotations are refused",
            ),
            (
                "missing slot",
                [voice(slot=None)],
                "integer absolute slot",
            ),
            (
                "bool slot",
                [voice(slot=True)],
                "integer absolute slot",
            ),
            (
                "string slot",
                [voice(slot="5")],
                "integer absolute slot",
            ),
            (
                "non-string bank",
                [voice(bank=123)],
                "bank key string",
            ),
            (
                "unknown bank",
                [voice(bank="int9-voices", slot=0)],
                "is not in profile",
            ),
            (
                "ROM bank",
                [voice(bank="pre1-voices", slot=0)],
                "is ROM",
            ),
            (
                "absent bank",
                [voice(bank="card1-voices", slot=0)],
                "is not present",
            ),
            (
                "wrong-kind bank",
                [voice(bank="int1-performances", slot=0)],
                "holds 'performance' records, not the selected 'voice' record",
            ),
            (
                "duplicate destination",
                [voice("A"), voice("B")],
                "duplicate explicit destination",
            ),
            (
                "slot above bank",
                [voice(slot=63)],
                "outside that range",
            ),
            (
                "negative slot",
                [voice(slot=-1)],
                "outside that range",
            ),
            (
                "narrow payload",
                [voice(record=_voice_bytes("Narrow")[:10])],
                "data must be 206 bytes",
            ),
            (
                "wide payload",
                [voice(record=_perf_bytes("Wide"))],
                "data must be 206 bytes",
            ),
            (
                "non-seven-bit payload",
                [voice(record=bytes(bad_seven))],
                "seven-bit",
            ),
        ]
        for label, rows, pattern in cases:
            before_records = dict(mem.records)
            mem.sent.clear()
            with pytest.raises(ValueError, match=pattern):
                _write_rows(app, rows)
            assert mem.sent == [], f"{label}: frames were sent"
            assert mem.records == before_records, f"{label}: store mutated"


@pytest.mark.asyncio
async def test_unannotated_rows_keep_legacy_first_writable_bank(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")
        await pilot.pause()
        assert app.gate is not None and app.gate.armed
        calls = _spy_backups(monkeypatch)
        mem.sent.clear()

        row = Row("Legacy", _voice_bytes("Legacy"), dumps.VOICE, slot=5)
        result = _write_rows(app, [row])

        writes = _writes(mem)
        assert [(w.fmt, w.mt, w.mn) for w in writes] == [(dumps.FMT_VOICE, 0, 5)]
        assert result["slots"] == [5]
        assert result["label"] == "Int1 voices"
        assert calls == {"complete": 0, "targets": 1}
        assert app.session is not None
        assert app.session.log.last is not None
        assert app.session.log.last.action == (
            "library-send voice Int1 voices 005 (Legacy)"
        )
