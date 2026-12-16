# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under
# the terms of the GNU General Public License as published by the Free
# Software Foundation, either version 2 of the License, or (at your option)
# any later version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.
#
# You should have received a copy of the GNU General Public License along
# with this program.  If not, see <http://www.gnu.org/licenses/>.

"""Support files are quietly skipped; record-store failures are contained.

A normal sample folder holds SDS dumps in ``Samples/`` and, for two-disk
sets, a wave-only ``Disk2/*.G01``.  Neither holds TG500 records, so a
directory import of one must not report them as failures.  A library
store error during ingest, by contrast, is one issue for the current
file: the import stops, no sample capture is attempted for that file,
and the summary gathered so far is still returned.
"""

from __future__ import annotations

import sqlite3
import zipfile
from pathlib import Path
from typing import Any

import pytest

from tg500 import dumps, g01, messages, syxdb
from tg500ed import libraryassets
from tg500ed.libraryingest import import_path


def _syx_bytes(name: str, fill: int = 0x11, mn: int = 0) -> bytes:
    """One voice bulk dump; ``fill`` makes each sound's fingerprint."""
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return messages.bulk_dump(0, dumps.FMT_VOICE, 0, mn, bytes(data))


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _write_voice(path: Path, name: str, fill: int = 0x11) -> Path:
    return _write(path, _syx_bytes(name, fill))


def _wave_only_g01(signature: bytes = g01.WAVE_SIGNATURE) -> bytes:
    """A wave-only SY85 container: a wave signature and padding, no banks."""
    return signature + bytes(0x1000)


def _library(path: Path) -> syxdb.SyxLibrary:
    return syxdb.SyxLibrary(str(path))


# --- quietly skipped support files ---------------------------------------------


def test_samples_dirs_and_sample_basenames_quietly_skipped(
    tmp_path: Path,
) -> None:
    src = tmp_path / "src"
    garbage = b"SDS data, not a TG500 dump"
    _write(src / "Samples" / "sample00.syx", garbage)
    _write(src / "Samples" / "kick.syx", garbage)
    _write(src / "samples" / "drums.syx", garbage)
    _write(src / "sample01.syx", garbage)
    _write(src / "Sample02.SYX", garbage)
    _write_voice(src / "good.syx", "Good", 0x11)
    calls: list[tuple[int, int, str]] = []
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(
            src,
            library,
            progress=lambda done, total, display: calls.append(
                (done, total, display)
            ),
        )
        rows = library.list_records()
    assert summary.scanned == 6
    assert summary.imported == 1
    assert summary.skipped == 0
    assert summary.files_failed == 0
    assert summary.issues == ()
    assert [row.name for row in rows] == ["Good"]
    assert len(calls) == 6
    assert {call[2] for call in calls} == {
        "Samples/sample00.syx",
        "Samples/kick.syx",
        "samples/drums.syx",
        "sample01.syx",
        "Sample02.SYX",
        "good.syx",
    }


def test_wave_only_g01_and_g02_quietly_skipped(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write(src / "Disk 2" / "set.G01", _wave_only_g01())
    _write(src / "Disk 2" / "other.G02", _wave_only_g01(b"SY85WVALL"))
    _write_voice(src / "Disk 1" / "good.syx", "Good", 0x11)
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(src, library)
        rows = library.list_records()
    assert summary.scanned == 3
    assert summary.imported == 1
    assert summary.files_failed == 0
    assert summary.issues == ()
    assert [row.name for row in rows] == ["Good"]


def test_single_wave_only_g01_quietly_skipped(tmp_path: Path) -> None:
    source = _write(tmp_path / "wave.G01", _wave_only_g01())
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(source, library)
        rows = library.list_records()
    assert summary.scanned == 1
    assert summary.imported == 0
    assert summary.files_failed == 0
    assert summary.issues == ()
    assert rows == []


def test_archive_members_quietly_skipped(tmp_path: Path) -> None:
    archive = tmp_path / "pack.zip"
    with zipfile.ZipFile(archive, "w") as pack:
        pack.writestr("Samples/sample00.syx", b"SDS data, not a TG500 dump")
        pack.writestr("Disk2/set.G01", _wave_only_g01())
        pack.writestr("Disk1/good.syx", _syx_bytes("Good", 0x11))
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(archive, library)
        rows = library.list_records()
    assert summary.scanned == 3
    assert summary.imported == 1
    assert summary.files_failed == 0
    assert summary.issues == ()
    assert [row.name for row in rows] == ["Good"]


def test_corrupt_g01_and_random_syx_still_reported(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write(src / "bad.G01", b"NOPE" + bytes(1000))
    _write(src / "truncated.G01", g01.ALL_SIGNATURE + bytes(1000))
    _write(src / "corrupt.syx", b"not a dump at all")
    _write(src / "random.syx", b"random bytes, definitely not sysex")
    _write_voice(src / "good.syx", "Good", 0x11)
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(src, library)
        rows = library.list_records()
    assert summary.scanned == 5
    assert summary.imported == 1
    assert summary.files_failed == 4
    assert [row.name for row in rows] == ["Good"]
    assert {issue.path for issue in summary.issues} == {
        "bad.G01",
        "truncated.G01",
        "corrupt.syx",
        "random.syx",
    }


# --- record-store failures -------------------------------------------------------


def test_insert_failure_mid_file_preserves_counts_and_skips_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = (
        _syx_bytes("Alpha", 0x11)
        + _syx_bytes("Alpha", 0x11)
        + _syx_bytes("Beta", 0x22)
    )
    source = _write(tmp_path / "multi.syx", data)
    capture_calls: list[Any] = []

    def fake_capture(*args: Any, **kwargs: Any) -> int:
        capture_calls.append((args, kwargs))
        return 0

    monkeypatch.setattr(libraryassets, "capture_and_link", fake_capture)
    with _library(tmp_path / "lib.db") as library:
        original_insert = library.insert_record
        insert_calls = 0

        def flaky_insert(*args: Any, **kwargs: Any) -> Any:
            nonlocal insert_calls
            insert_calls += 1
            if insert_calls == 2:
                raise RuntimeError("simulated store failure")
            return original_insert(*args, **kwargs)

        library.insert_record = flaky_insert  # type: ignore[method-assign]
        summary = import_path(source, library, store=object())
        rows = library.list_records()
    assert summary.scanned == 1
    assert summary.imported == 1
    assert summary.skipped == 1
    assert summary.files_failed == 1
    assert summary.linked == 0
    assert summary.cancelled is False
    assert len(summary.issues) == 1
    assert summary.issues[0].path == "multi.syx"
    assert summary.issues[0].reason.startswith("record store failed:")
    assert "simulated store failure" in summary.issues[0].reason
    assert capture_calls == []
    assert insert_calls == 2
    assert [row.name for row in rows] == ["Alpha"]


@pytest.mark.parametrize(
    "exc",
    [
        ValueError("bad record"),
        RuntimeError("store exploded"),
        sqlite3.Error("database is locked"),
    ],
)
def test_find_matches_failure_stops_further_files(
    tmp_path: Path, exc: Exception
) -> None:
    src = tmp_path / "src"
    _write_voice(src / "a.syx", "Alpha", 0x11)
    _write_voice(src / "b.syx", "Beta", 0x22)
    _write_voice(src / "c.syx", "Gamma", 0x33)
    with _library(tmp_path / "lib.db") as library:
        original_find = library.find_matches
        find_calls = 0

        def flaky_find(*args: Any, **kwargs: Any) -> Any:
            nonlocal find_calls
            find_calls += 1
            if find_calls == 2:
                raise exc
            return original_find(*args, **kwargs)

        library.find_matches = flaky_find  # type: ignore[method-assign]
        summary = import_path(src, library)
        rows = library.list_records()
    assert summary.scanned == 2
    assert summary.imported == 1
    assert summary.skipped == 0
    assert summary.files_failed == 1
    assert len(summary.issues) == 1
    assert summary.issues[0].path == "b.syx"
    assert summary.issues[0].reason.startswith("record store failed:")
    assert str(exc) in summary.issues[0].reason
    assert find_calls == 2
    assert [row.name for row in rows] == ["Alpha"]
