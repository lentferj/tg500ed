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

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from fake_midi import FakeTransport

from tg500 import backup, banks, dumps, messages
from tg500.backup import (
    BackupChecksumError,
    ManifestError,
    RestoreError,
    RestoreMismatchError,
)
from tg500.bridge import Bridge, ClosedGate, OpenGate, WriteGate, WriteRefused


class MemoryDevice(FakeTransport):
    """A fake unit that answers bulk requests from a record store."""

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
                    0,
                    record.fmt,
                    record.mt,
                    record.mn,
                    bytes(data),
                )
            self.records[key] = raw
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


def manifest_document(directory: Path) -> dict[str, Any]:
    return json.loads((directory / "manifest.json").read_text(encoding="utf-8"))


def write_manifest(directory: Path, document: dict[str, Any]) -> None:
    (directory / "manifest.json").write_text(json.dumps(document), encoding="utf-8")


# --- targets ----------------------------------------------------------------


def test_default_set_is_the_w1_internal_set() -> None:
    targets = backup.default_targets()
    assert len(targets) == 213
    keys = {target.bank for target in targets}
    assert keys == set(backup.BACKUP_BANKS) | {backup.EDIT_BUFFER_BANK}
    assert not any("pre" in key or "card" in key for key in keys)


def test_default_set_counts_voices_performances_multis_and_drums() -> None:
    targets = backup.default_targets()
    assert sum(target.bank == "int1-voices" for target in targets) == 63
    assert sum(target.bank == "int2-voices" for target in targets) == 63
    assert sum(target.bank == "int1-performances" for target in targets) == 64
    assert sum(target.bank == "multi" for target in targets) == 16
    drums = [target for target in targets if target.bank.endswith("-drum")]
    assert [(target.bank, target.mn) for target in drums] == [
        ("int1-drum", 63),
        ("int2-drum", 63),
    ]
    assert all(target.fmt == dumps.FMT_DRUM for target in drums)


def test_edit_buffers_are_memory_type_127() -> None:
    edits = [
        target
        for target in backup.default_targets()
        if target.bank == backup.EDIT_BUFFER_BANK
    ]
    assert [target.fmt for target in edits] == list(backup.EDIT_BUFFER_FORMATS)
    assert all(target.mt == 127 and target.mn == 0 for target in edits)


def test_default_set_is_tg500_only() -> None:
    with pytest.raises(backup.BackupError, match="TG500"):
        backup.default_targets(banks.SY85)


# --- backup -----------------------------------------------------------------


def test_backup_writes_one_file_per_record_and_a_manifest(tmp_path: Path) -> None:
    device = MemoryDevice(all_records())
    result = backup.backup_all(make_bridge(device), tmp_path / "backup")

    assert result.profile == "tg500"
    assert len(result.entries) == 213
    assert result.checksum_failures == ()
    assert result.manifest_path.exists()

    files = sorted(
        path.relative_to(result.directory).as_posix()
        for path in result.directory.rglob("*.syx")
    )
    assert len(files) == 213
    assert sorted(entry.file for entry in result.entries) == files

    for entry in result.entries:
        raw = (result.directory / entry.file).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == entry.sha256
        assert entry.length == dumps.FORMATS[entry.fmt][1]
        assert entry.checksum_ok is True


def test_manifest_has_the_documented_fields(tmp_path: Path) -> None:
    device = MemoryDevice(all_records())
    result = backup.backup_all(make_bridge(device), tmp_path / "backup")
    document = manifest_document(result.directory)

    assert document["format"] == backup.MANIFEST_FORMAT
    assert document["version"] == backup.MANIFEST_VERSION
    assert document["record_count"] == 213
    assert document["profile"] == "tg500"
    entry = document["records"][0]
    for field in (
        "bank",
        "index",
        "kind",
        "fmt",
        "mt",
        "mn",
        "name",
        "length",
        "sha256",
        "checksum_ok",
        "file",
    ):
        assert field in entry


def test_backup_refuses_a_non_empty_destination(tmp_path: Path) -> None:
    destination = tmp_path / "backup"
    destination.mkdir()
    (destination / "already-here").write_text("x", encoding="utf-8")
    device = MemoryDevice(all_records())
    with pytest.raises(backup.BackupExists):
        backup.backup_all(make_bridge(device), destination)
    assert device.sent == []


def test_backup_refuses_a_destination_that_is_a_file(tmp_path: Path) -> None:
    destination = tmp_path / "backup"
    destination.write_text("not a directory", encoding="utf-8")
    device = MemoryDevice(all_records())
    with pytest.raises(backup.BackupExists, match="not a directory"):
        backup.backup_all(make_bridge(device), destination)
    assert device.sent == []


def test_bad_checksum_is_written_listed_and_reported(tmp_path: Path) -> None:
    records = all_records()
    frame = bytearray(records[0].raw)
    frame[-2] ^= 0x01
    records[0] = dumps.parse_dump(bytes(frame))
    device = MemoryDevice(records)

    with pytest.raises(backup.BackupChecksumError) as exc:
        backup.backup_all(make_bridge(device), tmp_path / "backup")

    result = exc.value.backup
    assert len(result.checksum_failures) == 1
    entry = result.checksum_failures[0]
    assert entry.checksum_ok is False
    assert (result.directory / entry.file).exists()
    assert manifest_document(result.directory)["records"][0]["checksum_ok"] is False


# --- restore ----------------------------------------------------------------


def test_restore_round_trips_every_default_record(tmp_path: Path) -> None:
    original = all_records()
    source = backup.backup_all(make_bridge(MemoryDevice(original)), tmp_path / "backup")

    replay = MemoryDevice(original)
    changed_key = (dumps.FMT_VOICE, 0, 0)
    changed = bytearray(replay.records[changed_key])
    parsed = dumps.parse_dump(bytes(changed))
    data = bytearray(parsed.data)
    data[0] = (data[0] + 1) & 0x7F
    replay.records[changed_key] = messages.bulk_dump(
        0, parsed.fmt, parsed.mt, parsed.mn, bytes(data)
    )

    report = backup.restore_all(make_bridge(replay), source.directory)
    assert report.ok is True
    assert len(report.restored) == 213
    restored = dumps.parse_dump(replay.records[changed_key])
    expected = dumps.parse_dump(
        (source.directory / "int1-voices" / "000.syx").read_bytes()
    )
    assert restored.data == expected.data


def test_restore_reports_read_back_mismatches_by_name(tmp_path: Path) -> None:
    records = all_records()
    source = backup.backup_all(make_bridge(MemoryDevice(records)), tmp_path / "backup")
    replay = MemoryDevice(records)
    replay.corrupt_on_write.add((dumps.FMT_VOICE, 0, 0))

    with pytest.raises(backup.RestoreMismatchError) as exc:
        backup.restore_all(make_bridge(replay), source.directory)

    report = exc.value.report
    assert report.ok is False
    assert len(report.mismatches) == 1
    assert report.mismatches[0].name == records[0].name
    assert len(report.restored) == 212


def test_restore_refuses_without_a_gate_and_sends_nothing(tmp_path: Path) -> None:
    source = backup.backup_all(
        make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
    )
    replay = MemoryDevice(all_records())
    no_gate = Bridge(banks.TG500, replay, timeout=0.05, gate=None)
    with pytest.raises(WriteRefused):
        backup.restore_all(no_gate, source.directory)
    assert replay.sent == []


def test_restore_refuses_a_closed_gate_and_sends_nothing(tmp_path: Path) -> None:
    source = backup.backup_all(
        make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
    )
    replay = MemoryDevice(all_records())
    with pytest.raises(WriteRefused):
        backup.restore_all(make_bridge(replay, gate=ClosedGate()), source.directory)
    assert replay.sent == []


def test_restore_refuses_a_rom_bank_before_writing(tmp_path: Path) -> None:
    source = backup.backup_all(
        make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
    )
    document = manifest_document(source.directory)
    document["records"][0]["bank"] = "pre1-voices"
    write_manifest(source.directory, document)

    replay = MemoryDevice(all_records())
    with pytest.raises(backup.RestoreError, match="ROM"):
        backup.restore_all(make_bridge(replay), source.directory)
    assert replay.sent == []


def test_restore_refuses_an_absent_or_read_only_bank(tmp_path: Path) -> None:
    source = backup.backup_all(
        make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
    )
    document = manifest_document(source.directory)
    document["records"][0]["bank"] = "card1-voices"
    write_manifest(source.directory, document)

    replay = MemoryDevice(all_records())
    with pytest.raises(backup.RestoreError, match="not writable"):
        backup.restore_all(make_bridge(replay), source.directory)
    assert replay.sent == []


def test_restore_refuses_a_profile_that_does_not_match(tmp_path: Path) -> None:
    source = backup.backup_all(
        make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
    )
    document = manifest_document(source.directory)
    document["profile"] = "sy85"
    write_manifest(source.directory, document)

    replay = MemoryDevice(all_records())
    with pytest.raises(backup.RestoreError, match="backup was made for"):
        backup.restore_all(make_bridge(replay), source.directory)
    assert replay.sent == []


def test_restore_refuses_an_unverified_sy85_profile(tmp_path: Path) -> None:
    source = backup.backup_all(
        make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
    )
    replay = MemoryDevice(all_records())
    sy85 = Bridge(banks.SY85, replay, timeout=0.05, gate=OpenGate())
    with pytest.raises(backup.RestoreError, match="writes are disabled"):
        backup.restore_all(sy85, source.directory)
    assert replay.sent == []


def test_restore_verifies_every_file_before_writing_any(tmp_path: Path) -> None:
    source = backup.backup_all(
        make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
    )
    (source.directory / "int1-voices" / "000.syx").write_bytes(b"tampered")

    replay = MemoryDevice(all_records())
    with pytest.raises(backup.ManifestError, match="SHA-256"):
        backup.restore_all(make_bridge(replay), source.directory)
    assert replay.sent == []


def test_restore_rejects_a_tampered_address(tmp_path: Path) -> None:
    source = backup.backup_all(
        make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
    )
    document = manifest_document(source.directory)
    document["records"][0]["mn"] = 1
    write_manifest(source.directory, document)

    replay = MemoryDevice(all_records())
    with pytest.raises(backup.ManifestError, match="address"):
        backup.restore_all(make_bridge(replay), source.directory)
    assert replay.sent == []


def test_restore_rejects_a_traversing_file_path(tmp_path: Path) -> None:
    source = backup.backup_all(
        make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
    )
    document = manifest_document(source.directory)
    document["records"][0]["file"] = "../escape.syx"
    write_manifest(source.directory, document)

    replay = MemoryDevice(all_records())
    with pytest.raises(backup.ManifestError, match=r"relative|escapes"):
        backup.restore_all(make_bridge(replay), source.directory)
    assert replay.sent == []


def test_restore_rejects_a_manifest_that_admits_a_bad_checksum(
    tmp_path: Path,
) -> None:
    source = backup.backup_all(
        make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
    )
    document = manifest_document(source.directory)
    document["records"][0]["checksum_ok"] = False
    write_manifest(source.directory, document)

    replay = MemoryDevice(all_records())
    with pytest.raises(backup.ManifestError, match="bad checksum"):
        backup.restore_all(make_bridge(replay), source.directory)
    assert replay.sent == []


# --- manifest parsing -------------------------------------------------------


def test_manifest_must_exist(tmp_path: Path) -> None:
    with pytest.raises(backup.ManifestError, match="no backup manifest"):
        backup.read_manifest(tmp_path / "absent")


def test_manifest_must_be_json(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text("{oops", encoding="utf-8")
    with pytest.raises(backup.ManifestError, match="invalid JSON"):
        backup.read_manifest(tmp_path)


def test_manifest_must_have_the_expected_marker_and_version(tmp_path: Path) -> None:
    source = backup.backup_all(
        make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
    )
    document = manifest_document(source.directory)
    document["format"] = "something else"
    write_manifest(source.directory, document)
    with pytest.raises(backup.ManifestError, match="not a tg500ed"):
        backup.read_manifest(source.directory)

    document["format"] = backup.MANIFEST_FORMAT
    document["version"] = 99
    write_manifest(source.directory, document)
    with pytest.raises(backup.ManifestError, match="version"):
        backup.read_manifest(source.directory)


def test_manifest_record_count_must_agree(tmp_path: Path) -> None:
    source = backup.backup_all(
        make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
    )
    document = manifest_document(source.directory)
    document["record_count"] = 1
    write_manifest(source.directory, document)
    with pytest.raises(backup.ManifestError, match="record_count"):
        backup.read_manifest(source.directory)


def test_manifest_rejects_a_missing_required_field(tmp_path: Path) -> None:
    source = backup.backup_all(
        make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
    )
    document = manifest_document(source.directory)
    del document["records"][0]["sha256"]
    write_manifest(source.directory, document)
    with pytest.raises(backup.ManifestError, match="sha256"):
        backup.read_manifest(source.directory)


# --- skipped targets ----------------------------------------------------------


class TimeoutOnOneDevice(FakeTransport):
    """A device that times out on one specific target (edit buffer drum)."""

    def __init__(self, records: list[dumps.Record], timeout_key: tuple[str, int, int]):
        super().__init__([])
        self.records = {
            (record.fmt, record.mt, record.mn): record.raw for record in records
        }
        self.timeout_key = timeout_key

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))
        parsed = messages.parse(frame)
        if parsed.kind == messages.KIND_BULK_REQUEST:
            # Bulk request always has fmt, mt, mn populated.
            assert parsed.fmt is not None
            assert parsed.mt is not None
            assert parsed.mn is not None
            key = (parsed.fmt, parsed.mt, parsed.mn)
            if key == self.timeout_key:
                # Simulate timeout by not enqueueing a reply.
                return
            stored = self.records.get(key)
            if stored is not None:
                self.enqueue(stored)


def test_backup_skips_timed_out_target_and_writes_manifest(tmp_path: Path) -> None:
    """One target raises DeviceTimeout; backup writes the rest and records the skip."""
    records = all_records()
    # The drum edit buffer is the last edit buffer (index 3 in EDIT_BUFFER_FORMATS).
    timeout_key = (dumps.FMT_DRUM, backup.EDIT_BUFFER_MT, 0)
    device = TimeoutOnOneDevice(records, timeout_key)
    bridge = make_bridge(device)
    result = backup.backup_all(bridge, tmp_path / "backup")

    # 212 entries written, 1 skipped.
    assert len(result.entries) == 212
    assert len(result.skipped) == 1
    skipped_target = result.skipped[0]
    assert skipped_target.fmt == dumps.FMT_DRUM
    assert skipped_target.mt == backup.EDIT_BUFFER_MT
    assert skipped_target.bank == backup.EDIT_BUFFER_BANK

    # Manifest contains skipped_count and skipped list.
    document = manifest_document(result.directory)
    assert document["record_count"] == 212
    assert document["skipped_count"] == 1
    assert len(document["skipped"]) == 1
    skipped_entry = document["skipped"][0]
    assert skipped_entry["fmt"] == dumps.FMT_DRUM
    assert skipped_entry["mt"] == backup.EDIT_BUFFER_MT
    assert skipped_entry["bank"] == backup.EDIT_BUFFER_BANK


def test_read_manifest_round_trips_skipped(tmp_path: Path) -> None:
    """read_manifest reads back the skipped list correctly."""
    records = all_records()
    timeout_key = (dumps.FMT_DRUM, backup.EDIT_BUFFER_MT, 0)
    device = TimeoutOnOneDevice(records, timeout_key)
    bridge = make_bridge(device)
    result = backup.backup_all(bridge, tmp_path / "backup")

    manifest = backup.read_manifest(result.directory)
    assert len(manifest.records) == 212
    assert len(manifest.skipped) == 1
    assert manifest.skipped[0].fmt == dumps.FMT_DRUM
    assert manifest.skipped[0].mt == backup.EDIT_BUFFER_MT
    assert manifest.skipped[0].bank == backup.EDIT_BUFFER_BANK


def test_read_manifest_refuses_malformed_skipped_entry(tmp_path: Path) -> None:
    """A malformed skipped entry (missing required field) is rejected."""
    records = all_records()
    timeout_key = (dumps.FMT_DRUM, backup.EDIT_BUFFER_MT, 0)
    device = TimeoutOnOneDevice(records, timeout_key)
    bridge = make_bridge(device)
    result = backup.backup_all(bridge, tmp_path / "backup")

    document = manifest_document(result.directory)
    # Corrupt the skipped entry by removing a required field.
    document["skipped"][0].pop("fmt")
    write_manifest(result.directory, document)

    with pytest.raises(backup.ManifestError, match="fmt"):
        backup.read_manifest(result.directory)


class TestRestoreRefusals:
    """Restore-time validation: tampered files, manifest mismatches,
    path traversal, wrong profile, bad checksum gating."""

    def test_restore_refuses_tampered_file_sha256(self, tmp_path: Path) -> None:
        source = backup.backup_all(
            make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
        )
        # Tamper with a record file
        (source.directory / "int1-voices" / "000.syx").write_bytes(b"tampered")

        replay = MemoryDevice(all_records())
        with pytest.raises(ManifestError, match="SHA-256"):
            backup.restore_all(make_bridge(replay), source.directory)
        assert replay.sent == []

    def test_restore_refuses_manifest_record_count(self, tmp_path: Path) -> None:
        source = backup.backup_all(
            make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
        )
        document = manifest_document(source.directory)
        document["record_count"] = 999  # Wrong count
        write_manifest(source.directory, document)

        replay = MemoryDevice(all_records())
        with pytest.raises(ManifestError, match="record_count"):
            backup.restore_all(make_bridge(replay), source.directory)
        assert replay.sent == []

    def test_restore_refuses_traversing_file_path(self, tmp_path: Path) -> None:
        source = backup.backup_all(
            make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
        )
        document = manifest_document(source.directory)
        document["records"][0]["file"] = "../escape.syx"
        write_manifest(source.directory, document)

        replay = MemoryDevice(all_records())
        with pytest.raises(ManifestError, match=r"relative|escapes"):
            backup.restore_all(make_bridge(replay), source.directory)
        assert replay.sent == []

    def test_restore_refuses_wrong_profile(self, tmp_path: Path) -> None:
        source = backup.backup_all(
            make_bridge(MemoryDevice(all_records())), tmp_path / "backup"
        )
        document = manifest_document(source.directory)
        document["profile"] = "sy85"
        write_manifest(source.directory, document)

        replay = MemoryDevice(all_records())
        with pytest.raises(RestoreError, match="backup was made for"):
            backup.restore_all(make_bridge(replay), source.directory)
        assert replay.sent == []

    def test_restore_refuses_checksum_failed_backup(self, tmp_path: Path) -> None:
        # Create a backup with a checksum failure
        records = all_records()
        frame = bytearray(records[0].raw)
        frame[-2] ^= 0x01
        records[0] = dumps.parse_dump(bytes(frame))
        device = MemoryDevice(records)

        with pytest.raises(BackupChecksumError) as exc:
            backup.backup_all(make_bridge(device), tmp_path / "bad_backup")

        bad_backup = exc.value.backup
        assert bad_backup.checksum_failures

        # Try to restore it - the restore should fail at manifest validation
        # because the manifest records checksum_ok=False
        replay = MemoryDevice(all_records())
        with pytest.raises(ManifestError, match="record checksum is bad"):
            backup.restore_all(make_bridge(replay), bad_backup.directory)
        assert replay.sent == []


class TestSkippedRecordPaths:
    """Cover skipped-record and restore-mismatch paths not already covered."""

    def test_backup_skips_multiple_timeouts(self, tmp_path: Path) -> None:
        """Multiple targets time out; all are recorded in skipped."""
        records = all_records()
        # Time out on two edit buffers: drum and multi
        timeout_keys = [
            (dumps.FMT_DRUM, backup.EDIT_BUFFER_MT, 0),
            (dumps.FMT_MULTI, backup.EDIT_BUFFER_MT, 0),
        ]

        class MultiTimeoutDevice(FakeTransport):
            def __init__(
                self,
                records: list[dumps.Record],
                timeout_keys: list[tuple[str, int, int]],
            ):
                super().__init__([])
                self.records = {
                    (record.fmt, record.mt, record.mn): record.raw for record in records
                }
                self.timeout_keys = set(timeout_keys)

            def send(self, frame: bytes) -> None:
                self.sent.append(bytes(frame))
                parsed = messages.parse(frame)
                if parsed.kind == messages.KIND_BULK_REQUEST:
                    assert parsed.fmt is not None
                    assert parsed.mt is not None
                    assert parsed.mn is not None
                    key = (parsed.fmt, parsed.mt, parsed.mn)
                    if key in self.timeout_keys:
                        return  # Simulate timeout
                    stored = self.records.get(key)
                    if stored is not None:
                        self.enqueue(stored)

        device = MultiTimeoutDevice(records, timeout_keys)
        bridge = make_bridge(device)
        result = backup.backup_all(bridge, tmp_path / "backup")

        assert len(result.entries) == 211
        assert len(result.skipped) == 2
        skipped_fmts = {t.fmt for t in result.skipped}
        assert skipped_fmts == {dumps.FMT_DRUM, dumps.FMT_MULTI}

        document = manifest_document(result.directory)
        assert document["skipped_count"] == 2
        assert len(document["skipped"]) == 2

    def test_restore_mismatch_collects_all_before_raising(self, tmp_path: Path) -> None:
        """Multiple read-back mismatches are all reported, not just the first."""
        records = all_records()
        source = backup.backup_all(
            make_bridge(MemoryDevice(records)), tmp_path / "backup"
        )

        replay = MemoryDevice(records)
        # Corrupt three different records on write-back
        replay.corrupt_on_write.add((dumps.FMT_VOICE, 0, 0))
        replay.corrupt_on_write.add((dumps.FMT_PERF, 0, 0))
        replay.corrupt_on_write.add((dumps.FMT_MULTI, 0, 0))

        with pytest.raises(RestoreMismatchError) as exc:
            backup.restore_all(make_bridge(replay), source.directory)

        report = exc.value.report
        assert len(report.mismatches) == 3
        assert report.ok is False
        # All three should be in mismatches
        mismatch_labels = {m.label for m in report.mismatches}
        assert "Int1 voices 000" in mismatch_labels
        assert "Int1 performances 000" in mismatch_labels
        assert "Multi 000" in mismatch_labels

    def test_restore_partial_success_before_mismatch(self, tmp_path: Path) -> None:
        """Records before a mismatch are still written; only mismatches are reported."""
        records = all_records()
        source = backup.backup_all(
            make_bridge(MemoryDevice(records)), tmp_path / "backup"
        )

        replay = MemoryDevice(records)
        # Corrupt only the last record (multi 015)
        replay.corrupt_on_write.add((dumps.FMT_MULTI, 0, 15))

        with pytest.raises(RestoreMismatchError) as exc:
            backup.restore_all(make_bridge(replay), source.directory)

        report = exc.value.report
        # 212 restored, 1 mismatch
        assert len(report.restored) == 212
        assert len(report.mismatches) == 1
        assert report.mismatches[0].label == "Multi 015"


# --- complete targeted backup -------------------------------------------------


def plain_entry_file(target: backup.BackupTarget) -> str:
    """The on-disk ``.syx`` path a backup writes for ``target``."""
    return f"{target.bank}/{target.index:03d}.syx"


def test_backup_complete_targets_matches_backup_targets_on_success(
    tmp_path: Path,
) -> None:
    """On a clean read the strict variant is identical to ``backup_targets``."""
    assert "backup_complete_targets" in backup.__all__
    targets = backup.default_targets()[:3]
    records = [record_for(target) for target in targets]

    complete = backup.backup_complete_targets(
        make_bridge(MemoryDevice(records)), tmp_path / "complete", targets
    )
    plain = backup.backup_targets(
        make_bridge(MemoryDevice(records)), tmp_path / "plain", targets
    )

    assert complete.entries == plain.entries
    assert complete.skipped == plain.skipped == ()
    assert complete.profile == plain.profile
    assert len(complete.entries) == len(targets)

    complete_document = manifest_document(complete.directory)
    plain_document = manifest_document(plain.directory)
    # Timestamps are taken at write time and may straddle a second.
    complete_document.pop("created_utc")
    plain_document.pop("created_utc")
    assert complete_document == plain_document


def test_backup_complete_targets_refuses_a_timed_out_target(tmp_path: Path) -> None:
    """A timeout raises ``BackupError`` naming the target; the manifest stays."""
    targets = backup.default_targets()[:3]
    records = [record_for(target) for target in targets]
    timed_out = targets[1]
    device = TimeoutOnOneDevice(records, (timed_out.fmt, timed_out.mt, timed_out.mn))

    with pytest.raises(backup.BackupError) as exc:
        backup.backup_complete_targets(
            make_bridge(device), tmp_path / "backup", targets
        )

    assert type(exc.value) is backup.BackupError
    assert str(exc.value) == (
        f"backup incomplete: {timed_out.label} could not be read; "
        "nothing may be written"
    )

    destination = tmp_path / "backup"
    assert (destination / "manifest.json").exists()
    document = manifest_document(destination)
    assert document["record_count"] == 2
    assert document["skipped_count"] == 1
    assert document["skipped"][0]["label"] == timed_out.label
    read_back = backup.read_manifest(destination)
    assert read_back.skipped == (timed_out,)
    # The records that did read are still on disk in the partial backup.
    assert (destination / plain_entry_file(targets[0])).exists()
    assert (destination / plain_entry_file(targets[2])).exists()


def test_backup_complete_targets_names_every_skipped_target(tmp_path: Path) -> None:
    """Every timed-out target's label appears in the refusal message."""
    targets = backup.default_targets()[:2]
    device = MemoryDevice([])

    with pytest.raises(backup.BackupError) as exc:
        backup.backup_complete_targets(
            make_bridge(device), tmp_path / "backup", targets
        )

    assert type(exc.value) is backup.BackupError
    message = str(exc.value)
    for target in targets:
        assert target.label in message
    assert message.startswith("backup incomplete: ")
    assert message.endswith("; nothing may be written")

    document = manifest_document(tmp_path / "backup")
    assert document["record_count"] == 0
    assert document["skipped_count"] == 2
    assert [entry["label"] for entry in document["skipped"]] == [
        target.label for target in targets
    ]


def test_backup_complete_targets_refuses_a_non_empty_destination(
    tmp_path: Path,
) -> None:
    """A non-empty destination still raises ``BackupExists`` and writes nothing."""
    destination = tmp_path / "backup"
    destination.mkdir()
    (destination / "already-here").write_text("x", encoding="utf-8")
    targets = backup.default_targets()[:1]
    device = MemoryDevice([record_for(targets[0])])

    with pytest.raises(backup.BackupExists):
        backup.backup_complete_targets(make_bridge(device), destination, targets)

    assert device.sent == []
    assert (destination / "already-here").read_text(encoding="utf-8") == "x"
    assert not (destination / "manifest.json").exists()
    assert [path.name for path in destination.iterdir()] == ["already-here"]


def test_backup_complete_targets_checksum_failure_takes_precedence(
    tmp_path: Path,
) -> None:
    """``BackupChecksumError`` wins over the incomplete (skipped) check.

    This is the documented precedence: a bad-checksum frame and a timed-out
    target in the same targeted set raise ``BackupChecksumError`` with the
    backup attached, and the manifest records both problems.
    """
    targets = backup.default_targets()[:3]
    records = [record_for(target) for target in targets]
    frame = bytearray(records[0].raw)
    frame[-2] ^= 0x01
    records[0] = dumps.parse_dump(bytes(frame))
    timed_out = targets[1]
    device = TimeoutOnOneDevice(records, (timed_out.fmt, timed_out.mt, timed_out.mn))

    with pytest.raises(backup.BackupChecksumError) as exc:
        backup.backup_complete_targets(
            make_bridge(device), tmp_path / "backup", targets
        )

    assert type(exc.value) is backup.BackupChecksumError
    result = exc.value.backup
    assert len(result.checksum_failures) == 1
    assert result.checksum_failures[0].checksum_ok is False
    assert result.skipped == (timed_out,)
    assert len(result.entries) == 2

    document = manifest_document(result.directory)
    assert document["records"][0]["checksum_ok"] is False
    assert document["skipped_count"] == 1
    assert document["skipped"][0]["label"] == timed_out.label
