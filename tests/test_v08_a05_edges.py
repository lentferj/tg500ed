"""A05 integration safety: actual sidecar, late links and retired scans."""

import sqlite3
import threading
from unittest.mock import Mock

import pytest
from textual.widgets import DataTable, Static

from tg500 import dumps, similarity, syxdb, waveassets
from tg500ed.app import Tg500edApp
from tg500ed.libraryassets import asset_path_for
from tg500ed.screens import library_dedupe
from vinsynlib.ui.confirm import ConfirmScreen
from vinsynlib.ui.dedupe import DedupeScreen


@pytest.fixture
def library(tmp_path):
    with syxdb.SyxLibrary(str(tmp_path / "alternate.db")) as store:
        for name, rating in (("Best", 5), ("Second", 2), ("Third", 1)):
            data = bytearray([17] * 206)
            data[dumps.NAME_SLICE] = dumps.encode_name(name)
            store.insert_record(bytes(data), kind="voice", rating=rating)
        yield store


def _link(path, record_id):
    # A real sidecar schema, containing an empty but valid wave-set link.
    with waveassets.WaveAssetStore(path):
        pass
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT OR IGNORE INTO wave_set "
            "(id, set_digest, source_path, source_container, panel_assignment) "
            "VALUES (1, 'fixture', 'invented', 'g01', '')"
        )
        connection.execute(
            "INSERT INTO record_wave_set (record_id, set_id, role) "
            "VALUES (?, 1, 'root')",
            (record_id,),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("late", [False, True])
async def test_one_link_blocks_entire_group_live(late, tmp_path, library):
    records = library.list_records()
    victim = records[-1]
    sidecar = asset_path_for(library.path)
    if not late:
        _link(sidecar, victim.id)
    app = Tg500edApp(demo=True, library_path=str(tmp_path / "unrelated.db"))
    async with app.run_test() as pilot:
        app._open_dedupe(library=library)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        if late:
            assert isinstance(app.screen, ConfirmScreen)
            _link(sidecar, victim.id)
            await pilot.press("y")
            await pilot.pause()
        assert [row.id for row in library.list_records()] == [row.id for row in records]
        assert library.list_hidden() == []
        with waveassets.WaveAssetStore(sidecar) as assets:
            assert assets.has_link(victim.id)


@pytest.mark.asyncio
async def test_linked_discard_refused_but_hide_preserves_link(tmp_path, library):
    best = library.duplicate_groups()[0].best
    sidecar = asset_path_for(library.path)
    _link(sidecar, best.id)
    app = Tg500edApp(demo=True)
    async with app.run_test() as pilot:
        app._open_dedupe(library=library)
        await pilot.pause()
        screen = app.screen
        await pilot.press("d")
        await pilot.pause()
        assert app.screen is screen
        assert "linked" in str(screen.query_one("#dedupe-status", Static).render())
        assert library.count() == 3
        await pilot.press("H")
        await pilot.pause()
        assert [row.id for row in library.list_hidden()] == [best.id]
        assert library.get(best.id).rating == 5
        with waveassets.WaveAssetStore(sidecar) as assets:
            assert assets.has_link(best.id)


@pytest.mark.asyncio
async def test_similarity_receives_actual_injected_library_sidecar(
    monkeypatch, tmp_path, library
):
    provider = Mock(return_value=similarity.find_similar([]))
    factory = Mock(return_value=provider)
    monkeypatch.setattr(library_dedupe, "make_similar_provider", factory)
    app = Tg500edApp(demo=True, library_path=str(tmp_path / "unrelated.db"))
    async with app.run_test() as pilot:
        app._open_dedupe(library=library)
        await pilot.pause()
        factory.assert_called_once_with(asset_path_for(library.path))
        await pilot.press("s")
        await app.workers.wait_for_complete()
        await pilot.pause()
        provider.assert_called_once()
        assert {row.id for row in provider.call_args.args[0]} == {
            row.id for row in library.list_records()
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("retire", ["cover", "close"])
async def test_late_provider_cannot_refresh_another_screen(
    retire, monkeypatch, library
):
    started, release = threading.Event(), threading.Event()
    cancelled = []

    def provide(rows, cancel, progress):
        started.set()
        assert release.wait(5), "test must release provider"
        cancelled.append(cancel())
        progress(123, 123)
        return similarity.find_similar(rows)

    monkeypatch.setattr(library_dedupe, "make_similar_provider", lambda path: provide)
    app = Tg500edApp(demo=True)
    try:
        async with app.run_test() as pilot:
            app._open_dedupe(library=library)
            await pilot.pause()
            old = app.screen
            await pilot.press("s")
            assert started.wait(1)
            if retire == "cover":
                await pilot.press("question_mark")
            else:
                await pilot.press("q")
                app._open_dedupe(library=library)
            await pilot.pause()
            current = app.screen
            assert current is not old
            release.set()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert app.screen is current
            # Cover suppresses delivery; close additionally cancels the worker.
            assert cancelled == [retire == "close"]
            assert library.count() == 3
            if retire == "close":
                assert isinstance(current, DedupeScreen)
                assert current.query_one("#dedupe-table", DataTable).row_count == 3
    finally:
        release.set()
