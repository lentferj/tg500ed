# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Backing up an older library must not migrate the source."""

import sqlite3
from pathlib import Path

import pytest

from tg500 import dumps, syxdb, waveassets
from tg500.codec import Tg500Codec
from tg500ed.libraryassets import backup_library


def _legacy_library(path: Path) -> None:
    record = bytearray([0x11] * 206)
    record[dumps.NAME_SLICE] = dumps.encode_name("Alpha")
    with syxdb.SyxLibrary(str(path), codec=Tg500Codec()) as library:
        library.insert_record(record, kind="voice")


def _state(path: Path) -> tuple[list[tuple], list[tuple]]:
    connection = sqlite3.connect(path)
    try:
        return (
            connection.execute("SELECT * FROM records").fetchall(),
            connection.execute("SELECT * FROM library_meta").fetchall(),
        )
    finally:
        connection.close()


def test_backup_does_not_migrate_legacy_library(tmp_path: Path) -> None:
    source = tmp_path / "library.db"
    _legacy_library(source)
    before = _state(source)
    backup_library(str(source), tmp_path / "backup")
    assert _state(source) == before
    assert _state(tmp_path / "backup" / source.name) == before


def test_refused_backup_does_not_migrate_legacy_library(tmp_path: Path) -> None:
    source = tmp_path / "library.db"
    _legacy_library(source)
    before = _state(source)
    destination = tmp_path / "backup"
    destination.mkdir()
    (destination / "existing").write_text("keep")
    with pytest.raises(waveassets.WaveAssetError, match="not empty"):
        backup_library(str(source), destination)
    assert _state(source) == before
