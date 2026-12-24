# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Edges of the shared-snapshot backup: wiring, refusals, missing companions."""

from __future__ import annotations

from pathlib import Path

import pytest

from tg500 import dumps, syxdb, waveassets
from tg500ed import libraryassets


def _library(tmp_path: Path) -> Path:
    path = tmp_path / "library.db"
    data = bytearray([0x11]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name("Alpha")
    with syxdb.SyxLibrary(str(path)) as store:
        store.insert_record(bytes(data), kind="voice")
    return path


def test_missing_companions_are_skipped(tmp_path: Path) -> None:
    library = _library(tmp_path)
    copied = libraryassets.backup_library(str(library), tmp_path / "out")
    assert [copy.name for _source, copy in copied] == ["library.db"]


def test_a_corrupt_library_is_a_wave_asset_error(tmp_path: Path) -> None:
    library = tmp_path / "library.db"
    library.write_bytes(b"not a database at all" * 64)
    with pytest.raises(waveassets.WaveAssetError):
        libraryassets.backup_library(str(library), tmp_path / "out")


def test_a_failed_integrity_check_is_a_wave_asset_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = _library(tmp_path)

    def broken(path: Path) -> None:
        raise RuntimeError(f"integrity check failed for {path}: nope")

    monkeypatch.setattr(libraryassets, "_verify_library_backup", broken)
    with pytest.raises(waveassets.WaveAssetError, match="integrity check failed"):
        libraryassets.backup_library(str(library), tmp_path / "out")


def test_a_file_as_destination_is_refused(tmp_path: Path) -> None:
    library = _library(tmp_path)
    target = tmp_path / "out"
    target.write_text("x", encoding="utf-8")
    with pytest.raises(waveassets.WaveAssetError, match="not a directory"):
        libraryassets.backup_library(str(library), target)
