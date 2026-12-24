# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""vinsynlib 0.7.0: the library backup is the shared store's online snapshot."""

from __future__ import annotations

from pathlib import Path

import pytest

from tg500 import dumps, syxdb, waveassets
from tg500ed import libraryassets


def _voice(name: str, fill: int) -> bytes:
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def _seeded(tmp_path: Path) -> tuple[Path, Path, Path]:
    library = tmp_path / "library.db"
    with syxdb.SyxLibrary(str(library)) as store:
        store.insert_record(_voice("Alpha", 0x11), kind="voice")
        store.insert_record(_voice("Beta", 0x22), kind="voice")
    sidecar = Path(libraryassets.asset_path_for(str(library)))
    with waveassets.WaveAssetStore(sidecar):
        pass
    manifest = sidecar.with_name("wave_device_state.json")
    manifest.write_text("{}", encoding="utf-8")
    return library, sidecar, manifest


def test_the_library_sidecar_and_manifest_are_copied(tmp_path: Path) -> None:
    library, _sidecar, _manifest = _seeded(tmp_path)
    destination = tmp_path / "backup"
    copied = libraryassets.backup_library(str(library), destination)
    assert copied[0] == (library, destination / "library.db")
    assert {copy.name for _source, copy in copied} == {
        "library.db",
        "wave_assets.sqlite",
        "wave_device_state.json",
    }
    with syxdb.SyxLibrary(str(destination / "library.db")) as backed_up:
        assert backed_up.count() == 2


def test_rows_committed_while_the_library_is_open_are_in_the_copy(
    tmp_path: Path,
) -> None:
    library, _sidecar, _manifest = _seeded(tmp_path)
    destination = tmp_path / "backup"
    with syxdb.SyxLibrary(str(library)) as live:
        live.insert_record(_voice("Gamma", 0x33), kind="voice")
        libraryassets.backup_library(str(library), destination)
    with syxdb.SyxLibrary(str(destination / "library.db")) as backed_up:
        assert backed_up.count() == 3


def test_a_used_destination_is_refused_unless_forced(tmp_path: Path) -> None:
    library, _sidecar, _manifest = _seeded(tmp_path)
    destination = tmp_path / "backup"
    destination.mkdir()
    (destination / "notes.txt").write_text("older", encoding="utf-8")
    with pytest.raises(waveassets.WaveAssetError, match="not empty"):
        libraryassets.backup_library(str(library), destination)
    copied = libraryassets.backup_library(str(library), destination, force=True)
    assert len(copied) == 3


def test_nothing_to_copy_and_nothing_to_back_up(tmp_path: Path) -> None:
    assert libraryassets.backup_library(":memory:", tmp_path / "memory") == []
    assert libraryassets.backup_library(None, tmp_path / "none") == []
    missing = tmp_path / "gone.db"
    with pytest.raises(waveassets.WaveAssetError, match="does not exist"):
        libraryassets.backup_library(str(missing), tmp_path / "out")
    assert not missing.exists()
