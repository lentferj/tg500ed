# SPDX-License-Identifier: GPL-2.0-or-later
"""The library backup uses the shared online snapshot and its companions."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from textual.widgets import Static

from tg500 import dumps, syxdb, waveassets
from tg500ed import libraryassets
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from vinsynlib import syxdb as shared_syxdb


def _voice(name: str) -> bytes:
    data = bytearray([0x11] * 206)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def test_wrapper_backup_to_delegates_and_memory_is_empty(tmp_path: Path) -> None:
    with syxdb.SyxLibrary(":memory:") as memory:
        assert memory.backup_to(tmp_path / "memory-copy") == []
        assert not (tmp_path / "memory-copy").exists()

    source = tmp_path / "library.db"
    with syxdb.SyxLibrary(str(source)) as library:
        library.insert_record(_voice("Invented"), kind="voice")
        copied = library.backup_to(tmp_path / "copy")

    assert copied[0][0] == source
    copy = copied[0][1]
    assert copy.is_file()
    connection = sqlite3.connect(copy)
    try:
        assert connection.execute("SELECT COUNT(*) FROM records").fetchone() == (1,)
    finally:
        connection.close()


@pytest.mark.asyncio
async def test_B_uses_shared_backup_and_copies_companions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library_path = tmp_path / "library.db"
    sidecar = Path(libraryassets.asset_path_for(str(library_path)))
    manifest = sidecar.with_name("wave_device_state.json")
    manifest.write_bytes(b'{"device":"invented"}')
    with syxdb.SyxLibrary(str(library_path)) as library:
        library.insert_record(_voice("Invented"), kind="voice")
    with waveassets.WaveAssetStore(sidecar):
        pass
    destination = tmp_path / "safety"
    destination.mkdir()
    monkeypatch.setattr("tg500ed.safety.new_safety_dir", lambda prefix: destination)
    calls: list[tuple[Path, tuple[str, ...]]] = []
    original = shared_syxdb.SyxLibrary.backup_to

    def spy(self, target, *, companions=(), force=False):
        calls.append((Path(target), tuple(str(item) for item in companions)))
        return original(self, target, companions=companions, force=force)

    monkeypatch.setattr(shared_syxdb.SyxLibrary, "backup_to", spy)
    app = Tg500edApp(device=DemoDevice(), demo=True, library_path=str(library_path))
    async with app.run_test(size=(120, 40)) as pilot:
        app._open_library()
        await pilot.pause()
        screen = app.screen
        await pilot.press("B")
        await pilot.pause()
        assert calls == [
            (
                destination,
                (
                    str(sidecar),
                    str(manifest),
                ),
            )
        ]
        assert (destination / library_path.name).is_file()
        assert (destination / sidecar.name).is_file()
        assert (destination / manifest.name).read_bytes() == manifest.read_bytes()
        text = str(screen.query_one("#library-status", Static).render())
        assert "library backup: 3 file(s)" in text
