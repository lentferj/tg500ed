# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Library window: kind filter in the title, and ``w`` via the busy popup."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import DataTable, Static

from tg500 import dumps, syxdb
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice


def _app(tmp_path: Path, *, voices: int = 1) -> Tg500edApp:
    path = str(tmp_path / "library.db")
    library = syxdb.SyxLibrary(path)
    for index in range(voices):
        voice = bytearray(DemoDevice().voice)
        voice[dumps.NAME_SLICE] = dumps.encode_name(f"KindVc{index}")
        library.insert_record(bytes(voice), kind="voice")
    library.close()
    return Tg500edApp(device=DemoDevice(), demo=True, library_path=path)


def _title(screen) -> str:
    return str(screen.query_one("#library-title", Static).render())


@pytest.mark.asyncio
async def test_kind_filter_shows_in_the_title(tmp_path: Path) -> None:
    app = _app(tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert "kind" not in _title(screen)
        await pilot.press("T")
        await pilot.pause()
        assert "kind voice" in _title(screen)


@pytest.mark.asyncio
async def test_empty_kind_filter_does_not_claim_an_empty_library(
    tmp_path: Path,
) -> None:
    app = _app(tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        await pilot.press("T", "T")  # voice -> next kind, which has no rows
        await pilot.pause()
        assert not screen._rows
        title = _title(screen).lower()
        assert "kind " in title
        assert "empty: i import" not in title
        assert "no " in title and " rows" in title


@pytest.mark.asyncio
async def test_w_arms_through_the_popup_helper_and_reports(tmp_path: Path) -> None:
    app = _app(tmp_path)
    calls: list[object] = []

    def fake(on_done=None) -> None:
        calls.append(on_done)
        if on_done is not None:
            on_done()

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.arm_write_with_popup = fake  # type: ignore[method-assign]
        app._open_library()
        await pilot.pause()
        await pilot.press("w")
        await pilot.pause()
        assert len(calls) == 1


@pytest.mark.asyncio
async def test_home_and_end_move_the_library_cursor(tmp_path: Path) -> None:
    app = _app(tmp_path, voices=3)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        table = app.screen.query_one("#library-table", DataTable)
        await pilot.press("end")
        await pilot.pause()
        assert table.cursor_row == table.row_count - 1
        await pilot.press("home")
        await pilot.pause()
        assert table.cursor_row == 0
