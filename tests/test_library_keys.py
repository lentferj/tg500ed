# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The sysex-library window's load/import keys reach their adapters.

The library is the shared ``vinsynlib`` screen; these tests drive its real
keys through the application's wiring, so "the window has no load/import"
cannot regress into a screen whose seams are built but unreachable.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import DataTable, Static

from tg500 import dumps
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from vinsynlib.ui.library import LibraryScreen


def _voice(name: str) -> bytes:
    data = bytearray((index * 7 + 3) & 0x7F for index in range(206))
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def _status(screen: LibraryScreen) -> str:
    return str(screen.query_one("#library-status", Static).content)


@pytest.mark.asyncio
async def test_library_send_key_reaches_the_sender(tmp_path: Path) -> None:
    app = Tg500edApp(
        device=DemoDevice(),
        demo=True,
        library_path=str(tmp_path / "library.db"),
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        screen._library.insert_record(_voice("Alpha"), kind=dumps.VOICE, name="Alpha")
        screen._refill_keeping_place()
        await pilot.pause()
        screen.query_one("#library-table", DataTable).focus()

        await pilot.press("i")
        await pilot.pause()

        # The demo app has no port, so the sender refuses by name. The point
        # is that the key reached the adapter instead of being swallowed.
        assert "send:" in _status(screen)
        assert "MIDI" in _status(screen)


@pytest.mark.asyncio
async def test_library_preview_key_reaches_the_previewer(tmp_path: Path) -> None:
    app = Tg500edApp(
        device=DemoDevice(),
        demo=True,
        library_path=str(tmp_path / "library.db"),
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        screen._library.insert_record(_voice("Alpha"), kind=dumps.VOICE, name="Alpha")
        screen._refill_keeping_place()
        await pilot.pause()
        screen.query_one("#library-table", DataTable).focus()

        await pilot.press("l")
        await pilot.pause()

        assert "preview:" in _status(screen)
        assert "gate" in _status(screen) or "MIDI" in _status(screen)
