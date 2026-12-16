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

"""Full backup and restore for the TG500's internal memory.

A backup is a directory with one ``.syx`` file per record and a
``manifest.json``.  The manifest names the bank, slot, bulk kind, format,
memory type and memory number, plus the payload length, the SHA-256 of the
stored frame and the frame's checksum verdict.  Every checksum is checked
while reading; a bad frame is still written and listed, but the backup then
raises :class:`BackupChecksumError` so it cannot be mistaken for a good one.

The default set is the one W1 accepts: setup, Int1/Int2 voices, Int1
performances, the multi bank, both drums and the four edit buffers.  Preset
and card banks are not read or written.

Restore validates the whole manifest and every file before it writes
anything.  It refuses ROM, absent, read-only and unknown banks, refuses when
the profile or manifest disagrees, checks the write gate once up front and
again on every write, and reads each record back.  A read-back mismatch is
collected for every record, then reported by name; it never turns into a
silent success.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from tg500 import banks, dumps
from tg500.bridge import (
    Bridge,
    DeviceTimeout,
    DumpChecksumError,
    ReadBackMismatch,
    WriteRefused,
)

__all__ = [
    "BACKUP_BANKS",
    "CHANGED_FILE",
    "EDIT_BUFFER_BANK",
    "EDIT_BUFFER_FORMATS",
    "MANIFEST_FORMAT",
    "MANIFEST_VERSION",
    "Backup",
    "BackupChecksumError",
    "BackupEntry",
    "BackupError",
    "BackupExists",
    "BackupTarget",
    "Manifest",
    "ManifestEntry",
    "ManifestError",
    "Mismatch",
    "RestoreError",
    "RestoreMismatchError",
    "RestoreReport",
    "backup_all",
    "backup_complete_targets",
    "backup_target",
    "backup_targets",
    "default_targets",
    "read_changed",
    "read_manifest",
    "record_changed",
    "restore_all",
]

#: The banks W1 backs up, in manifest order.
BACKUP_BANKS = (
    "int1-voices",
    "int2-voices",
    "int1-performances",
    "multi",
    "int1-drum",
    "int2-drum",
    "setup",
)

#: Manifest marker, distinct from the record formats it describes.
MANIFEST_FORMAT = "tg500ed-backup"
#: Manifest schema version.
MANIFEST_VERSION = 1

#: The changed-slot record written inside a backup directory.
CHANGED_FILE = "changed.json"
#: Changed-slot record schema version.
_CHANGED_VERSION = 1

#: Pseudo-bank for the four edit buffers.
EDIT_BUFFER_BANK = "edit-buffers"
#: Edit buffers are memory type 127.
EDIT_BUFFER_MT = banks.EDIT_BUFFER_MT
#: The record formats that have an edit buffer.
EDIT_BUFFER_FORMATS = (
    dumps.FMT_VOICE,
    dumps.FMT_DRUM,
    dumps.FMT_PERF,
    dumps.FMT_MULTI,
)


# --- errors -----------------------------------------------------------------


class BackupError(Exception):
    """A backup or restore cannot proceed as asked."""


class BackupExists(BackupError):
    """The destination already contains something."""


class BackupChecksumError(BackupError):
    """A backup was written, but at least one frame failed its checksum."""

    def __init__(self, message: str, backup: Backup) -> None:
        super().__init__(message)
        self.backup = backup


class ManifestError(BackupError):
    """The manifest is missing, malformed, or disagrees with its files."""


class RestoreError(BackupError):
    """A restore would write an unsafe or inconsistent target."""


class RestoreMismatchError(RestoreError):
    """At least one record did not read back as written."""

    def __init__(self, report: RestoreReport) -> None:
        names = ", ".join(mismatch.name for mismatch in report.mismatches)
        super().__init__(f"read-back mismatch: {names}")
        self.report = report


# --- what a backup contains -------------------------------------------------


@dataclass(frozen=True)
class BackupTarget:
    """One record to read, and where it belongs."""

    bank: str
    index: int
    fmt: str
    mt: int
    mn: int
    label: str


@dataclass(frozen=True)
class BackupEntry:
    """One record as written to the backup and listed in the manifest."""

    bank: str
    index: int
    label: str
    kind: str
    fmt: str
    mt: int
    mn: int
    name: str
    length: int
    sha256: str
    checksum_ok: bool
    file: str


@dataclass(frozen=True)
class Backup:
    """A completed (or checksum-failed) backup on disk."""

    directory: Path
    profile: str
    created_utc: str
    entries: tuple[BackupEntry, ...]
    skipped: tuple[BackupTarget, ...] = ()

    @property
    def manifest_path(self) -> Path:
        return self.directory / "manifest.json"

    @property
    def checksum_failures(self) -> tuple[BackupEntry, ...]:
        return tuple(entry for entry in self.entries if not entry.checksum_ok)


@dataclass(frozen=True)
class ManifestEntry:
    """One record read back from a manifest, before its file is loaded."""

    bank: str
    index: int
    label: str
    kind: str
    fmt: str
    mt: int
    mn: int
    name: str
    length: int
    sha256: str
    checksum_ok: bool
    file: str


@dataclass(frozen=True)
class Manifest:
    """A validated ``manifest.json``."""

    profile: str
    created_utc: str
    records: tuple[ManifestEntry, ...]
    skipped: tuple[BackupTarget, ...] = ()


@dataclass(frozen=True)
class Mismatch:
    """One record whose read-back did not match what restore sent."""

    name: str
    label: str
    detail: str


@dataclass(frozen=True)
class RestoreReport:
    """What a restore did, including every mismatch."""

    restored: tuple[str, ...]
    mismatches: tuple[Mismatch, ...]

    @property
    def ok(self) -> bool:
        return not self.mismatches


# --- targets and paths ------------------------------------------------------


def default_targets(profile: banks.Profile = banks.TG500) -> tuple[BackupTarget, ...]:
    """The W1 backup set for the TG500 profile."""
    if profile.name != banks.TG500.name:
        raise BackupError("the v1 backup set is defined for the TG500 profile only")
    targets: list[BackupTarget] = []
    for key in BACKUP_BANKS:
        candidate = banks.bank(profile, key)
        if candidate.rom or not candidate.present:
            raise BackupError(f"backup bank {key!r} is not an internal bank")
        if candidate.memory_type is None:
            raise BackupError(f"backup bank {key!r} has no memory type")
        for index in range(candidate.count):
            targets.append(
                BackupTarget(
                    bank=key,
                    index=index,
                    fmt=candidate.format,
                    mt=candidate.memory_type,
                    mn=candidate.first + index,
                    label=f"{candidate.label} {index:03d}",
                )
            )
    for fmt in EDIT_BUFFER_FORMATS:
        kind = dumps.format_spec(fmt)[0]
        targets.append(
            BackupTarget(
                bank=EDIT_BUFFER_BANK,
                index=EDIT_BUFFER_FORMATS.index(fmt),
                fmt=fmt,
                mt=EDIT_BUFFER_MT,
                mn=0,
                label=f"edit buffer {kind}",
            )
        )
    return tuple(targets)


def _relative_path(target: BackupTarget) -> Path:
    if target.bank == EDIT_BUFFER_BANK:
        return Path(target.bank) / f"{target.fmt}.syx"
    return Path(target.bank) / f"{target.index:03d}.syx"


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(path)


def _document(backup: Backup) -> dict[str, object]:
    return {
        "format": MANIFEST_FORMAT,
        "version": MANIFEST_VERSION,
        "created_utc": backup.created_utc,
        "profile": backup.profile,
        "record_count": len(backup.entries),
        "skipped_count": len(backup.skipped),
        "skipped": [asdict(target) for target in backup.skipped],
        "records": [asdict(entry) for entry in backup.entries],
    }


# --- backup -----------------------------------------------------------------


def _backup_targets(
    bridge: Bridge,
    directory: Path | str,
    targets: Iterable[BackupTarget],
    *,
    require_complete: bool,
) -> Backup:
    destination = Path(directory)
    if destination.exists():
        if not destination.is_dir():
            raise BackupExists(f"backup destination is not a directory: {destination}")
        if any(destination.iterdir()):
            raise BackupExists(f"backup destination is not empty: {destination}")
    destination.mkdir(parents=True, exist_ok=True)

    created = datetime.now(UTC).isoformat(timespec="seconds")
    entries: list[BackupEntry] = []
    skipped: list[BackupTarget] = []
    for target in targets:
        try:
            record = bridge.read_record(target.fmt, target.mt, target.mn)
        except DumpChecksumError as exc:
            record = exc.record
        except DeviceTimeout:
            # Some edit buffers (notably the drum edit buffer) do not
            # answer a bulk request on real hardware.  Record the omission
            # in the backup manifest instead of aborting the whole backup;
            # the remaining records are still verified checksums.
            skipped.append(target)
            continue
        relative = _relative_path(target)
        _write_atomic(destination / relative, record.raw)
        entries.append(
            BackupEntry(
                bank=target.bank,
                index=target.index,
                label=target.label,
                kind=record.kind,
                fmt=record.fmt,
                mt=record.mt,
                mn=record.mn,
                name=record.name,
                length=len(record.data),
                sha256=hashlib.sha256(record.raw).hexdigest(),
                checksum_ok=record.checksum_ok,
                file=relative.as_posix(),
            )
        )

    backup = Backup(
        directory=destination,
        profile=bridge.profile.name,
        created_utc=created,
        entries=tuple(entries),
        skipped=tuple(skipped),
    )
    _write_atomic(
        backup.manifest_path,
        (json.dumps(_document(backup), indent=2, ensure_ascii=False) + "\n").encode(),
    )
    failures = backup.checksum_failures
    if failures:
        raise BackupChecksumError(
            f"{len(failures)} record(s) failed their checksum in {destination}",
            backup,
        )
    if require_complete and backup.skipped:
        names = "; ".join(
            f"{target.label} could not be read" for target in backup.skipped
        )
        raise BackupError(f"backup incomplete: {names}; nothing may be written")
    return backup


def backup_targets(
    bridge: Bridge,
    directory: Path | str,
    targets: Iterable[BackupTarget],
) -> Backup:
    """Read exactly ``targets`` and write ``.syx`` files plus a manifest.

    A single-record write (init, store) needs the record it is about to
    overwrite, not a dump of every bank.  The manifest has the same shape as
    a full backup, so the result restores and verifies like any other.
    """
    return _backup_targets(bridge, directory, targets, require_complete=False)


def backup_complete_targets(
    bridge: Bridge,
    directory: Path | str,
    targets: Iterable[BackupTarget],
) -> Backup:
    """Read exactly ``targets``, refusing if any target could not be read.

    A destination that cannot be read back is a destination an import must
    not overwrite; this is the fence's "back up first, unconditionally"
    rule applied to a targeted set.  Unlike :func:`backup_targets`, a
    timed-out target is not a tolerated skip here: after the manifest is
    written, a non-empty ``skipped`` raises :class:`BackupError` naming
    every skipped target.  The partial backup stays on disk so the
    omission is visible, never vanished.

    A checksum failure still raises :class:`BackupChecksumError` (with
    the backup attached) and takes precedence over the incomplete check,
    exactly as in :func:`backup_targets`.
    """
    return _backup_targets(bridge, directory, targets, require_complete=True)


def backup_target(
    bridge: Bridge, directory: Path | str, target: BackupTarget
) -> Backup:
    """A one-record safety backup of the record about to be overwritten."""
    return backup_targets(bridge, directory, (target,))


def backup_all(bridge: Bridge, directory: Path | str) -> Backup:
    """Read the default internal set and write ``.syx`` files plus a manifest."""
    return backup_targets(bridge, directory, default_targets(bridge.profile))


# --- manifest parsing -------------------------------------------------------


def _manifest_string(raw: dict[str, object], key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str):
        raise ManifestError(f"manifest field {key!r} must be a string")
    return value


def _manifest_int(
    raw: dict[str, object],
    key: str,
    low: int,
    high: int,
) -> int:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ManifestError(f"manifest field {key!r} must be an integer")
    if not low <= value <= high:
        raise ManifestError(f"manifest field {key!r} must be {low}..{high}")
    return value


def _manifest_bool(raw: dict[str, object], key: str) -> bool:
    value = raw.get(key)
    if not isinstance(value, bool):
        raise ManifestError(f"manifest field {key!r} must be a boolean")
    return value


def _backup_target(raw: object) -> BackupTarget:
    if not isinstance(raw, dict):
        raise ManifestError("manifest skipped entry must be an object")
    return BackupTarget(
        bank=_manifest_string(raw, "bank"),
        index=_manifest_int(raw, "index", 0, 0xFFFF),
        fmt=_manifest_string(raw, "fmt"),
        mt=_manifest_int(raw, "mt", 0, 127),
        mn=_manifest_int(raw, "mn", 0, 127),
        label=_manifest_string(raw, "label"),
    )


def _manifest_entry(raw: object) -> ManifestEntry:
    if not isinstance(raw, dict):
        raise ManifestError("manifest record must be an object")
    return ManifestEntry(
        bank=_manifest_string(raw, "bank"),
        index=_manifest_int(raw, "index", 0, 0xFFFF),
        label=_manifest_string(raw, "label"),
        kind=_manifest_string(raw, "kind"),
        fmt=_manifest_string(raw, "fmt"),
        mt=_manifest_int(raw, "mt", 0, 127),
        mn=_manifest_int(raw, "mn", 0, 127),
        name=_manifest_string(raw, "name"),
        length=_manifest_int(raw, "length", 0, 0xFFFF),
        sha256=_manifest_string(raw, "sha256"),
        checksum_ok=_manifest_bool(raw, "checksum_ok"),
        file=_manifest_string(raw, "file"),
    )


def read_manifest(directory: Path | str) -> Manifest:  # noqa: C901 - one schema pass
    """Read and validate ``manifest.json`` without opening any record file."""
    path = Path(directory) / "manifest.json"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ManifestError(f"no backup manifest at {path}") from exc
    except OSError as exc:
        raise ManifestError(f"cannot read manifest {path}: {exc}") from exc
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ManifestError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise ManifestError("manifest must be a JSON object")
    if document.get("format") != MANIFEST_FORMAT:
        raise ManifestError("not a tg500ed backup manifest")
    if document.get("version") != MANIFEST_VERSION:
        raise ManifestError("unsupported backup manifest version")
    raw_records = document.get("records")
    if not isinstance(raw_records, list):
        raise ManifestError("manifest has no 'records' list")
    records = tuple(_manifest_entry(raw) for raw in raw_records)
    if "record_count" in document and document["record_count"] != len(records):
        raise ManifestError("manifest record_count does not match its records")
    raw_skipped = document.get("skipped", [])
    if not isinstance(raw_skipped, list):
        raise ManifestError("manifest 'skipped' must be a list")
    skipped = tuple(_backup_target(raw) for raw in raw_skipped)
    if "skipped_count" in document and document["skipped_count"] != len(skipped):
        raise ManifestError("manifest skipped_count does not match its skipped list")
    return Manifest(
        profile=_manifest_string(document, "profile"),
        created_utc=_manifest_string(document, "created_utc"),
        records=records,
        skipped=skipped,
    )


# --- changed-slot record ------------------------------------------------------


def record_changed(
    directory: Path | str, slots: Sequence[tuple[str, int]]
) -> str:
    """Record the slots an import started writing, beside its backup.

    Writes ``changed.json`` inside ``directory`` (which must already
    exist): ``{"version": 1, "slots": [{"bank": .., "slot": ..}]}``,
    in the order given with duplicates removed.  A slot is the
    record's absolute memory number, as the planner stores it.

    Returns ``""`` on success.  On an ``OSError`` it returns a human
    message and never raises: a failed record must not undo work that
    landed, it only means a targeted restore of this backup is
    unavailable.
    """
    seen: dict[tuple[str, int], None] = {}
    for bank, slot in slots:
        seen.setdefault((bank, slot), None)
    document: dict[str, object] = {
        "version": _CHANGED_VERSION,
        "slots": [{"bank": bank, "slot": slot} for bank, slot in seen],
    }
    path = Path(directory) / CHANGED_FILE
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(
            json.dumps(document, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)
    except OSError as exc:
        return (
            f"could not write changed-slot record {path}: {exc}; "
            "a targeted restore of this backup is unavailable"
        )
    return ""


def _changed_slot(raw: object) -> tuple[str, int]:
    if not isinstance(raw, dict):
        raise ManifestError("changed-slot entry must be an object")
    bank = raw.get("bank")
    if not isinstance(bank, str):
        raise ManifestError("changed-slot field 'bank' must be a string")
    slot = raw.get("slot")
    if isinstance(slot, bool) or not isinstance(slot, int):
        raise ManifestError("changed-slot field 'slot' must be an integer")
    if not 0 <= slot <= 127:
        raise ManifestError("changed-slot field 'slot' must be 0..127")
    return bank, slot


def read_changed(directory: Path | str) -> tuple[tuple[str, int], ...] | None:
    """Read ``changed.json`` from a backup directory.

    Returns ``None`` when the record is absent and the
    ``(bank, slot)`` pairs, in file order, when it is present.  A
    present but malformed record raises :class:`ManifestError`, like
    a malformed manifest.
    """
    path = Path(directory) / CHANGED_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ManifestError(f"cannot read changed-slot record {path}: {exc}") from exc
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ManifestError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise ManifestError("changed-slot record must be a JSON object")
    version = document.get("version")
    if isinstance(version, bool) or version != _CHANGED_VERSION:
        raise ManifestError("unsupported changed-slot record version")
    raw_slots = document.get("slots")
    if not isinstance(raw_slots, list):
        raise ManifestError("changed-slot record has no 'slots' list")
    return tuple(_changed_slot(raw) for raw in raw_slots)


# --- restore ----------------------------------------------------------------


def _safe_path(directory: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute():
        raise ManifestError(f"manifest file path must be relative: {relative!r}")
    full = (directory / path).resolve()
    try:
        full.relative_to(directory.resolve())
    except ValueError as exc:
        raise ManifestError(f"manifest file escapes the backup: {relative!r}") from exc
    return full


def _load_record(directory: Path, entry: ManifestEntry) -> dumps.Record:
    path = _safe_path(directory, entry.file)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ManifestError(f"{entry.label}: cannot read {path}: {exc}") from exc
    digest = hashlib.sha256(raw).hexdigest()
    if digest != entry.sha256:
        raise ManifestError(f"{entry.label}: SHA-256 does not match the manifest")
    try:
        record = dumps.parse_dump(raw)
    except ValueError as exc:
        raise ManifestError(f"{entry.label}: not a valid dump: {exc}") from exc
    if (record.kind, record.fmt, record.mt, record.mn) != (
        entry.kind,
        entry.fmt,
        entry.mt,
        entry.mn,
    ):
        raise ManifestError(f"{entry.label}: manifest address does not match the file")
    if len(record.data) != entry.length:
        raise ManifestError(f"{entry.label}: manifest length does not match the file")
    if not record.checksum_ok:
        raise ManifestError(f"{entry.label}: record checksum is bad")
    if not entry.checksum_ok:
        raise ManifestError(f"{entry.label}: manifest records a bad checksum")
    return record


def _check_target(profile: banks.Profile, entry: ManifestEntry) -> None:
    if entry.bank == EDIT_BUFFER_BANK:
        if entry.mt != EDIT_BUFFER_MT or entry.fmt not in EDIT_BUFFER_FORMATS:
            raise RestoreError(f"{entry.label}: not a documented edit buffer")
        return
    try:
        candidate = banks.bank(profile, entry.bank)
    except KeyError as exc:
        raise RestoreError(f"{entry.label}: unknown bank {entry.bank!r}") from exc
    if candidate.rom:
        raise RestoreError(f"{entry.label}: refusing to write a ROM bank")
    if not candidate.present or not candidate.writable:
        raise RestoreError(f"{entry.label}: bank is not writable")
    if entry.fmt != candidate.format:
        raise RestoreError(f"{entry.label}: format does not match the bank")
    if entry.mt != candidate.memory_type:
        raise RestoreError(f"{entry.label}: memory type does not match the bank")
    if not candidate.first <= entry.mn < candidate.first + candidate.count:
        raise RestoreError(f"{entry.label}: memory number is outside the bank")
    if entry.index != entry.mn - candidate.first:
        raise RestoreError(f"{entry.label}: index and memory number disagree")


def _selected_entries(
    manifest: Manifest, only: Iterable[tuple[str, int]] | None
) -> tuple[ManifestEntry, ...]:
    """The records to restore: all of them, or only the named slots."""
    if only is None:
        return manifest.records
    wanted: set[tuple[str, int]] = set()
    missing: list[tuple[str, int]] = []
    held = {(entry.bank, entry.mn) for entry in manifest.records}
    for name in only:
        if name in wanted:
            continue
        wanted.add(name)
        if name not in held:
            missing.append(name)
    if missing:
        names = ", ".join(f"{bank} {slot}" for bank, slot in missing)
        raise RestoreError(
            f"changed slot {names} is not in the backup manifest; "
            "nothing was written"
        )
    return tuple(
        entry for entry in manifest.records if (entry.bank, entry.mn) in wanted
    )


def restore_all(
    bridge: Bridge,
    directory: Path | str,
    *,
    only: Iterable[tuple[str, int]] | None = None,
) -> RestoreReport:
    """Restore a manifest after checking every file, target and the gate.

    With ``only`` given, restore only the manifest records whose
    ``(bank, mn)`` is in it -- a slot is the record's absolute memory
    number, as the planner stores it.  A name in ``only`` that the
    manifest does not hold raises :class:`RestoreError` naming it,
    before anything is written.
    """
    if not bridge.profile.writes_allowed:
        raise RestoreError(f"writes are disabled for profile {bridge.profile.name!r}")
    manifest = read_manifest(directory)
    if manifest.profile != bridge.profile.name:
        raise RestoreError(
            f"backup was made for {manifest.profile!r}, not {bridge.profile.name!r}"
        )

    selected = _selected_entries(manifest, only)

    gate = bridge.gate
    if gate is None:
        raise WriteRefused("write gate is absent; cannot restore")
    gate.check("restore backup")
    if not gate.armed:
        raise WriteRefused("write gate is not armed; cannot restore")

    source = Path(directory)
    prepared: list[tuple[ManifestEntry, dumps.Record]] = []
    for entry in selected:
        record = _load_record(source, entry)
        _check_target(bridge.profile, entry)
        prepared.append((entry, record))

    restored: list[str] = []
    mismatches: list[Mismatch] = []
    for entry, record in prepared:
        bridge.write_record(record)
        try:
            bridge.read_back(record)
        except ReadBackMismatch as exc:
            mismatches.append(
                Mismatch(
                    name=record.name or "?",
                    label=entry.label,
                    detail=str(exc),
                )
            )
            continue
        restored.append(entry.label)

    report = RestoreReport(restored=tuple(restored), mismatches=tuple(mismatches))
    if mismatches:
        raise RestoreMismatchError(report)
    return report
