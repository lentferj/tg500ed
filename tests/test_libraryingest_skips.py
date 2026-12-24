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

"""Support files are quietly skipped during ingest.

A normal sample folder holds SDS dumps in ``Samples/`` and, for two-disk
sets, a wave-only ``Disk2/*.G01``.  Neither holds TG500 records, so a
directory import of one must not report them as failures.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from tg500 import dumps, g01, messages, syxdb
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
