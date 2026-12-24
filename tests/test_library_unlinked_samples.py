# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Voices that need sample RAM: reversed ones link, unlinked ones say so."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_library_asset_linking import (
    _capturable_source,
    _insert,
    _make_app,
    _marker,
    _voice_payload,
)
from textual.widgets import Static

from tg500 import dumps, syxdb, waveassets
from tg500ed import libraryassets
from tg500ed.syxdbui import Tg500LibraryScreen

REVERSE = 0x04


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


def _reversed_payload(number: int) -> bytes:
    payload = bytearray(_voice_payload(number))
    payload[119] |= REVERSE  # user bank 3 plus the reverse switch: byte 7
    return bytes(payload)


def _status(screen) -> str:
    return str(screen.query_one("#library-status", Static).render())


def _detail(screen) -> str:
    return str(screen.query_one("#library-detail", Static).render())


def test_a_reversed_user_wave_voice_is_linked_like_any_other(tmp_path: Path) -> None:
    source = _capturable_source(tmp_path)
    library = syxdb.SyxLibrary(str(tmp_path / "lib.db"))
    plain = library.insert_record(
        _voice_payload(0), kind=dumps.VOICE, source_path=str(source)
    )
    rev = library.insert_record(
        _reversed_payload(1), kind=dumps.VOICE, source_path=str(source)
    )
    assert library.get(rev).record[119] == 7
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        assert libraryassets.capture_and_link(store, library, str(source)) == 2
        for record_id in (plain, rev):
            row = library.get(record_id)
            assert libraryassets.asset_marker(store, row) == "(s)"
        assert store.set_for_record(rev) is not None
    library.close()


def test_the_marker_tells_unlinked_from_not_needed(tmp_path: Path) -> None:
    library = syxdb.SyxLibrary(str(tmp_path / "lib.db"))
    user = library.insert_record(_voice_payload(0), kind=dumps.VOICE)
    reversed_user = library.insert_record(_reversed_payload(0), kind=dumps.VOICE)
    preset = bytearray(_voice_payload(0))
    preset[119] = 0
    preset_id = library.insert_record(bytes(preset), kind=dumps.VOICE)
    reversed_preset = bytearray(preset)
    reversed_preset[119] = REVERSE
    reversed_preset_id = library.insert_record(bytes(reversed_preset), kind=dumps.VOICE)
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        marks = {
            name: libraryassets.asset_marker(store, library.get(record_id))
            for name, record_id in (
                ("user", user),
                ("reversed user", reversed_user),
                ("preset", preset_id),
                ("reversed preset", reversed_preset_id),
            )
        }
    library.close()
    assert marks == {
        "user": "(s!)",
        "reversed user": "(s!)",
        "preset": "",
        "reversed preset": "",
    }


@pytest.mark.asyncio
async def test_a_failed_capture_is_announced_and_explained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _capturable_source(tmp_path)

    def broken(self, *_args, **_kwargs):
        raise waveassets.WaveAssetError("sample 22 has an impossible key range 60..59")

    monkeypatch.setattr(waveassets.WaveAssetStore, "capture_source", broken)
    app = _make_app(tmp_path)
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, Tg500LibraryScreen)
        record_id = _insert(screen, source, 0)
        screen._refill_keeping_place()
        await pilot.pause()

        assert _marker(screen, record_id) == "(s!)"
        assert "samples not captured for set.G01" in _status(screen)
        assert "(s!)" in _status(screen)
        assert "impossible key range" in screen._asset_failures[str(source)]

        # the row's detail line says why
        assert "needs sample RAM, none linked" in _detail(screen)
        assert "impossible key range" in _detail(screen)

        # ... and so does A, which used to say only "no sample assets linked"
        await pilot.press("A")
        await pilot.pause()
        assert "impossible key range" in _status(screen)

        # once per file: another refill does not repeat the announcement
        screen._say("something else")
        screen._refill_keeping_place()
        await pilot.pause()
        assert _status(screen) == "something else"


@pytest.mark.asyncio
async def test_without_a_failure_the_detail_still_names_the_gap(
    tmp_path: Path,
) -> None:
    app = _make_app(tmp_path)
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        record_id = screen._library.insert_record(
            _voice_payload(0), kind=dumps.VOICE
        )  # no source file at all
        screen._refill_keeping_place()
        await pilot.pause()
        assert _marker(screen, record_id) == "(s!)"
        assert "no source file" in _detail(screen)
        await pilot.press("A")
        await pilot.pause()
        assert "plays a user-RAM wave but no samples are linked" in _status(screen)


@pytest.mark.asyncio
async def test_a_successful_capture_clears_the_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _capturable_source(tmp_path)
    app = _make_app(tmp_path)
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        screen._asset_failures[str(source)] = "stale failure"
        record_id = _insert(screen, source, 0)
        screen._refill_keeping_place()
        await pilot.pause()
        assert _marker(screen, record_id) == "(s)"
        assert str(source) not in screen._asset_failures
