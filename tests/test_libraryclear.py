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
# with this program. If not, see <https://www.gnu.org/licenses/>.

"""The safe clear-library service: backup, verify, lock, then clear.

Every store is an explicit temporary file (or ``:memory:``); the safety
root is redirected into ``tmp_path`` by the autouse conftest fixture, so
no real ``~/.local`` path and no MIDI port is ever touched.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from tg500 import dumps, syxdb, waveassets
from tg500ed import libraryassets
from tg500ed.libraryclear import LibraryClearError, clear_library
from vinsynlib import syxdb as shared_syxdb

_EXPECTED_ASSETS = {"samples": 1, "keymaps": 1, "sets": 1, "links": 1}
_ZERO_ASSETS = {"samples": 0, "keymaps": 0, "sets": 0, "links": 0}
_DEVICE_BYTES = b'{"device": "keep-me"}'


class _StubStore:
    """A store that only records its clear and reports fixed counts."""

    def __init__(self) -> None:
        self.cleared = False

    def clear_assets(self) -> dict[str, int]:
        self.cleared = True
        return {"samples": 3, "keymaps": 0, "sets": 1, "links": 2}


def _library_record(name: str = "Alpha") -> bytes:
    """A synthetic voice record carrying an invented name."""
    length = dumps.FORMATS[dumps.FMT_VOICE][1]
    assert length is not None
    data = bytearray((index * 7 + 3) & 0x7F for index in range(length))
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def _paths(tmp_path: Path, stem: str) -> tuple[Path, Path, Path]:
    """Library, sidecar and device-manifest paths for one case."""
    directory = tmp_path / stem
    directory.mkdir(parents=True, exist_ok=True)
    library_path = directory / "library.db"
    sidecar = Path(libraryassets.asset_path_for(str(library_path)))
    device_state = sidecar.with_name("wave_device_state.json")
    device_state.write_bytes(_DEVICE_BYTES)
    return library_path, sidecar, device_state


def _seed_assets(sidecar: Path, record_id: int) -> None:
    """One sample, keymap, set, waveform and link in the sidecar."""
    connection = sqlite3.connect(sidecar)
    try:
        connection.execute(
            "INSERT INTO sample_data"
            " (digest, bits, period_ns, frames, loop_start, loop_end,"
            " loop_type, pcm)"
            " VALUES ('sample-digest', 16, 22675, 4, 1, 3, 0, ?)",
            (b"\x00\x01\x00\x02",),
        )
        connection.execute(
            "INSERT INTO sample_keymap (digest, payload)"
            " VALUES ('keymap-digest', ?)",
            (b"\x00",),
        )
        connection.execute(
            "INSERT INTO wave_set"
            " (id, set_digest, source_path, source_container,"
            " panel_assignment)"
            " VALUES (1, 'set-digest', 'source.G01', 'G01', 'CD')"
        )
        connection.execute(
            "INSERT INTO wave_set_sample"
            " (set_id, position, source_number, sample_digest,"
            " keymap_digest)"
            " VALUES (1, 0, 1, 'sample-digest', 'keymap-digest')"
        )
        connection.execute(
            "INSERT INTO wave_set_waveform"
            " (set_id, source_wave, name, from_sample, to_sample,"
            " sample_digests_json)"
            " VALUES (1, 0, 'Test', 1, 1, '[\"sample-digest\"]')"
        )
        connection.execute(
            "INSERT INTO record_wave_set (record_id, set_id, role)"
            " VALUES (?, 1, 'root')",
            (record_id,),
        )
        connection.commit()
    finally:
        connection.close()


def _asset_stats(path: Path) -> dict[str, int]:
    """Sidecar row counts read through a fresh connection."""
    queries = {
        "samples": "SELECT COUNT(*) FROM sample_data",
        "keymaps": "SELECT COUNT(*) FROM sample_keymap",
        "sets": "SELECT COUNT(*) FROM wave_set",
        "links": "SELECT COUNT(*) FROM record_wave_set",
    }
    connection = sqlite3.connect(path)
    try:
        return {
            key: int(connection.execute(query).fetchone()[0])
            for key, query in queries.items()
        }
    finally:
        connection.close()


def _device_snapshot(path: Path) -> tuple[bytes, int]:
    """A manifest's bytes and mtime, for unchanged assertions."""
    return path.read_bytes(), path.stat().st_mtime_ns


def _insert(library: syxdb.SyxLibrary, *names: str) -> list[int]:
    """Insert one voice record per name and return their ids."""
    return [
        library.insert_record(_library_record(name), kind=syxdb.VOICE)
        for name in names
    ]


def test_clear_library_clears_both_stores_and_backs_up(tmp_path: Path) -> None:
    library_path, sidecar, device_state = _paths(tmp_path, "success")
    backup_dir = tmp_path / "success-backup"
    before = _device_snapshot(device_state)

    with (
        syxdb.SyxLibrary(str(library_path)) as library,
        waveassets.WaveAssetStore(sidecar) as store,
    ):
        ids = _insert(library, "Alpha", "Beta", "Gamma")
        library.set_active(ids[2], False)
        _seed_assets(sidecar, ids[0])
        assert library.count(inactive=True) == 3
        assert store.stats() == _EXPECTED_ASSETS

        report = clear_library(
            library,
            store,
            library_path=str(library_path),
            backup_dir=backup_dir,
        )

        assert report.backup_dir == backup_dir
        assert report.records == 3
        assert report.assets == _EXPECTED_ASSETS
        assert report.library_path == str(library_path)
        assert library.count(inactive=True) == 0
        assert store.stats() == _ZERO_ASSETS

    # The backup holds the original library and sidecar, and both open.
    assert (backup_dir / "library.db").is_file()
    assert (backup_dir / "wave_assets.sqlite").is_file()
    with syxdb.SyxLibrary(str(backup_dir / "library.db")) as backed_up:
        assert backed_up.count(inactive=True) == 3
    assert _asset_stats(backup_dir / "wave_assets.sqlite") == _EXPECTED_ASSETS
    # The device manifest beside the live stores was never touched.
    assert _device_snapshot(device_state) == before


def test_clear_library_defaults_to_a_safety_dir(tmp_path: Path) -> None:
    library_path, sidecar, _state = _paths(tmp_path, "default")
    with (
        syxdb.SyxLibrary(str(library_path)) as library,
        waveassets.WaveAssetStore(sidecar) as store,
    ):
        ids = _insert(library, "Alpha")
        _seed_assets(sidecar, ids[0])

        report = clear_library(library, store)

        assert report.backup_dir is not None
        assert report.backup_dir.parent == tmp_path / "safety"
        assert report.backup_dir.name.startswith("library-clear-")
        assert (report.backup_dir / "library.db").is_file()
        assert (report.backup_dir / "wave_assets.sqlite").is_file()
        assert report.library_path == str(library_path)
        assert library.count(inactive=True) == 0
        assert store.stats() == _ZERO_ASSETS


def test_clear_library_without_a_store_refuses_when_sidecar_exists(
    tmp_path: Path,
) -> None:
    library_path, sidecar, device_state = _paths(tmp_path, "nostore")
    backup_dir = tmp_path / "nostore-backup"
    before = _device_snapshot(device_state)

    with (
        syxdb.SyxLibrary(str(library_path)) as library,
        waveassets.WaveAssetStore(sidecar) as store,
    ):
        ids = _insert(library, "Alpha", "Beta")
        _seed_assets(sidecar, ids[0])

        with pytest.raises(LibraryClearError, match="missing asset store"):
            clear_library(library, backup_dir=backup_dir)

        assert library.count(inactive=True) == 2
        assert store.stats() == _EXPECTED_ASSETS

    assert not backup_dir.exists()
    assert _asset_stats(sidecar) == _EXPECTED_ASSETS
    assert _device_snapshot(device_state) == before


def test_clear_library_without_a_store_clears_records_when_no_sidecar(
    tmp_path: Path,
) -> None:
    library_path, sidecar, device_state = _paths(tmp_path, "nostore-nosidecar")
    assert not sidecar.is_file()
    backup_dir = tmp_path / "nostore-nosidecar-backup"
    before = _device_snapshot(device_state)

    with syxdb.SyxLibrary(str(library_path)) as library:
        _insert(library, "Alpha", "Beta")

        report = clear_library(library, backup_dir=backup_dir)

        assert report.records == 2
        assert report.assets == {}
        assert report.backup_dir == backup_dir
        assert library.count(inactive=True) == 0

    assert not sidecar.is_file()
    assert (backup_dir / "library.db").is_file()
    assert _device_snapshot(device_state) == before


def test_clear_library_locked_by_another_holder_changes_nothing(
    tmp_path: Path,
) -> None:
    fcntl = pytest.importorskip("fcntl")
    library_path, sidecar, device_state = _paths(tmp_path, "locked")
    backup_dir = tmp_path / "locked-backup"
    before = _device_snapshot(device_state)
    lock_path = Path(f"{library_path}.clear.lock")

    with (
        syxdb.SyxLibrary(str(library_path)) as library,
        waveassets.WaveAssetStore(sidecar) as store,
    ):
        ids = _insert(library, "Alpha", "Beta")
        _seed_assets(sidecar, ids[0])

        handle = lock_path.open("a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            with pytest.raises(LibraryClearError):
                clear_library(library, store, backup_dir=backup_dir)
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            handle.close()

        assert library.count(inactive=True) == 2
        assert store.stats() == _EXPECTED_ASSETS
    assert not backup_dir.exists()
    assert _device_snapshot(device_state) == before


@pytest.mark.parametrize("mode", ["raise", "noop", "corrupt"])
def test_backup_failure_leaves_data_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    library_path, sidecar, device_state = _paths(tmp_path, f"fail-{mode}")
    backup_dir = tmp_path / f"fail-{mode}-backup"
    before = _device_snapshot(device_state)
    real_backup = shared_syxdb.SyxLibrary.backup_to

    def fake_backup(
        self: Any, destination: Any, **kwargs: Any
    ) -> list[tuple[Path, Path]]:
        if mode == "raise":
            raise OSError("disk full")
        if mode == "noop":
            return []
        copied = real_backup(self, destination, **kwargs)
        # Corrupt every copied file (WAL sidecars included): corrupting
        # only the main database would be masked by its copied -wal.
        for _source, copy in copied:
            copy.write_bytes(b"not a database")
        return copied

    monkeypatch.setattr(shared_syxdb.SyxLibrary, "backup_to", fake_backup)

    with (
        syxdb.SyxLibrary(str(library_path)) as library,
        waveassets.WaveAssetStore(sidecar) as store,
    ):
        ids = _insert(library, "Alpha", "Beta")
        _seed_assets(sidecar, ids[0])

        with pytest.raises(LibraryClearError):
            clear_library(library, store, backup_dir=backup_dir)

        assert library.count(inactive=True) == 2
        assert store.stats() == _EXPECTED_ASSETS
    assert _device_snapshot(device_state) == before


def test_clear_library_refuses_a_nonempty_backup_dir(tmp_path: Path) -> None:
    library_path, sidecar, device_state = _paths(tmp_path, "occupied")
    backup_dir = tmp_path / "occupied-backup"
    backup_dir.mkdir()
    sentinel = backup_dir / "keep.txt"
    sentinel.write_bytes(b"keep-me")
    before = _device_snapshot(device_state)

    with (
        syxdb.SyxLibrary(str(library_path)) as library,
        waveassets.WaveAssetStore(sidecar) as store,
    ):
        ids = _insert(library, "Alpha")
        _seed_assets(sidecar, ids[0])

        with pytest.raises(LibraryClearError):
            clear_library(library, store, backup_dir=backup_dir)

        assert library.count(inactive=True) == 1
        assert store.stats() == _EXPECTED_ASSETS
    assert sentinel.read_bytes() == b"keep-me"
    assert _device_snapshot(device_state) == before


def test_store_clear_failure_leaves_records_and_links_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library_path, sidecar, _state = _paths(tmp_path, "storefail")
    backup_dir = tmp_path / "storefail-backup"

    with (
        syxdb.SyxLibrary(str(library_path)) as library,
        waveassets.WaveAssetStore(sidecar) as store,
    ):
        ids = _insert(library, "Alpha", "Beta")
        _seed_assets(sidecar, ids[0])

        def boom() -> dict[str, int]:
            raise RuntimeError("asset clear refused")

        monkeypatch.setattr(store, "clear_assets", boom)

        with pytest.raises(LibraryClearError, match="asset clear refused"):
            clear_library(library, store, backup_dir=backup_dir)

        # Assets are cleared first, so this failure stops the clear
        # before any record (or its links) is touched.
        assert library.count(inactive=True) == 2
        assert store.stats() == _EXPECTED_ASSETS

    with syxdb.SyxLibrary(str(backup_dir / "library.db")) as backed_up:
        assert backed_up.count(inactive=True) == 2
    assert _asset_stats(backup_dir / "wave_assets.sqlite") == _EXPECTED_ASSETS


def test_records_failure_after_assets_clear_raises_and_keeps_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library_path, sidecar, _state = _paths(tmp_path, "clearfail")
    backup_dir = tmp_path / "clearfail-backup"

    with (
        syxdb.SyxLibrary(str(library_path)) as library,
        waveassets.WaveAssetStore(sidecar) as store,
    ):
        ids = _insert(library, "Alpha", "Beta")
        _seed_assets(sidecar, ids[0])

        def boom() -> int:
            raise RuntimeError("clear refused")

        monkeypatch.setattr(library.shared, "clear_records", boom)

        with pytest.raises(LibraryClearError, match="clear refused"):
            clear_library(library, store, backup_dir=backup_dir)

        # Assets were cleared first; the records themselves survive,
        # and the verified backup still holds both original stores.
        assert library.count(inactive=True) == 2
        assert store.stats() == _ZERO_ASSETS

    with syxdb.SyxLibrary(str(backup_dir / "library.db")) as backed_up:
        assert backed_up.count(inactive=True) == 2
    assert _asset_stats(backup_dir / "wave_assets.sqlite") == _EXPECTED_ASSETS


def test_in_memory_library_clears_without_a_backup() -> None:
    with syxdb.SyxLibrary(":memory:") as library:
        _insert(library, "Alpha", "Beta")
        with waveassets.WaveAssetStore(":memory:") as store:
            report = clear_library(library, store)
            assert report.backup_dir is None
            assert report.records == 2
            assert report.assets == _ZERO_ASSETS
            assert report.library_path == ":memory:"
            assert library.count(inactive=True) == 0
            assert store.stats() == _ZERO_ASSETS

        _insert(library, "Gamma")
        stub = _StubStore()
        report = clear_library(library, stub, library_path=":memory:")
        assert stub.cleared
        assert report.records == 1
        assert report.assets == {"samples": 3, "keymaps": 0, "sets": 1, "links": 2}
        assert report.backup_dir is None
        assert report.library_path == ":memory:"

        # An in-memory library needs no store: there is no persistent
        # sidecar whose links could be inherited by reused record ids.
        _insert(library, "Delta")
        report = clear_library(library, library_path=":memory:")
        assert report.records == 1
        assert report.assets == {}
        assert report.backup_dir is None
        assert library.count(inactive=True) == 0
