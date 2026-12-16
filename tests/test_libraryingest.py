# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under
# the terms of the GNU General Public License as published by the Free
# Software Foundation, either version 2 of the License, or (at your
# option) any later version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT
# ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or
# FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License
# for more details.

"""Tests for the shared recursive/archive library ingest service."""

from __future__ import annotations

import gzip
import lzma
import zipfile
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

import pytest

from tg500 import archiveimport, dumps, importer, messages, syxdb
from tg500ed import libraryassets, libraryingest
from tg500ed.libraryingest import IngestIssue, IngestSummary, import_path
from vinsynlib.syxdb import DuplicatePolicy


def _syx_bytes(name: str, fill: int = 0x11, mn: int = 0) -> bytes:
    """One voice bulk dump; ``fill`` makes each sound's fingerprint."""
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return messages.bulk_dump(0, dumps.FMT_VOICE, 0, mn, bytes(data))


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _write_voice(path: Path, name: str, fill: int = 0x11, mn: int = 0) -> Path:
    return _write(path, _syx_bytes(name, fill, mn))


def _library(path: Path) -> syxdb.SyxLibrary:
    return syxdb.SyxLibrary(str(path))


# --- summary shapes ----------------------------------------------------------


def test_issue_and_summary_are_frozen_with_defaults() -> None:
    issue = IngestIssue(path="a.syx", reason="bad")
    assert issue.unsupported_archive is False
    with pytest.raises(FrozenInstanceError):
        issue.path = "b.syx"  # type: ignore[misc]
    summary = IngestSummary()
    assert summary.scanned == 0
    assert summary.imported == 0
    assert summary.issues == ()
    assert summary.cancelled is False
    assert summary.linked == 0
    with pytest.raises(FrozenInstanceError):
        summary.imported = 1  # type: ignore[misc]


# --- plain files and directories --------------------------------------------


def test_single_file_import(tmp_path: Path) -> None:
    source = _write_voice(tmp_path / "voice.syx", "Alpha", mn=3)
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(source, library)
        rows = library.list_records()
    assert summary.scanned == 1
    assert summary.imported == 1
    assert summary.skipped == 0
    assert summary.files_failed == 0
    assert summary.issues == ()
    assert summary.cancelled is False
    assert summary.linked == 0
    assert len(rows) == 1
    assert rows[0].name == "Alpha"
    assert rows[0].kind == dumps.VOICE
    assert rows[0].source_kind == importer.CONTAINER_SYX
    assert rows[0].source_path == str(source)
    assert rows[0].source_slot == 3


def test_recursive_directory_tree(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write_voice(src / "a.syx", "Alpha", 0x11)
    _write_voice(src / "sub" / "b.syx", "Beta", 0x22)
    _write_voice(src / "sub" / "deep" / "c.syx", "Gamma", 0x33)
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(src, library)
        rows = library.list_records()
    assert summary.scanned == 3
    assert summary.imported == 3
    assert summary.skipped == 0
    assert summary.files_failed == 0
    assert summary.issues == ()
    assert {row.name for row in rows} == {"Alpha", "Beta", "Gamma"}
    assert {row.source_path for row in rows} == {
        str(src / "a.syx"),
        str(src / "sub" / "b.syx"),
        str(src / "sub" / "deep" / "c.syx"),
    }


def test_non_recursive_directory_skips_subdirs(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write_voice(src / "top.syx", "Top", 0x11)
    _write_voice(src / "sub" / "deep.syx", "Deep", 0x22)
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(src, library, recursive=False)
        rows = library.list_records()
    assert summary.scanned == 1
    assert summary.imported == 1
    assert [row.name for row in rows] == ["Top"]


def test_duplicate_reimport_skips_with_count(tmp_path: Path) -> None:
    source = _write_voice(tmp_path / "voice.syx", "Alpha", 0x11)
    with _library(tmp_path / "lib.db") as library:
        first = import_path(source, library)
        second = import_path(source, library)
        bypassed = import_path(source, library, policy=DuplicatePolicy.BYPASS)
        rows = library.list_records()
    assert first.imported == 1
    assert second.imported == 0
    assert second.skipped == 1
    assert second.issues == ()
    assert bypassed.imported == 1
    assert len(rows) == 2


# --- archives -----------------------------------------------------------------


def test_zip_member_imported_with_archive_provenance(tmp_path: Path) -> None:
    member_data = _syx_bytes("Zipvoice", 0x44, mn=7)
    archive = tmp_path / "pack.zip"
    with zipfile.ZipFile(archive, "w") as pack:
        pack.writestr("Disk1/voice.syx", member_data)
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(archive, library)
        rows = library.list_records()
    assert summary.imported == 1
    assert summary.issues == ()
    assert len(rows) == 1
    row = rows[0]
    assert row.name == "Zipvoice"
    assert row.source_kind == importer.CONTAINER_SYX
    assert row.source_slot == 7
    assert row.source_path.startswith("archive-v1:")
    assert "tg500-import-" not in row.source_path
    decoded = archiveimport.decode_archive_provenance(row.source_path)
    assert decoded == (archive, ("Disk1/voice.syx",))
    with archiveimport.materialize_source(row.source_path) as staged:
        assert staged.read_bytes() == member_data
        source = importer.read_import(str(staged))
    assert [record.name for record in source.records] == ["Zipvoice"]


@pytest.mark.parametrize(
    ("filename", "opener"),
    [("voice.syx.gz", gzip.open), ("voice.syx.xz", lzma.open)],
)
def test_single_file_compression_imported_with_provenance(
    tmp_path: Path, filename: str, opener: Any
) -> None:
    member_data = _syx_bytes("Packed", 0x55, mn=2)
    archive = tmp_path / filename
    with opener(archive, "wb") as handle:
        handle.write(member_data)
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(archive, library)
        rows = library.list_records()
    assert summary.imported == 1
    assert summary.issues == ()
    assert len(rows) == 1
    decoded = archiveimport.decode_archive_provenance(rows[0].source_path)
    assert decoded == (archive, ("voice.syx",))
    with archiveimport.materialize_source(rows[0].source_path) as staged:
        assert staged.read_bytes() == member_data


# --- corrupt and unsupported files --------------------------------------------


def test_corrupt_and_rar_files_continue_and_are_reported(
    tmp_path: Path,
) -> None:
    src = tmp_path / "src"
    _write(src / "archive.rar", b"Rar!\x1a\x07\x00 payload")
    _write(src / "bad.zip", b"garbage")
    _write(src / "corrupt.syx", b"not a dump at all")
    _write_voice(src / "good.syx", "Good", 0x11)
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(src, library)
        rows = library.list_records()
    assert summary.imported == 1
    assert summary.scanned == 4
    assert summary.files_failed == 3
    assert [row.name for row in rows] == ["Good"]
    rar_issues = [issue for issue in summary.issues if issue.unsupported_archive]
    assert len(rar_issues) == 1
    assert "archive.rar" in rar_issues[0].path
    assert "RAR" in rar_issues[0].reason
    assert any("bad.zip" in issue.path for issue in summary.issues)
    assert any("corrupt.syx" in issue.path for issue in summary.issues)
    assert all(
        not issue.unsupported_archive
        for issue in summary.issues
        if "archive.rar" not in issue.path
    )


# --- progress and cancellation -------------------------------------------------


def test_progress_callbacks_called_per_file(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write_voice(src / "a.syx", "Alpha", 0x11)
    _write_voice(src / "b.syx", "Beta", 0x22)
    calls: list[tuple[int, int, str]] = []

    def progress(done: int, total: int, display: str) -> None:
        calls.append((done, total, display))

    with _library(tmp_path / "lib.db") as library:
        summary = import_path(src, library, progress=progress)
    assert summary.imported == 2
    assert calls == [(1, 2, "a.syx"), (2, 2, "b.syx")]


def test_cancel_stops_further_files(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write_voice(src / "a.syx", "Alpha", 0x11)
    _write_voice(src / "b.syx", "Beta", 0x22)
    _write_voice(src / "c.syx", "Gamma", 0x33)
    calls: list[tuple[int, int, str]] = []
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(
            src,
            library,
            progress=lambda done, total, display: calls.append((done, total, display)),
            cancel=lambda: bool(calls),
        )
        rows = library.list_records()
    assert summary.cancelled is True
    assert summary.imported == 1
    assert summary.scanned == 1
    assert calls == [(1, 3, "a.syx")]
    assert [row.name for row in rows] == ["Alpha"]


def test_cancel_before_first_file(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write_voice(src / "a.syx", "Alpha", 0x11)
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(src, library, cancel=lambda: True)
        rows = library.list_records()
    assert summary.cancelled is True
    assert summary.imported == 0
    assert summary.scanned == 0
    assert rows == []


# --- sample capture ------------------------------------------------------------


def test_capture_success_counts_linked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _write_voice(tmp_path / "voice.syx", "Alpha", 0x11)
    calls: list[dict[str, Any]] = []

    def fake_capture(  # noqa: PLR0913 -- mirrors capture_and_link
        store: Any,
        library: Any,
        source_path: str,
        *,
        period_ns: int | None = None,
        sds_dir: Any = None,
        failures: list[str] | None = None,
    ) -> int:
        calls.append(
            {
                "store": store,
                "library": library,
                "source_path": source_path,
                "period_ns": period_ns,
                "sds_dir": sds_dir,
                "failures": failures,
            }
        )
        return 2

    monkeypatch.setattr(libraryassets, "capture_and_link", fake_capture)
    store = object()
    sds_dir = tmp_path / "Samples"
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(
            source,
            library,
            store=store,
            period_ns=123,
            sds_dir=sds_dir,
        )
        rows = library.list_records()
    assert summary.imported == 1
    assert summary.linked == 2
    assert summary.issues == ()
    assert len(calls) == 1
    assert calls[0]["store"] is store
    assert calls[0]["source_path"] == rows[0].source_path
    assert calls[0]["period_ns"] == 123
    assert calls[0]["sds_dir"] == sds_dir
    assert calls[0]["failures"] == []


def test_capture_failure_recorded_and_import_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _write_voice(tmp_path / "voice.syx", "Alpha", 0x11)

    def fake_capture(*args: Any, **kwargs: Any) -> int:
        raise RuntimeError("boom capture")

    monkeypatch.setattr(libraryassets, "capture_and_link", fake_capture)
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(source, library, store=object())
        rows = library.list_records()
    assert summary.imported == 1
    assert summary.linked == 0
    assert summary.files_failed == 0
    assert [row.name for row in rows] == ["Alpha"]
    assert len(summary.issues) == 1
    assert summary.issues[0].path == "voice.syx"
    assert "capture" in summary.issues[0].reason
    assert "boom capture" in summary.issues[0].reason


def test_capture_failures_list_recorded_as_issues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _write_voice(tmp_path / "voice.syx", "Alpha", 0x11)

    def fake_capture(  # noqa: PLR0913 -- mirrors capture_and_link
        store: Any,
        library: Any,
        source_path: str,
        *,
        period_ns: int | None = None,
        sds_dir: Any = None,
        failures: list[str] | None = None,
    ) -> int:
        if failures is not None:
            failures.append(source_path)
        return 0

    monkeypatch.setattr(libraryingest, "capture_and_link", fake_capture)
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(source, library, store=object())
    assert summary.imported == 1
    assert summary.linked == 0
    assert len(summary.issues) == 1
    assert summary.issues[0].path == "voice.syx"
    assert "capture" in summary.issues[0].reason
    assert summary.issues[0].reason.endswith(str(source))


def test_capture_samples_false_and_store_none_skip_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_capture(*args: Any, **kwargs: Any) -> int:
        raise AssertionError("capture must not be called")

    monkeypatch.setattr(libraryassets, "capture_and_link", fake_capture)
    source = _write_voice(tmp_path / "voice.syx", "Alpha", 0x11)
    other = _write_voice(tmp_path / "other.syx", "Other", 0x22)
    with _library(tmp_path / "lib.db") as library:
        disabled = import_path(source, library, store=object(), capture_samples=False)
        no_store = import_path(other, library, store=None)
        rows = library.list_records()
    assert disabled.imported == 1
    assert disabled.linked == 0
    assert disabled.issues == ()
    assert no_store.imported == 1
    assert no_store.linked == 0
    assert no_store.issues == ()
    assert len(rows) == 2
