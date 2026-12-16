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
#
# You should have received a copy of the GNU General Public License along
# with this program.  If not, see <http://www.gnu.org/licenses/>.

"""Directory/archive scans only stage supported import suffixes.

A 206-byte text file is exactly one raw voice record wide, so staging it
from a sweep would let the importer bless it as a record.  Scans (via
``libraryingest.import_path``) must skip it silently, while an explicit
single ``.txt`` pick still goes through content detection.
"""

from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

from tg500 import archiveimport, dumps, messages, syxdb
from tg500ed.libraryingest import import_path

#: The suffixes a scan is expected to stage (mirrors the ingest set).
SUPPORTED = (".syx", ".sysex", ".mid", ".midi", ".g01", ".g02", ".bin")

#: 206 bytes of ASCII: valid size for a raw voice, nonsense as a record.
TEXT_RECORD = b"A" * 206


def _syx_bytes(name: str, fill: int = 0x11, mn: int = 0) -> bytes:
    """One voice bulk dump; ``fill`` makes each sound's fingerprint."""
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return messages.bulk_dump(0, dumps.FMT_VOICE, 0, mn, bytes(data))


def _raw_bytes(name: str, fill: int = 0x11) -> bytes:
    """One bare 206-byte voice record, no SysEx envelope."""
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _library(path: Path) -> syxdb.SyxLibrary:
    return syxdb.SyxLibrary(str(path))


def _zip_bytes(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _tar_bytes(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


# --- directory scans -----------------------------------------------------------


def test_directory_scan_skips_text_file_silently(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write(src / "notes.txt", TEXT_RECORD)
    _write(src / "voice.syx", _syx_bytes("Alpha", 0x11))
    _write(src / "sub" / "deep.txt", TEXT_RECORD)
    _write(src / "sub" / "other.SYX", _syx_bytes("Beta", 0x22))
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
    # The .txt files were never staged: not scanned, not failed, no issue,
    # and progress never mentions them.  Upper-case .SYX still counts.
    assert summary.scanned == 2
    assert summary.imported == 2
    assert summary.files_failed == 0
    assert summary.issues == ()
    assert {row.name for row in rows} == {"Alpha", "Beta"}
    assert [call[2] for call in calls] == ["sub/other.SYX", "voice.syx"]


# --- archive scans ---------------------------------------------------------------


def test_zip_scan_imports_only_supported_members(tmp_path: Path) -> None:
    archive = tmp_path / "pack.zip"
    with zipfile.ZipFile(archive, "w") as pack:
        pack.writestr("notes.txt", TEXT_RECORD)
        pack.writestr("Disk1/voice.syx", _syx_bytes("Zipped", 0x44, mn=7))
        pack.writestr("Disk1/readme.md", TEXT_RECORD)
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(archive, library)
        rows = library.list_records()
    assert summary.scanned == 1
    assert summary.imported == 1
    assert summary.files_failed == 0
    assert summary.issues == ()
    assert len(rows) == 1
    assert rows[0].name == "Zipped"
    assert rows[0].source_path.startswith("archive-v1:")


def test_tar_scan_imports_only_supported_members(tmp_path: Path) -> None:
    archive = tmp_path / "pack.tar"
    with tarfile.open(archive, "w") as pack:
        for name, data in {
            "notes.txt": TEXT_RECORD,
            "voice.syx": _syx_bytes("Tarred", 0x33, mn=2),
        }.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            pack.addfile(info, io.BytesIO(data))
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(archive, library)
        rows = library.list_records()
    assert summary.scanned == 1
    assert summary.imported == 1
    assert summary.files_failed == 0
    assert summary.issues == ()
    assert [row.name for row in rows] == ["Tarred"]


def test_tar_gz_scan_imports_only_supported_members(tmp_path: Path) -> None:
    archive = tmp_path / "pack.tar.gz"
    with tarfile.open(archive, "w:gz") as pack:
        for name, data in {
            "notes.txt": TEXT_RECORD,
            "voice.syx": _syx_bytes("TarGz", 0x19, mn=4),
        }.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            pack.addfile(info, io.BytesIO(data))
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(archive, library)
        rows = library.list_records()
    assert summary.scanned == 1
    assert summary.imported == 1
    assert summary.issues == ()
    assert [row.name for row in rows] == ["TarGz"]


def test_nested_archive_members_keep_the_filter(tmp_path: Path) -> None:
    inner = _zip_bytes(
        {"notes.txt": TEXT_RECORD, "voice.syx": _syx_bytes("Nested", 0x55)}
    )
    archive = tmp_path / "outer.zip"
    with zipfile.ZipFile(archive, "w") as pack:
        pack.writestr("inner.zip", inner)
        pack.writestr("top.txt", TEXT_RECORD)
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(archive, library)
        rows = library.list_records()
    assert summary.scanned == 1
    assert summary.imported == 1
    assert summary.issues == ()
    assert [row.name for row in rows] == ["Nested"]


def test_archive_member_with_unusual_suffix_is_expanded_by_magic(
    tmp_path: Path,
) -> None:
    inner = _zip_bytes({"voice.syx": _syx_bytes("Magic", 0x66)})
    archive = tmp_path / "outer.zip"
    with zipfile.ZipFile(archive, "w") as pack:
        pack.writestr("inner.data", inner)
        pack.writestr("notes.txt", TEXT_RECORD)
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(archive, library)
        rows = library.list_records()
    assert summary.imported == 1
    assert summary.issues == ()
    assert [row.name for row in rows] == ["Magic"]


# --- explicit single files -------------------------------------------------------


def test_explicit_text_file_with_raw_record_still_imports(
    tmp_path: Path,
) -> None:
    source = _write(tmp_path / "voice.txt", _raw_bytes("Rawtxt", 0x77))
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(source, library)
        rows = library.list_records()
    assert summary.scanned == 1
    assert summary.imported == 1
    assert summary.files_failed == 0
    assert summary.issues == ()
    assert len(rows) == 1
    assert rows[0].name == "Rawtxt"
    assert rows[0].source_path == str(source)


def test_explicit_text_file_with_sysex_still_imports(tmp_path: Path) -> None:
    source = _write(tmp_path / "voice.txt", _syx_bytes("SysexTxt", 0x18))
    with _library(tmp_path / "lib.db") as library:
        summary = import_path(source, library)
        rows = library.list_records()
    assert summary.imported == 1
    assert [row.name for row in rows] == ["SysexTxt"]


# --- staging defaults --------------------------------------------------------------


def test_stage_default_none_stages_every_suffix(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write(src / "notes.txt", TEXT_RECORD)
    _write(src / "voice.syx", _syx_bytes("Alpha", 0x11))
    with archiveimport.stage_import_source(src) as staged:
        assert staged.issues == ()
        assert [item.display_path for item in staged.files] == [
            "notes.txt",
            "voice.syx",
        ]


def test_stage_with_extensions_filters_directory_scan(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write(src / "notes.txt", TEXT_RECORD)
    _write(src / "voice.syx", _syx_bytes("Alpha", 0x11))
    with archiveimport.stage_import_source(
        src, extensions=SUPPORTED
    ) as staged:
        assert staged.issues == ()
        assert [item.display_path for item in staged.files] == ["voice.syx"]


def test_stage_with_extensions_filters_archive_members(tmp_path: Path) -> None:
    archive = tmp_path / "pack.tar"
    archive.write_bytes(
        _tar_bytes({"notes.txt": TEXT_RECORD, "voice.syx": b"voice"})
    )
    with archiveimport.stage_import_source(
        archive, extensions=list(SUPPORTED)
    ) as staged:
        assert staged.issues == ()
        assert [item.display_path for item in staged.files] == [
            "pack.tar!voice.syx"
        ]


def test_stage_explicit_single_file_bypasses_extensions(
    tmp_path: Path,
) -> None:
    source = _write(tmp_path / "voice.txt", _raw_bytes("Rawtxt", 0x77))
    with archiveimport.stage_import_source(
        source, extensions=SUPPORTED
    ) as staged:
        assert staged.issues == ()
        assert [item.display_path for item in staged.files] == ["voice.txt"]
        assert staged.files[0].local_path.read_bytes() == _raw_bytes(
            "Rawtxt", 0x77
        )
