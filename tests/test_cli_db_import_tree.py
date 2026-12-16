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

"""``db-import`` over directory trees and archives.

Synthetic voice records only, always in a ``tmp_path`` library; no MIDI
port is opened.  The sound byte toggled here (byte 0) sits outside the
masked name field, so different values make different sounds that the
same-sound duplicate policy must not skip.
"""

from __future__ import annotations

import gzip
import lzma
import sqlite3
import zipfile
from pathlib import Path
from typing import Any

import pytest

from tg500 import dumps, g01, messages, syxdb
from tg500ed import cli, libraryassets


def _syx_bytes(name: str, sound_byte: int, mn: int = 0) -> bytes:
    width = dumps.FORMATS[dumps.FMT_VOICE][1]
    assert width is not None
    payload = bytearray(width)
    payload[0] = sound_byte
    payload[dumps.NAME_SLICE] = dumps.encode_name(name)
    return messages.bulk_dump(0, dumps.FMT_VOICE, 0, mn, bytes(payload))


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _write_voice(path: Path, name: str, sound_byte: int) -> Path:
    return _write(path, _syx_bytes(name, sound_byte))


def _run(
    capsys: pytest.CaptureFixture[str], *args: str
) -> tuple[int, str, str]:
    code = cli.main(list(args))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _names(db: Path) -> list[str]:
    with syxdb.SyxLibrary(str(db)) as lib:
        return [row.name for row in lib.list_records()]


# --- directories --------------------------------------------------------------


def test_recursive_directory_imports_top_and_nested(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "src"
    _write_voice(src / "top.syx", "Top", 0x11)
    _write_voice(src / "sub" / "nested.syx", "Nested", 0x22)
    _write_voice(src / "sub" / "deep" / "deeper.syx", "Deeper", 0x33)
    db = tmp_path / "lib.db"

    code, out, err = _run(capsys, "db-import", str(src), "--db", str(db))

    assert code == 0, err
    assert f"imported 3 record(s) into {db}; skipped 0 duplicate(s)" in out
    assert set(_names(db)) == {"Top", "Nested", "Deeper"}


def test_no_recursive_skips_nested(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "src"
    _write_voice(src / "top.syx", "Top", 0x11)
    _write_voice(src / "sub" / "nested.syx", "Nested", 0x22)
    db = tmp_path / "lib.db"

    code, out, err = _run(
        capsys,
        "db-import",
        str(src),
        "--db",
        str(db),
        "--no-recursive",
        "--no-samples",
    )

    assert code == 0, err
    assert "imported 1 record(s)" in out
    assert _names(db) == ["Top"]


def test_reimport_of_a_tree_skips_duplicates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "src"
    _write_voice(src / "top.syx", "Top", 0x11)
    _write_voice(src / "sub" / "nested.syx", "Nested", 0x22)
    db = tmp_path / "lib.db"

    code, out, err = _run(
        capsys, "db-import", str(src), "--db", str(db), "--no-samples"
    )
    assert code == 0, err
    assert "imported 2 record(s)" in out
    assert len(_names(db)) == 2

    code, out, err = _run(
        capsys, "db-import", str(src), "--db", str(db), "--no-samples"
    )
    assert code == 0, err
    assert "imported 0 record(s)" in out
    assert "skipped 2 duplicate(s)" in out
    assert len(_names(db)) == 2


# --- archives -----------------------------------------------------------------


def test_zip_archive_imports_its_members(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    archive = tmp_path / "pack.zip"
    with zipfile.ZipFile(archive, "w") as pack:
        pack.writestr("Disk1/voice.syx", _syx_bytes("Zipped", 0x44, mn=7))
    db = tmp_path / "lib.db"

    code, out, err = _run(capsys, "db-import", str(archive), "--db", str(db))

    assert code == 0, err
    assert "imported 1 record(s)" in out
    assert _names(db) == ["Zipped"]


@pytest.mark.parametrize(
    ("filename", "opener"),
    [("voice.syx.gz", gzip.open), ("voice.syx.xz", lzma.open)],
)
def test_single_file_compression_imports(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    filename: str,
    opener: Any,
) -> None:
    archive = tmp_path / filename
    with opener(archive, "wb") as handle:
        handle.write(_syx_bytes("Packed", 0x55, mn=2))
    db = tmp_path / "lib.db"

    code, out, err = _run(capsys, "db-import", str(archive), "--db", str(db))

    assert code == 0, err
    assert "imported 1 record(s)" in out
    assert _names(db) == ["Packed"]


def test_rar_is_reported_and_other_files_still_import(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "src"
    _write(src / "archive.rar", b"Rar!\x1a\x07\x00 payload")
    _write_voice(src / "good.syx", "Good", 0x11)
    db = tmp_path / "lib.db"

    code, out, err = _run(
        capsys, "db-import", str(src), "--db", str(db), "--no-samples"
    )

    assert code == 1
    assert "imported 1 record(s) into" in out
    combined = out + err
    assert "archive.rar" in combined
    assert "RAR" in combined
    assert "unsupported" in combined.lower()
    assert _names(db) == ["Good"]


# --- failures keep going --------------------------------------------------------


def test_corrupt_file_continues_and_returns_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "src"
    _write(src / "corrupt.syx", b"not a dump at all")
    _write_voice(src / "good.syx", "Good", 0x22)
    db = tmp_path / "lib.db"

    code, out, err = _run(
        capsys, "db-import", str(src), "--db", str(db), "--no-samples"
    )

    assert code == 1
    assert "imported 1 record(s) into" in out
    assert "corrupt.syx" in out + err
    assert _names(db) == ["Good"]


def test_no_samples_creates_no_sidecar(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "src"
    _write_voice(src / "top.syx", "Top", 0x11)
    _write_voice(src / "sub" / "nested.syx", "Nested", 0x22)
    db = tmp_path / "lib.db"

    code, out, err = _run(
        capsys, "db-import", str(src), "--db", str(db), "--no-samples"
    )

    assert code == 0, err
    assert "imported 2 record(s)" in out
    assert not Path(libraryassets.asset_path_for(str(db))).exists()


def test_missing_path_returns_2_without_creating_the_library(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"

    code, _out, err = _run(
        capsys, "db-import", str(tmp_path / "absent.syx"), "--db", str(db)
    )

    assert code == 2
    assert "absent.syx" in err
    assert not db.exists()


def test_unopenable_library_returns_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _write_voice(tmp_path / "voice.syx", "Alpha", 0x11)

    code, _out, err = _run(capsys, "db-import", str(source), "--db", str(tmp_path))

    assert code == 2
    assert err.strip() != ""


# --- support files and record-store failures -----------------------------------


def test_directory_with_wave_disk_and_samples_imports_cleanly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "src"
    _write(src / "Disk 2" / "set.G01", g01.WAVE_SIGNATURE + bytes(0x1000))
    _write(src / "Samples" / "sample00.syx", b"SDS data, not a TG500 dump")
    _write_voice(src / "Disk 1" / "good.syx", "Good", 0x11)
    db = tmp_path / "lib.db"

    code, out, err = _run(capsys, "db-import", str(src), "--db", str(db))

    assert code == 0, err
    assert "imported 1 record(s) into" in out
    assert err == ""
    assert _names(db) == ["Good"]


def test_insert_failure_is_an_issue_with_partial_summary_not_code_2(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src = tmp_path / "src"
    _write_voice(src / "a.syx", "Alpha", 0x11)
    _write_voice(src / "b.syx", "Beta", 0x22)
    _write_voice(src / "c.syx", "Gamma", 0x33)
    db = tmp_path / "lib.db"
    original_insert = syxdb.SyxLibrary.insert_record
    insert_calls = 0

    def flaky_insert(self: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal insert_calls
        insert_calls += 1
        if insert_calls == 2:
            raise sqlite3.Error("simulated store failure")
        return original_insert(self, *args, **kwargs)

    monkeypatch.setattr(syxdb.SyxLibrary, "insert_record", flaky_insert)

    code, out, err = _run(
        capsys, "db-import", str(src), "--db", str(db), "--no-samples"
    )

    assert code == 1
    assert "imported 1 record(s) into" in out
    combined = out + err
    assert "record store failed" in combined
    assert "simulated store failure" in combined
    assert "b.syx" in combined
    assert insert_calls == 2
    assert _names(db) == ["Alpha"]
