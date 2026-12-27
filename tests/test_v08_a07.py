# SPDX-License-Identifier: GPL-2.0-or-later
"""The library window opens shared dedupe with TG500 protection and helpers."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import Mock

import pytest
from textual.widgets import DataTable, Static

from tg500 import dumps, syxdb, waveassets
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.libraryassets import asset_path_for
from tg500ed.screens.help import DEDUPE_HELP_SECTIONS
from tg500ed.syxdbui import Tg500LibraryScreen
from vinsynlib.ui.dedupe import DedupeScreen
from vinsynlib.ui.help import HelpModal


def _voice(name: str, level: int = 127) -> bytes:
    data = bytearray(DemoDevice().voice)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[119:122] = bytes((0, 0, 10))
    data[117] = level
    return bytes(data)


def _link(sidecar: str | Path, record_id: int) -> None:
    path = Path(sidecar)
    with waveassets.WaveAssetStore(path):
        pass
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT OR IGNORE INTO wave_set "
            "(id, set_digest, source_path, source_container, panel_assignment) "
            "VALUES (1, 'invented', 'invented', 'g01', '')"
        )
        connection.execute(
            "INSERT INTO record_wave_set (record_id, set_id, role) "
            "VALUES (?, 1, 'root')",
            (record_id,),
        )


class _Gate:
    armed = True

    def check(self):
        return None

    def describe(self) -> str:
        return "write gate ARMED"


class _Previewer:
    def __init__(self) -> None:
        self.calls: list[bytes] = []

    def preview(self, record: bytes, kind: str, play=None):
        from vinsynlib.ui.library import PreviewResult

        self.calls.append(bytes(record))
        return PreviewResult("verified", "", bool(play))


@pytest.mark.asyncio
async def test_library_D_opens_shared_dedupe_with_help_and_similar(
    tmp_path: Path,
) -> None:
    library_path = tmp_path / "library.db"
    with syxdb.SyxLibrary(str(library_path)) as library:
        ids = [
            library.insert_record(_voice("Alpha", 127), kind="voice"),
            library.insert_record(_voice("Beta", 105), kind="voice"),
        ]
    app = Tg500edApp(device=DemoDevice(), demo=True, library_path=str(library_path))
    async with app.run_test(size=(120, 40)) as pilot:
        app._open_library()
        await pilot.pause()
        parent = app.screen
        assert isinstance(parent, Tg500LibraryScreen)
        await pilot.press("D")
        await pilot.pause()
        dedupe = app.screen
        assert isinstance(dedupe, DedupeScreen)
        assert dedupe._library is parent.library
        assert dedupe._similar_kind == "voice"
        assert dedupe._discard_guard is not None
        assert parent._erase_guard is not None
        await pilot.press("question_mark")
        await pilot.pause()
        assert isinstance(app.screen, HelpModal)
        assert app.screen._sections is DEDUPE_HELP_SECTIONS
        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("s")
        await app.workers.wait_for_complete()
        await pilot.pause()
        table = dedupe.query_one("#dedupe-table", DataTable)
        assert table.row_count == 1
        assert ids[0] in [pair.a.id for pair in dedupe._pairs]
        await pilot.press("escape", "escape")
        await pilot.pause()
        assert [row.id for row in parent.current_rows()] == ids
        assert app.screen is parent


@pytest.mark.asyncio
async def test_library_preview_uses_injected_synchronous_previewer(
    tmp_path: Path,
) -> None:
    library_path = tmp_path / "library.db"
    with syxdb.SyxLibrary(str(library_path)) as library:
        library.insert_record(_voice("Alpha"), kind="voice")
        library.insert_record(_voice("Alpha"), kind="voice")
    app = Tg500edApp(device=DemoDevice(), demo=True, library_path=str(library_path))
    stub = _Previewer()
    async with app.run_test(size=(120, 40)) as pilot:
        app._open_library()
        await pilot.pause()
        parent = app.screen
        assert isinstance(parent, Tg500LibraryScreen)
        parent._previewer = stub
        parent._write_gate = _Gate()
        parent._dedupe_arm_write = lambda done: done()
        await pilot.press("D")
        await pilot.pause()
        dedupe = app.screen
        assert isinstance(dedupe, DedupeScreen)
        await pilot.press("l")
        await pilot.pause()
        assert len(stub.calls) == 1
        assert "preview: loaded and verified" in dedupe._status


@pytest.mark.asyncio
@pytest.mark.parametrize("late", [False, True])
async def test_library_D_blocks_linked_row_keep_best(
    late: bool, tmp_path: Path
) -> None:
    library_path = tmp_path / "library.db"
    sidecar = asset_path_for(str(library_path))
    with syxdb.SyxLibrary(str(library_path)) as library:
        first = library.insert_record(_voice("Best"), kind="voice", rating=5)
        second = library.insert_record(_voice("Other"), kind="voice", rating=1)
    if not late:
        _link(sidecar, second)
    app = Tg500edApp(device=DemoDevice(), demo=True, library_path=str(library_path))
    async with app.run_test(size=(120, 40)) as pilot:
        app._open_library()
        await pilot.pause()
        parent = app.screen
        assert isinstance(parent, Tg500LibraryScreen)
        await pilot.press("D")
        await pilot.pause()
        dedupe = app.screen
        assert isinstance(dedupe, DedupeScreen)
        await pilot.press("k")
        await pilot.pause()
        if late:
            _link(sidecar, second)
        await pilot.press("y")
        await pilot.pause()
        assert [row.id for row in parent.library.list_records()] == [first, second]
        assert "refused" in dedupe._status.lower()
        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("down")
        await pilot.press("E")
        await pilot.pause()
        assert "erase refused" in str(
            parent.query_one("#library-status", Static).render()
        )
        assert parent.library.count(inactive=True) == 2


@pytest.mark.asyncio
async def test_library_dedupe_close_does_not_close_parent_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library_path = tmp_path / "library.db"
    with syxdb.SyxLibrary(str(library_path)) as library:
        first = library.insert_record(_voice("Best"), kind="voice", rating=5)
        library.insert_record(_voice("Other"), kind="voice", rating=1)
    app = Tg500edApp(device=DemoDevice(), demo=True, library_path=str(library_path))
    async with app.run_test(size=(120, 40)) as pilot:
        app._open_library()
        await pilot.pause()
        parent = app.screen
        assert isinstance(parent, Tg500LibraryScreen)
        close = Mock(wraps=parent.library.close)
        monkeypatch.setattr(parent.library, "close", close)
        await pilot.press("D")
        await pilot.pause()
        dedupe = app.screen
        assert isinstance(dedupe, DedupeScreen)
        await pilot.press("k")
        await pilot.pause()
        await pilot.press("y")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert close.call_count == 0
        assert [row.id for row in parent.library.list_records()] == [first]
        assert [row.id for row in parent.current_rows()] == [first]
        assert app.screen is parent
