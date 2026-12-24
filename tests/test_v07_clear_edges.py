# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Edges of the shared clear: no manifest, no sidecar file, odd store answers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tg500 import dumps, syxdb, waveassets
from tg500ed import libraryassets
from tg500ed.libraryclear import LibraryClearError, clear_library


def _voice(name: str, fill: int) -> bytes:
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


class _Store:
    """A store with no file behind it, answering ``clear_assets`` as told."""

    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.cleared = 0

    def clear_assets(self) -> Any:
        self.cleared += 1
        return self.answer


def test_without_a_manifest_only_the_sidecar_is_copied(tmp_path: Path) -> None:
    library_path = tmp_path / "library.db"
    sidecar = Path(libraryassets.asset_path_for(str(library_path)))
    backup_dir = tmp_path / "backup"
    with (
        syxdb.SyxLibrary(str(library_path)) as library,
        waveassets.WaveAssetStore(sidecar) as store,
    ):
        library.insert_record(_voice("Alpha", 0x11), kind="voice")
        report = clear_library(library, store, backup_dir=backup_dir)
    assert report.records == 1
    assert not (backup_dir / "wave_device_state.json").exists()
    assert (backup_dir / "wave_assets.sqlite").is_file()
    assert not (tmp_path / "wave_device_state.json").exists()


def test_a_store_without_a_sidecar_file_is_cleared_after_the_records(
    tmp_path: Path,
) -> None:
    library_path = tmp_path / "library.db"
    store = _Store({"samples": 2, "keymaps": 0, "sets": 1, "links": 1})
    with syxdb.SyxLibrary(str(library_path)) as library:
        library.insert_record(_voice("Alpha", 0x11), kind="voice")
        report = clear_library(library, store, backup_dir=tmp_path / "backup")
        assert library.count(inactive=True) == 0
    assert store.cleared == 1
    assert report.assets == {"samples": 2, "keymaps": 0, "sets": 1, "links": 1}
    assert report.backup_dir == tmp_path / "backup"


def test_a_store_answering_none_reports_no_assets(tmp_path: Path) -> None:
    with syxdb.SyxLibrary(str(tmp_path / "library.db")) as library:
        report = clear_library(library, _Store(None), backup_dir=tmp_path / "b")
    assert report.assets == {}


def test_a_store_answering_nonsense_is_a_clear_error(tmp_path: Path) -> None:
    with (
        syxdb.SyxLibrary(str(tmp_path / "library.db")) as library,
        pytest.raises(LibraryClearError, match="did not return asset counts"),
    ):
        clear_library(library, _Store("lots"), backup_dir=tmp_path / "b")


def test_an_in_memory_store_and_library_need_no_backup() -> None:
    store = _Store({"samples": 1})
    with syxdb.SyxLibrary(":memory:") as library:
        library.insert_record(_voice("Alpha", 0x11), kind="voice")
        report = clear_library(library, store)
    assert (report.backup_dir, report.records, report.assets) == (
        None,
        1,
        {"samples": 1},
    )
    assert report.library_path == ":memory:"


def test_an_object_without_a_shared_store_is_refused() -> None:
    class _NotALibrary:
        path = ":memory:"

    with pytest.raises(LibraryClearError, match="cannot clear its records"):
        clear_library(_NotALibrary())


def test_the_lock_file_name_is_unchanged(tmp_path: Path) -> None:
    library_path = tmp_path / "library.db"
    with syxdb.SyxLibrary(str(library_path)) as library:
        clear_library(library, backup_dir=tmp_path / "backup")
    assert Path(f"{library_path}.clear.lock").is_file()
