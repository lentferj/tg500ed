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

"""``db-import`` unexpected ingest errors and ``clear_records``.

A failure raised by the ingest itself, after the library has opened,
is reported on stderr and returns 1 -- never the open-failure code 2 --
and rows already committed stay committed.  A missing source or a
library that cannot be opened still returns 2 before any ingest runs.
``SyxLibrary.clear_records`` empties a normal store through the shared store.
Synthetic records only, always in a ``tmp_path`` library; no MIDI port
is opened.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from tg500 import dumps, messages, syxdb
from tg500ed import cli, libraryassets, libraryingest


def _record_payload(name: str, sound_byte: int) -> bytes:
    width = dumps.FORMATS[dumps.FMT_VOICE][1]
    assert width is not None
    payload = bytearray(width)
    payload[0] = sound_byte
    payload[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(payload)


def _write_voice(path: Path, name: str, sound_byte: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        messages.bulk_dump(
            0, dumps.FMT_VOICE, 0, 0, _record_payload(name, sound_byte)
        )
    )
    return path


def _run(
    capsys: pytest.CaptureFixture[str], *args: str
) -> tuple[int, str, str]:
    code = cli.main(list(args))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _names(db: Path) -> list[str]:
    with syxdb.SyxLibrary(str(db)) as lib:
        return [row.name for row in lib.list_records()]


# --- unexpected ingest failures ----------------------------------------------


def test_import_path_runtime_error_returns_1_and_keeps_committed_row(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _write_voice(tmp_path / "voice.syx", "Kept", 0x11)
    db = tmp_path / "lib.db"

    def failing_import(path: Path, library: Any, **_kwargs: Any) -> Any:
        library.insert_record(
            _record_payload("Kept", 0x11),
            kind=syxdb.VOICE,
            source_path=str(path),
            name="Kept",
        )
        raise RuntimeError("boom after commit")

    monkeypatch.setattr(libraryingest, "import_path", failing_import)

    code, _out, err = _run(
        capsys, "db-import", str(source), "--db", str(db), "--no-samples"
    )

    assert code == 1
    assert "boom after commit" in err
    assert "error" in err
    assert _names(db) == ["Kept"]
    assert not Path(libraryassets.asset_path_for(str(db))).exists()


def test_import_path_sqlite_error_returns_1_not_2(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _write_voice(tmp_path / "voice.syx", "Alpha", 0x22)
    db = tmp_path / "lib.db"

    def failing_import(*_args: Any, **_kwargs: Any) -> Any:
        raise sqlite3.Error("ingest store exploded")

    monkeypatch.setattr(libraryingest, "import_path", failing_import)

    code, _out, err = _run(
        capsys, "db-import", str(source), "--db", str(db), "--no-samples"
    )

    assert code == 1
    assert "ingest store exploded" in err
    # The library opened before the ingest ran, so the file exists and
    # is empty rather than the import being refused up front.
    assert db.is_file()
    assert _names(db) == []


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


def test_unopenable_library_returns_2_before_any_ingest(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _write_voice(tmp_path / "voice.syx", "Alpha", 0x33)
    called: list[bool] = []

    def forbidden_import(*_args: Any, **_kwargs: Any) -> Any:
        called.append(True)
        raise AssertionError("ingest ran against an unopened library")

    monkeypatch.setattr(libraryingest, "import_path", forbidden_import)

    # A directory cannot be opened as the library database.
    code, _out, err = _run(
        capsys, "db-import", str(source), "--db", str(tmp_path)
    )

    assert code == 2
    assert err.strip() != ""
    assert called == []


# --- clear_records -------------------------------------------------------------


def test_clear_records_normal_db(tmp_path: Path) -> None:
    db = tmp_path / "lib.db"
    with syxdb.SyxLibrary(str(db)) as library:
        library.insert_record(_record_payload("Alpha", 1), kind=syxdb.VOICE)
        library.insert_record(_record_payload("Beta", 2), kind=syxdb.VOICE)
        hidden = library.insert_record(
            _record_payload("Gamma", 3), kind=syxdb.VOICE
        )
        library.set_active(hidden, False)

        assert library.clear_records() == 3
        assert library.count(inactive=True) == 0
        assert library.clear_records() == 0
