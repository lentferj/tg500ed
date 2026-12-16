# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Esc on the import Target bank steps back by import origin.

A sysex-library import (``I`` -> Sysex library) must not re-run its
source on Target-bank Esc: for a single library kind that auto-selects
and reopens Target bank forever.  A direct ``i`` send from the library
screen must land back on that same library screen.  File imports keep
stepping back to the mode chooser, then the file picker.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from textual.widgets import DataTable

sys.path.insert(0, str(Path(__file__).parent))
from test_app_import_write import _make_app, _memory_bridge

from tg500 import dumps, syxdb
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.file_picker import FilePickerScreen
from vinsynlib.ui.library import LibraryScreen
from vinsynlib.ui.modals import ChoiceScreen


def _payload(name: str, length: int = 206) -> bytes:
    data = bytearray(length)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


async def _wait_for_title(app: Tg500edApp, title: str) -> None:
    for _ in range(500):
        screen = app.screen
        if isinstance(screen, ChoiceScreen) and screen._title == title:
            return
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.01)


def _library_app(tmp_path: Path, kinds: tuple[str, ...]) -> Tg500edApp:
    lib_path = tmp_path / "library.db"
    lib = syxdb.SyxLibrary(str(lib_path))
    if "voice" in kinds:
        lib.insert_record(
            _payload("LibVoice"),
            kind="voice",
            name="LibVoice",
            source_kind="raw",
            source_path="voice.syx",
        )
    if "performance" in kinds:
        lib.insert_record(
            _payload("LibPerf", 256),
            kind="performance",
            name="LibPerf",
            source_kind="raw",
            source_path="perf.syx",
        )
    lib.close()
    return Tg500edApp(
        device=DemoDevice(),
        demo=True,
        library_path=str(lib_path),
    )


@pytest.mark.asyncio
async def test_single_kind_library_target_escape_returns_to_import_source(
    tmp_path: Path,
) -> None:
    app = _library_app(tmp_path, ("voice",))
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("I")
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Import source"
        await pilot.press("down", "enter")  # Sysex library (auto kind)
        await _wait_for_title(app, "Target bank")
        assert app._import_origin == "sysex_library"
        await pilot.press("escape")
        await pilot.pause()
        # No loop straight back into Target bank.
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Import source"
        assert app.screen._choices == ["File", "Sysex library"]
        await pilot.pause()
        assert app.screen._title == "Import source"
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is app.screen_stack[0]


@pytest.mark.asyncio
async def test_multiple_kind_library_target_escape_returns_to_import_source(
    tmp_path: Path,
) -> None:
    app = _library_app(tmp_path, ("voice", "performance"))
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("I")
        await pilot.pause()
        await pilot.press("down", "enter")  # Sysex library
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Library source"
        await pilot.press("enter")  # Voices
        await _wait_for_title(app, "Target bank")
        assert app._import_origin == "sysex_library"
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Import source"
        assert app.screen._choices == ["File", "Sysex library"]


@pytest.mark.asyncio
async def test_library_screen_send_target_escape_returns_to_library(
    tmp_path: Path,
) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        screen._library.insert_record(
            _payload("Alpha"), kind="voice", name="Alpha"
        )
        screen._library.insert_record(
            _payload("Beta"), kind="voice", name="Beta"
        )
        screen._refill_keeping_place()
        await pilot.pause()
        table = screen.query_one("#library-table", DataTable)
        table.focus()
        await pilot.press("down")
        await pilot.pause()
        cursor_before = table.cursor_row
        rows_before = [row.name for row in screen.current_rows()]

        await pilot.press("i")
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Target bank"
        assert app._import_origin == "library_screen"

        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is screen
        assert table.cursor_row == cursor_before
        assert [row.name for row in screen.current_rows()] == rows_before
        assert table.row_count == 2


@pytest.mark.asyncio
async def test_file_import_target_escape_still_goes_to_mode_then_picker(
    tmp_path: Path,
) -> None:
    path = tmp_path / "rec.bin"
    path.write_bytes(_payload("Gamma"))
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        assert app._import_origin == "file"
        await pilot.press("down", "down", "enter")  # Single / multiple
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Target bank"
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Import"
        assert app.screen._current == 2
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, FilePickerScreen)


@pytest.mark.asyncio
async def test_mode_and_kind_cancel_follow_the_same_origin() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        main = app.screen
        # Library-screen origin: mode/kind cancels open nothing new.
        app._import_origin = "library_screen"
        app._import_mode_chosen(None)
        await pilot.pause()
        assert app.screen is main
        app._sysex_library_kind_chosen(None)
        await pilot.pause()
        assert app.screen is main
        # Sysex-library origin: both return to the import-source choice.
        app._import_origin = "sysex_library"
        app._import_mode_chosen(None)
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Import source"
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is main
        app._sysex_library_kind_chosen(None)
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Import source"
