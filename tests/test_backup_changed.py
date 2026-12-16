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

"""Changed-slot records beside a backup, and targeted-backup restore.

A targeted (three-slot) backup restores all three records back, and
with the ``changed.json`` beside it listing one slot, only that slot
is written.  The unit is a fake in-memory device, like the one in
``test_backup.py``; no MIDI port is opened.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fake_midi import FakeTransport

from tg500 import backup, banks, dumps, messages
from tg500.backup import ManifestError, RestoreError
from tg500.bridge import Bridge, OpenGate, WriteGate
from tg500ed import cli


class MemoryDevice(FakeTransport):
    """A fake unit that answers bulk requests from a record store."""

    def __init__(self, records: list[dumps.Record]) -> None:
        super().__init__()
        self.records = {
            (record.fmt, record.mt, record.mn): record.raw for record in records
        }

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))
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


def record_for(target: backup.BackupTarget) -> dumps.Record:
    length = dumps.FORMATS[target.fmt][1]
    assert length is not None
    data = bytearray(length)
    name = f"{target.bank[:5]}{target.index:03d}"
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    frame = messages.bulk_dump(0, target.fmt, target.mt, target.mn, bytes(data))
    return dumps.parse_dump(frame)


def all_records() -> list[dumps.Record]:
    return [record_for(target) for target in backup.default_targets()]


def make_bridge(device: FakeTransport, gate: WriteGate | None = None) -> Bridge:
    return Bridge(
        banks.TG500,
        device,
        device_number=15,
        timeout=0.05,
        gate=gate if gate is not None else OpenGate(),
    )


def three_targets() -> tuple[backup.BackupTarget, ...]:
    return backup.default_targets()[:3]


def make_targeted_backup(
    directory: Path,
) -> tuple[backup.Backup, tuple[backup.BackupTarget, ...]]:
    """A three-slot backup, as an import's safety backup would be."""
    targets = three_targets()
    records = [record_for(target) for target in targets]
    result = backup.backup_targets(
        make_bridge(MemoryDevice(records)), directory, targets
    )
    return result, targets


def altered_raw(raw: bytes) -> bytes:
    """The same record with its first data byte changed."""
    parsed = dumps.parse_dump(raw)
    data = bytearray(parsed.data)
    data[0] = (data[0] + 1) & 0x7F
    return messages.bulk_dump(0, parsed.fmt, parsed.mt, parsed.mn, bytes(data))


def altered_device(source: backup.Backup) -> MemoryDevice:
    """A unit holding altered copies of every record in ``source``."""
    device = MemoryDevice(all_records())
    for entry in source.entries:
        raw = (source.directory / entry.file).read_bytes()
        parsed = dumps.parse_dump(raw)
        device.records[(parsed.fmt, parsed.mt, parsed.mn)] = altered_raw(raw)
    return device


def written_records(device: MemoryDevice) -> list[dumps.Record]:
    """The bulk dumps a device was sent, in send order."""
    return [
        dumps.parse_dump(frame)
        for frame in device.sent
        if messages.parse(frame).kind == messages.KIND_BULK_DUMP
    ]


def fake_connect(monkeypatch: pytest.MonkeyPatch, bridge: Bridge) -> None:
    monkeypatch.setattr(cli, "_connect", lambda args: bridge)


# --- the changed-slot record --------------------------------------------------


def test_changed_record_is_exported() -> None:
    assert backup.CHANGED_FILE == "changed.json"
    for name in ("CHANGED_FILE", "record_changed", "read_changed"):
        assert name in backup.__all__


def test_record_changed_writes_ordered_deduplicated_slots(tmp_path: Path) -> None:
    targets = three_targets()
    slots = [
        (targets[2].bank, targets[2].mn),
        (targets[0].bank, targets[0].mn),
        (targets[2].bank, targets[2].mn),
    ]

    assert backup.record_changed(tmp_path, slots) == ""

    document = json.loads((tmp_path / "changed.json").read_text(encoding="utf-8"))
    assert document == {
        "version": 1,
        "slots": [
            {"bank": targets[2].bank, "slot": targets[2].mn},
            {"bank": targets[0].bank, "slot": targets[0].mn},
        ],
    }
    assert backup.read_changed(tmp_path) == (
        (targets[2].bank, targets[2].mn),
        (targets[0].bank, targets[0].mn),
    )


def test_read_changed_is_none_when_absent(tmp_path: Path) -> None:
    assert backup.read_changed(tmp_path / "absent") is None
    source, _targets = make_targeted_backup(tmp_path / "backup")
    assert backup.read_changed(source.directory) is None


@pytest.mark.parametrize(
    "text",
    [
        "{oops",
        "[]",
        '{"version": 99, "slots": []}',
        '{"version": 1}',
        '{"version": 1, "slots": [{"slot": 0}]}',
        '{"version": 1, "slots": [{"bank": "int1-voices", "slot": "0"}]}',
        '{"version": 1, "slots": [{"bank": "int1-voices", "slot": true}]}',
        '{"version": 1, "slots": [{"bank": "int1-voices", "slot": 128}]}',
    ],
)
def test_read_changed_rejects_malformed_records(tmp_path: Path, text: str) -> None:
    (tmp_path / backup.CHANGED_FILE).write_text(text, encoding="utf-8")

    with pytest.raises(ManifestError):
        backup.read_changed(tmp_path)


def test_record_changed_oserror_returns_a_message(tmp_path: Path) -> None:
    """A non-existent directory (never created) reports, never raises."""
    absent = tmp_path / "absent"
    message = backup.record_changed(absent, [("int1-voices", 0)])

    assert message != ""
    assert "changed" in message
    assert str(absent) in message
    assert not absent.exists()

    a_file = tmp_path / "a-file"
    a_file.write_text("not a directory", encoding="utf-8")
    message = backup.record_changed(a_file / "backup", [("int1-voices", 0)])
    assert message != ""


# --- targeted restore -----------------------------------------------------------


def test_targeted_backup_of_three_restores_all_three(tmp_path: Path) -> None:
    source, targets = make_targeted_backup(tmp_path / "backup")
    replay = altered_device(source)

    report = backup.restore_all(make_bridge(replay), source.directory)

    assert report.ok is True
    assert report.restored == tuple(target.label for target in targets)
    written = written_records(replay)
    assert [(record.fmt, record.mt, record.mn) for record in written] == [
        (target.fmt, target.mt, target.mn) for target in targets
    ]
    for entry in source.entries:
        expected = dumps.parse_dump((source.directory / entry.file).read_bytes())
        restored = dumps.parse_dump(
            replay.records[(expected.fmt, expected.mt, expected.mn)]
        )
        assert restored.data == expected.data


def test_restore_only_changed_slot_writes_only_that_slot(tmp_path: Path) -> None:
    source, targets = make_targeted_backup(tmp_path / "backup")
    changed = (targets[1].bank, targets[1].mn)
    assert backup.record_changed(source.directory, [changed]) == ""
    assert backup.read_changed(source.directory) == (changed,)

    replay = altered_device(source)
    before = dict(replay.records)
    report = backup.restore_all(
        make_bridge(replay), source.directory, only=[changed]
    )

    assert report.ok is True
    assert report.restored == (targets[1].label,)
    written = written_records(replay)
    assert len(written) == 1
    assert (written[0].fmt, written[0].mt, written[0].mn) == (
        targets[1].fmt,
        targets[1].mt,
        targets[1].mn,
    )
    for target in targets:
        key = (target.fmt, target.mt, target.mn)
        if (target.bank, target.mn) == changed:
            assert replay.records[key] != before[key]
        else:
            assert replay.records[key] == before[key]


def test_restore_only_absent_slot_raises_before_writing(tmp_path: Path) -> None:
    source, _targets = make_targeted_backup(tmp_path / "backup")
    replay = altered_device(source)

    with pytest.raises(RestoreError, match="int2-voices 5"):
        backup.restore_all(
            make_bridge(replay), source.directory, only=[("int2-voices", 5)]
        )

    assert replay.sent == []


def test_restore_only_empty_restores_nothing(tmp_path: Path) -> None:
    source, _targets = make_targeted_backup(tmp_path / "backup")
    replay = altered_device(source)

    report = backup.restore_all(make_bridge(replay), source.directory, only=[])

    assert report.ok is True
    assert report.restored == ()
    assert replay.sent == []


# --- the restore command --------------------------------------------------------


def test_cli_restore_only_changed_without_record_exits_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source, _targets = make_targeted_backup(tmp_path / "backup")
    assert backup.read_changed(source.directory) is None
    device = MemoryDevice(all_records())
    fake_connect(monkeypatch, make_bridge(device))

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "restore",
            str(source.directory),
            "--safety",
            str(tmp_path / "safety"),
            "--only-changed",
        ]
    )

    assert code == 2
    assert "changed.json" in capsys.readouterr().err
    assert device.sent == []
    assert device.closed


def test_cli_restore_only_changed_writes_only_that_slot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source, targets = make_targeted_backup(tmp_path / "backup")
    changed = (targets[1].bank, targets[1].mn)
    assert backup.record_changed(source.directory, [changed]) == ""
    device = MemoryDevice(all_records())
    fake_connect(monkeypatch, make_bridge(device))

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "restore",
            str(source.directory),
            "--safety",
            str(tmp_path / "safety"),
            "--only-changed",
        ]
    )

    assert code == 0
    written = written_records(device)
    assert len(written) == 1
    assert (written[0].fmt, written[0].mt, written[0].mn) == (
        targets[1].fmt,
        targets[1].mt,
        targets[1].mn,
    )
    out = capsys.readouterr().out
    assert "about to restore 1 record(s)" in out
    assert "restored 1 record(s)" in out
    assert device.closed


def test_cli_restore_targeted_backup_without_flag_restores_all_three(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source, targets = make_targeted_backup(tmp_path / "backup")
    device = MemoryDevice(all_records())
    fake_connect(monkeypatch, make_bridge(device))

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "restore",
            str(source.directory),
            "--safety",
            str(tmp_path / "safety"),
        ]
    )

    assert code == 0
    written = written_records(device)
    assert [(record.fmt, record.mt, record.mn) for record in written] == [
        (target.fmt, target.mt, target.mn) for target in targets
    ]
    out = capsys.readouterr().out
    assert "restored 3 record(s)" in out
    assert device.closed
