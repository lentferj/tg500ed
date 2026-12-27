# SPDX-License-Identifier: GPL-2.0-or-later
"""Library dedupe edge ownership, guard and alternate sidecar checks."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from textual.widgets import Static

from tg500 import dumps, syxdb, waveassets
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.libraryassets import asset_path_for
from tg500ed.screens import library_dedupe
from tg500ed.screens.library_dedupe import make_asset_guard
from tg500ed.syxdbui import Tg500LibraryScreen
from vinsynlib.ui.dedupe import DedupeScreen


def _voice(name: str) -> bytes:
    data = bytearray(DemoDevice().voice)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[119:122] = bytes((0, 0, 10))
    data[117] = 127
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


@pytest.mark.asyncio
async def test_library_erase_and_discard_share_live_guard_and_hide_preserves(
    tmp_path: Path,
) -> None:
    library_path = tmp_path / "library.db"
    sidecar = asset_path_for(str(library_path))
    with syxdb.SyxLibrary(str(library_path)) as library:
        first = library.insert_record(_voice("Best"), kind="voice", rating=5)
        second = library.insert_record(_voice("Other"), kind="voice", rating=1)
    _link(sidecar, second)
    app = Tg500edApp(device=DemoDevice(), demo=True, library_path=str(library_path))
    async with app.run_test(size=(120, 40)) as pilot:
        app._open_library()
        await pilot.pause()
        parent = app.screen
        assert isinstance(parent, Tg500LibraryScreen)
        await pilot.press("D")
        await pilot.pause()
        await pilot.press("H")
        await pilot.pause()
        assert [row.id for row in parent.library.list_hidden()] == [first]
        hidden = parent.library.get(first)
        assert hidden is not None and hidden.rating == 5
        with waveassets.WaveAssetStore(sidecar) as assets:
            assert assets.has_link(second)
        await pilot.press("escape")
        await pilot.pause()
        assert parent.library.count(inactive=True) == 2
        assert isinstance(app.screen, type(parent))


@pytest.mark.asyncio
async def test_library_alternate_sidecar_is_used_for_similarity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from textual.app import App

    from tg500ed.syxdbui import Tg500LibraryScreen

    library_path = tmp_path / "alternate" / "library.db"
    library_path.parent.mkdir()
    calls: list[object] = []

    def factory(path):
        calls.append(path)

        def provide(rows, cancel, progress):
            from tg500 import similarity

            return similarity.find_similar(rows)

        return provide

    monkeypatch.setattr(library_dedupe, "make_similar_provider", factory)
    with syxdb.SyxLibrary(str(library_path)) as library:
        library.insert_record(_voice("Alpha"), kind="voice")
        library.insert_record(_voice("Alpha"), kind="voice")
        screen = Tg500LibraryScreen(library)
        app: App[None] = App()
        async with app.run_test(size=(120, 40)) as pilot:
            await app.push_screen(screen)
            await pilot.pause()
            assert calls == [asset_path_for(str(library_path))]
            await pilot.press("D")
            await pilot.pause()
            assert isinstance(app.screen, DedupeScreen)


@pytest.mark.asyncio
async def test_library_D_refuses_while_busy_and_keeps_parent_open(
    tmp_path: Path,
) -> None:
    app = Tg500edApp(
        device=DemoDevice(), demo=True, library_path=str(tmp_path / "library.db")
    )
    async with app.run_test(size=(120, 40)) as pilot:
        app._open_library()
        await pilot.pause()
        parent = app.screen
        assert isinstance(parent, Tg500LibraryScreen)
        parent._chain_live = True
        await pilot.press("D")
        await pilot.pause()
        assert app.screen is parent
        assert "busy" in str(parent.query_one("#library-status", Static).render())


def test_library_guard_uses_actual_store_and_memory_without_default(
    tmp_path: Path,
) -> None:
    from types import SimpleNamespace

    chosen = tmp_path / "alternate" / "library.db"
    chosen.parent.mkdir()
    row = SimpleNamespace(id=1)
    assert make_asset_guard(chosen)(row) is None
    assert make_asset_guard(":memory:")(row) is None
