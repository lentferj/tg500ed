# SPDX-License-Identifier: GPL-2.0-or-later
"""Adapter lifecycle, conservative refusal and shared execution checks."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from textual.app import App

from tg500 import dumps, similarity, syxdb, waveassets
from tg500ed import libraryassets
from tg500ed.screens import library_dedupe as adapters
from vinsynlib.ui.confirm import ConfirmScreen
from vinsynlib.ui.dedupe import DedupeScreen


@pytest.mark.parametrize("outcome", ["success", "error", "cancel", "progress_error"])
def test_worker_owned_store_closed_for_every_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    path = tmp_path / "assets.db"
    path.touch()
    calls = []
    store = SimpleNamespace(
        close=lambda: calls.append("close"),
        waveform_signature=lambda row_id, number: ("sample", "map", "pitch"),
    )
    monkeypatch.setattr(waveassets, "WaveAssetStore", lambda path: store)
    sentinel = object()

    def cancel():
        return outcome == "cancel"

    def scan(rows, *, resolve_user_wave, cancel, progress):
        assert rows == ("invented",)
        assert resolve_user_wave(SimpleNamespace(id=1), SimpleNamespace(number=7))
        assert cancel() is (outcome == "cancel")
        if outcome == "error":
            raise RuntimeError("invented scan error")
        progress(1, 1)
        return sentinel

    def progress(done, total):
        if outcome == "progress_error":
            raise RuntimeError("invented delivery error")

    monkeypatch.setattr(similarity, "find_similar", scan)
    provider = adapters.make_similar_provider(path)
    if outcome in ("error", "progress_error"):
        with pytest.raises(RuntimeError, match="invented"):
            provider(("invented",), cancel, progress)
    else:
        assert provider(("invented",), cancel, progress) is sentinel
    assert calls == ["close"]


def test_progress_is_throttled_at_hundreds_and_final(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def scan(rows, *, resolve_user_wave, cancel, progress):
        for done in range(1, 254):
            progress(done, 253)
        return "report"

    monkeypatch.setattr(similarity, "find_similar", scan)
    updates = []
    provider = adapters.make_similar_provider(None)
    assert provider((), lambda: False, lambda *args: updates.append(args)) == "report"
    assert updates == [(100, 253), (200, 253), (253, 253)]


@pytest.mark.parametrize("kind", ["directory", "schema", "dangling"])
def test_existing_uncheckable_sidecars_are_not_absence(
    tmp_path: Path, kind: str
) -> None:
    library = tmp_path / "library.db"
    path = Path(libraryassets.asset_path_for(str(library)))
    if kind == "directory":
        path.mkdir()
    elif kind == "schema":
        with sqlite3.connect(path) as connection:
            connection.execute("CREATE TABLE unrelated(value INTEGER)")
    else:
        path.symlink_to(tmp_path / "missing-target")
    guard = adapters.make_asset_guard(library)
    assert guard(SimpleNamespace(id=1)) is not None


def test_none_or_memory_path_does_not_consult_default_sidecar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*args, **kwargs):
        pytest.fail("memory guard must not read the app-default sidecar")

    monkeypatch.setattr(libraryassets, "asset_path_for", forbidden)
    for path in (None, ":memory:"):
        assert adapters.make_asset_guard(path)(SimpleNamespace(id=1)) is None


def test_matching_injected_store_is_live_and_not_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = tmp_path / "library.db"
    state = {"linked": False}
    calls = []

    def has_link(ident):
        calls.append(ident)
        return state["linked"]

    store = SimpleNamespace(
        path=libraryassets.asset_path_for(str(library)),
        has_link=has_link,
        close=lambda: pytest.fail("injected store is caller-owned"),
    )
    guard = adapters.make_asset_guard(
        library, asset_store=cast(waveassets.WaveAssetStore, store)
    )
    assert guard(SimpleNamespace(id=9)) is None
    state["linked"] = True
    assert guard(SimpleNamespace(id=9)) is not None
    assert calls == [9, 9]


@pytest.mark.asyncio
@pytest.mark.parametrize("linked_member", ["first_other", "last_other"])
async def test_shared_guard_blocks_whole_group_after_confirmation_opens(
    tmp_path: Path, linked_member: str
) -> None:
    library_path = tmp_path / "library.db"
    library = syxdb.SyxLibrary(str(library_path))
    try:
        for index, name in enumerate(("First", "Second", "Third")):
            data = bytearray((offset * 7 + 3) & 0x7F for offset in range(206))
            data[dumps.NAME_SLICE] = dumps.encode_name(name)
            library.insert_record(
                bytes(data), kind="voice", name=name, rating=5 - index
            )
        group = library.duplicate_groups()[0]
        victim = group.others[0 if linked_member == "first_other" else -1]
        before = {row.id for row in library.list_records()}
        screen = DedupeScreen(
            library,
            discard_guard=adapters.make_asset_guard(library_path),
            auto_preview=False,
        )
        app: App[None] = App()
        async with app.run_test() as pilot:
            app.push_screen(screen)
            await pilot.pause()
            await pilot.press("k")
            await pilot.pause()
            assert isinstance(app.screen, ConfirmScreen)
            path = Path(libraryassets.asset_path_for(str(library_path)))
            with sqlite3.connect(path) as connection:
                connection.execute("CREATE TABLE record_wave_set(record_id INTEGER)")
                connection.execute(
                    "INSERT INTO record_wave_set VALUES (?)", (victim.id,)
                )
            await pilot.click("#confirm-yes")
            await pilot.pause()
            assert {row.id for row in library.list_records()} == before
            assert "refused" in screen._status.lower()
            with sqlite3.connect(path) as connection:
                assert connection.execute(
                    "SELECT record_id FROM record_wave_set"
                ).fetchall() == [(victim.id,)]
    finally:
        library.close()
