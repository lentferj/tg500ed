# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""vinsynlib 0.7.0: the shared progress window says reading, then importing."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tg500 import dumps, messages, syxdb
from tg500ed import libraryingest
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.libraryingest import IngestSummary, import_path
from tg500ed.screens.library_ingest_progress import LibraryIngestProgressScreen
from tg500ed.syxdbui import Tg500LibraryScreen
from vinsynlib.syxdb import DuplicatePolicy
from vinsynlib.ui.ingest import IngestProgressScreen


def _write_voice(path: Path, name: str, fill: int) -> None:
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, bytes(data)))


async def _wait_until(pilot: Any, predicate: Callable[[], bool]) -> bool:
    for _ in range(300):
        if predicate():
            return True
        await pilot.pause()
    return predicate()


def test_the_window_is_the_shared_one() -> None:
    assert LibraryIngestProgressScreen is IngestProgressScreen


def test_reading_progress_ticks_per_file_before_the_commit(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write_voice(src / "a.syx", "Alpha", 0x11)
    _write_voice(src / "b.syx", "Beta", 0x22)
    calls: list[tuple[str, int, int, str]] = []
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        summary = import_path(
            src,
            library,
            reading_progress=lambda d, t, s: calls.append(("read", d, t, s)),
            progress=lambda d, t, s: calls.append(("store", d, t, s)),
        )
    assert summary.imported == 2
    assert calls == [
        ("read", 1, 2, "a.syx"),
        ("read", 2, 2, "b.syx"),
        ("store", 1, 2, "a.syx"),
        ("store", 2, 2, "b.syx"),
    ]


@pytest.mark.asyncio
async def test_the_library_window_shows_reading_then_importing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, int, int, str]] = []
    app = Tg500edApp(
        device=DemoDevice(), demo=True, library_path=str(tmp_path / "library.db")
    )

    def fake_import(path: Any, **kwargs: Any) -> IngestSummary:
        window = app.screen
        assert isinstance(window, IngestProgressScreen)
        seen.append((window.verb, window.done, window.total, window.current))
        kwargs["reading_progress"](1, 2, "a.syx")
        seen.append((window.verb, window.done, window.total, window.current))
        kwargs["progress"](2, 2, "b.syx")
        seen.append((window.verb, window.done, window.total, window.current))
        return IngestSummary(scanned=2, imported=0)

    monkeypatch.setattr(libraryingest, "import_path", fake_import)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        library_screen = app.screen
        assert isinstance(library_screen, Tg500LibraryScreen)
        library_screen._begin_ingest(str(tmp_path), DuplicatePolicy.DISCARD_SOUND)
        assert await _wait_until(pilot, lambda: len(seen) == 3)
        assert await _wait_until(pilot, lambda: app.screen is library_screen)
    assert seen == [
        ("reading", 0, 0, ""),
        ("reading", 1, 2, "a.syx"),
        ("importing", 2, 2, "b.syx"),
    ]
