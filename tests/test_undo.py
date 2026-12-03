# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from fake_midi import FakeTransport

from tg500 import backup, banks, dumps, messages, undo
from tg500.bridge import Bridge, ReadBackMismatch, WriteGate, WriteRefused


class MemoryDevice(FakeTransport):
    """A fake unit that answers bulk requests from a mutable record store."""

    def __init__(self, records: list[dumps.Record]) -> None:
        super().__init__()
        self.records = {
            (record.fmt, record.mt, record.mn): record.raw for record in records
        }
        self.corrupt_on_write: set[tuple[str, int, int]] = set()

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))
        parsed = messages.parse(frame)
        if parsed.kind == messages.KIND_BULK_DUMP:
            record = dumps.parse_dump(frame)
            key = (record.fmt, record.mt, record.mn)
            raw = bytes(frame)
            if key in self.corrupt_on_write:
                data = bytearray(record.data)
                data[0] ^= 0x01
                raw = messages.bulk_dump(
                    0, record.fmt, record.mt, record.mn, bytes(data)
                )
            self.records[key] = raw
        elif parsed.kind == messages.KIND_BULK_REQUEST:
            if parsed.fmt is None or parsed.mt is None or parsed.mn is None:
                return
            stored = self.records.get((parsed.fmt, parsed.mt, parsed.mn))
            if stored is not None:
                self.enqueue(stored)


def voice(mn: int, name: str, marker: int = 0) -> dumps.Record:
    data = bytearray(int(dumps.FORMATS[dumps.FMT_VOICE][1] or 0))
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[0] = marker
    frame = messages.bulk_dump(0, dumps.FMT_VOICE, 0, mn, bytes(data))
    return dumps.parse_dump(frame)


def device_with(*records: dumps.Record) -> MemoryDevice:
    return MemoryDevice(list(records))


def bridge_with(device: FakeTransport, gate: WriteGate | None) -> Bridge:
    return Bridge(
        banks.TG500,
        device,
        device_number=15,
        timeout=0.05,
        gate=gate,
    )


def valid_backup(tmp_path: Path) -> backup.Backup:
    directory = tmp_path / "backup"
    directory.mkdir(exist_ok=True)
    manifest = directory / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    entry = backup.BackupEntry(
        bank="int1-voices",
        index=0,
        label="Int1 voices 000",
        kind=dumps.VOICE,
        fmt=dumps.FMT_VOICE,
        mt=0,
        mn=0,
        name="Before",
        length=206,
        sha256="0" * 64,
        checksum_ok=True,
        file="int1-voices/000.syx",
    )
    return backup.Backup(
        directory=directory,
        profile="tg500",
        created_utc="2026-12-03T00:00:00+00:00",
        entries=(entry,),
    )


# --- gate -------------------------------------------------------------------


def test_gate_starts_closed_and_refuses() -> None:
    gate = undo.SessionGate()
    assert gate.armed is False
    assert gate.backup is None
    with pytest.raises(WriteRefused, match="closed"):
        gate.check("write voice")


def test_gate_refuses_to_arm_without_a_backup(tmp_path: Path) -> None:
    gate = undo.SessionGate()
    empty = replace(valid_backup(tmp_path), entries=())
    with pytest.raises(undo.BackupRequired, match="without a backup"):
        gate.arm(empty)
    assert gate.armed is False


def test_gate_refuses_to_arm_on_a_checksum_failure(tmp_path: Path) -> None:
    source = valid_backup(tmp_path)
    bad_entry = replace(source.entries[0], checksum_ok=False)
    bad = replace(source, entries=(bad_entry,))
    gate = undo.SessionGate()
    with pytest.raises(undo.BackupRequired, match="checksum"):
        gate.arm(bad)
    assert gate.armed is False


def test_gate_refuses_to_arm_without_a_manifest(tmp_path: Path) -> None:
    source = valid_backup(tmp_path)
    source.manifest_path.unlink()
    gate = undo.SessionGate()
    with pytest.raises(undo.BackupRequired, match="manifest"):
        gate.arm(source)
    assert gate.armed is False


def test_gate_arms_only_after_a_clean_backup_and_can_disarm(tmp_path: Path) -> None:
    source = valid_backup(tmp_path)
    gate = undo.SessionGate()
    gate.arm(source)
    assert gate.armed is True
    assert gate.backup is source
    gate.check("write voice")

    gate.disarm()
    assert gate.armed is False
    with pytest.raises(WriteRefused):
        gate.check("write voice")


# --- session writes ---------------------------------------------------------


def test_write_refuses_without_an_armed_gate_and_sends_nothing(tmp_path: Path) -> None:
    device = device_with(voice(0, "Before", 0x10))
    gate = undo.SessionGate()
    session = undo.WriteSession(bridge_with(device, gate))
    with pytest.raises(WriteRefused):
        session.write(voice(0, "After", 0x20))
    assert device.sent == []
    assert len(session.log) == 0


def test_write_refuses_without_a_gate_object(tmp_path: Path) -> None:
    device = device_with(voice(0, "Before", 0x10))
    session = undo.WriteSession(bridge_with(device, None))
    with pytest.raises(WriteRefused, match="absent"):
        session.write(voice(0, "After", 0x20))
    assert device.sent == []


def test_one_gate_is_shared_by_bridge_and_session(tmp_path: Path) -> None:
    device = device_with(voice(0, "Before", 0x10))
    gate = undo.SessionGate()
    bridge = bridge_with(device, gate)
    session = undo.WriteSession(bridge)
    assert session.gate is gate
    assert bridge.gate is gate

    gate.arm(valid_backup(tmp_path))
    session.write(voice(0, "After", 0x20))
    assert len(session.log) == 1


def test_write_records_the_inverse_and_reads_back(tmp_path: Path) -> None:
    device = device_with(voice(0, "Before", 0x10))
    gate = undo.SessionGate()
    gate.arm(valid_backup(tmp_path))
    session = undo.WriteSession(bridge_with(device, gate))

    written = session.write(voice(0, "After", 0x20), action="rename voice")
    assert written.name == "After"
    assert len(session.log) == 1
    entry = session.log.last
    assert entry is not None
    assert entry.action == "rename voice"
    assert entry.before.name == "Before"
    assert entry.after.name == "After"
    assert dumps.parse_dump(device.records[(dumps.FMT_VOICE, 0, 0)]).name == "After"


def test_write_uses_a_default_action_when_none_is_given(tmp_path: Path) -> None:
    device = device_with(voice(0, "Before", 0x10))
    gate = undo.SessionGate()
    gate.arm(valid_backup(tmp_path))
    session = undo.WriteSession(bridge_with(device, gate))
    session.write(voice(0, "After", 0x20))
    entry = session.log.last
    assert entry is not None
    assert entry.action == "write voice After"


def test_read_back_failure_still_leaves_the_way_back(tmp_path: Path) -> None:
    device = device_with(voice(0, "Before", 0x10))
    device.corrupt_on_write.add((dumps.FMT_VOICE, 0, 0))
    gate = undo.SessionGate()
    gate.arm(valid_backup(tmp_path))
    session = undo.WriteSession(bridge_with(device, gate))

    with pytest.raises(ReadBackMismatch):
        session.write(voice(0, "After", 0x20))
    assert len(session.log) == 1

    device.corrupt_on_write.clear()
    entry = session.undo()
    assert entry is not None
    assert dumps.parse_dump(device.records[(dumps.FMT_VOICE, 0, 0)]).name == "Before"


# --- undo -------------------------------------------------------------------


def test_undo_restores_the_previous_record_and_can_repeat(tmp_path: Path) -> None:
    device = device_with(voice(0, "Before", 0x10))
    gate = undo.SessionGate()
    gate.arm(valid_backup(tmp_path))
    session = undo.WriteSession(bridge_with(device, gate))
    session.write(voice(0, "After", 0x20))

    entry = session.undo()
    assert entry is not None
    assert entry.before.name == "Before"
    assert dumps.parse_dump(device.records[(dumps.FMT_VOICE, 0, 0)]).name == "Before"
    assert len(session.log) == 0

    assert session.undo() is None
    assert dumps.parse_dump(device.records[(dumps.FMT_VOICE, 0, 0)]).name == "Before"


def test_undo_is_last_in_first_out(tmp_path: Path) -> None:
    device = device_with(voice(0, "A", 0x0A))
    gate = undo.SessionGate()
    gate.arm(valid_backup(tmp_path))
    session = undo.WriteSession(bridge_with(device, gate))
    session.write(voice(0, "B", 0x0B))
    session.write(voice(0, "C", 0x0C))
    assert len(session.log) == 2

    assert session.undo() is not None
    assert dumps.parse_dump(device.records[(dumps.FMT_VOICE, 0, 0)]).name == "B"
    assert session.undo() is not None
    assert dumps.parse_dump(device.records[(dumps.FMT_VOICE, 0, 0)]).name == "A"
    assert session.undo() is None


def test_undo_is_gated_and_keeps_the_entry_when_refused(tmp_path: Path) -> None:
    device = device_with(voice(0, "Before", 0x10))
    gate = undo.SessionGate()
    gate.arm(valid_backup(tmp_path))
    session = undo.WriteSession(bridge_with(device, gate))
    session.write(voice(0, "After", 0x20))
    gate.disarm()

    with pytest.raises(WriteRefused):
        session.undo()
    assert len(session.log) == 1
    assert dumps.parse_dump(device.records[(dumps.FMT_VOICE, 0, 0)]).name == "After"

    gate.arm(valid_backup(tmp_path))
    assert session.undo() is not None
    assert dumps.parse_dump(device.records[(dumps.FMT_VOICE, 0, 0)]).name == "Before"


def test_undo_log_orders_and_clears_entries(tmp_path: Path) -> None:
    first = undo.UndoEntry("one", voice(0, "A"), voice(0, "B"))
    second = undo.UndoEntry("two", voice(0, "B"), voice(0, "C"))
    log = undo.UndoLog()
    log.record("one", first.before, first.after)
    log.record("two", second.before, second.after)

    assert len(log) == 2
    assert [entry.action for entry in log] == ["one", "two"]
    assert log.last is not None
    assert log.last.action == "two"
    assert log.pop() is not None
    assert log.pop() is not None
    assert log.pop() is None

    log.record("one", first.before, first.after)
    log.clear()
    assert len(log) == 0
    assert log.last is None
