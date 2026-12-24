# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""vinsynlib 0.7.0: the library clear is the shared clear_library."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from tg500 import dumps, syxdb, waveassets
from tg500ed import libraryassets, libraryclear
from tg500ed.libraryclear import LibraryClearError, clear_library
from vinsynlib import syxdb as shared

_ZERO = {"samples": 0, "keymaps": 0, "sets": 0, "links": 0}


def _voice(name: str, fill: int) -> bytes:
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def _paths(tmp_path: Path) -> tuple[Path, Path, Path]:
    library = tmp_path / "library.db"
    sidecar = Path(libraryassets.asset_path_for(str(library)))
    return library, sidecar, sidecar.with_name("wave_device_state.json")


def _seed_link(sidecar: Path, record_id: int) -> None:
    connection = sqlite3.connect(sidecar)
    try:
        connection.execute(
            "INSERT INTO wave_set"
            " (id, set_digest, source_path, source_container, panel_assignment)"
            " VALUES (1, 'set-1', 'source.G01', 'G01', 'CD')"
        )
        connection.execute(
            "INSERT INTO record_wave_set (record_id, set_id, role)"
            " VALUES (?, 1, 'root')",
            (record_id,),
        )
        connection.commit()
    finally:
        connection.close()


def test_the_error_is_the_shared_one() -> None:
    assert LibraryClearError is shared.LibraryClearError


def test_the_backup_holds_library_sidecar_and_manifest(tmp_path: Path) -> None:
    library_path, sidecar, manifest = _paths(tmp_path)
    backup_dir = tmp_path / "backup"
    with (
        syxdb.SyxLibrary(str(library_path)) as library,
        waveassets.WaveAssetStore(sidecar) as store,
    ):
        first = library.insert_record(_voice("Alpha", 0x11), kind="voice")
        library.insert_record(_voice("Beta", 0x22), kind="voice")
        _seed_link(sidecar, first)
        manifest.write_text('{"bases": [1, 2]}', encoding="utf-8")
        report = clear_library(library, store, backup_dir=backup_dir)
        assert library.count(inactive=True) == 0
        assert store.stats() == _ZERO
    assert report.backup_dir == backup_dir
    assert report.records == 2
    assert report.assets == {"samples": 0, "keymaps": 0, "sets": 1, "links": 1}
    assert report.library_path == str(library_path)
    assert (backup_dir / "wave_device_state.json").read_text(
        encoding="utf-8"
    ) == '{"bases": [1, 2]}'
    assert manifest.read_text(encoding="utf-8") == '{"bases": [1, 2]}'
    with syxdb.SyxLibrary(str(backup_dir / "library.db")) as backed_up:
        assert backed_up.count(inactive=True) == 2


def test_the_shared_clear_gets_both_sidecars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library_path, sidecar, manifest = _paths(tmp_path)
    seen: list[list[Path]] = []
    original = shared.clear_library

    def spy(store: Any, **kwargs: Any) -> Any:
        seen.append([Path(s.path) for s in kwargs["sidecars"]])
        return original(store, **kwargs)

    monkeypatch.setattr(shared, "clear_library", spy)
    with (
        syxdb.SyxLibrary(str(library_path)) as library,
        waveassets.WaveAssetStore(sidecar) as store,
    ):
        manifest.write_text("{}", encoding="utf-8")
        clear_library(library, store, backup_dir=tmp_path / "backup")
    assert seen == [[sidecar, manifest]]


def test_a_manifest_that_does_not_copy_refuses_the_clear(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library_path, sidecar, manifest = _paths(tmp_path)
    original = shared.SyxLibrary.backup_to

    def tampering(self: shared.SyxLibrary, destination: Path, **kwargs: Any) -> Any:
        copied = original(self, destination, **kwargs)
        (Path(destination) / manifest.name).write_text("{}  ", encoding="utf-8")
        return copied

    monkeypatch.setattr(shared.SyxLibrary, "backup_to", tampering)
    with (
        syxdb.SyxLibrary(str(library_path)) as library,
        waveassets.WaveAssetStore(sidecar) as store,
    ):
        library.insert_record(_voice("Alpha", 0x11), kind="voice")
        manifest.write_text("{}", encoding="utf-8")
        with pytest.raises(LibraryClearError):
            clear_library(library, store, backup_dir=tmp_path / "backup")
        assert library.count(inactive=True) == 1


def test_the_module_keeps_no_lock_or_verification_of_its_own() -> None:
    for name in ("_hold_lock", "_verify_backup", "_make_backup", "backup_library"):
        assert not hasattr(libraryclear, name)
