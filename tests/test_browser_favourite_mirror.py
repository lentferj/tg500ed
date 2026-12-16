# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Favouriting in the main browser also marks the same record in the library."""

from __future__ import annotations

from pathlib import Path

import pytest

from tg500 import dumps, syxdb
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice


@pytest.mark.asyncio
async def test_favourite_is_copied_to_the_matching_library_row(tmp_path: Path) -> None:
    device = DemoDevice()
    voice = bytearray(device.voice)
    voice[dumps.NAME_SLICE] = dumps.encode_name("MirrorVc")
    device.voice = bytes(voice)
    path = str(tmp_path / "lib.db")
    library = syxdb.SyxLibrary(path)
    same = library.insert_record(bytes(voice), kind="voice")
    other = bytearray(voice)
    other[10] ^= 0x01  # a different sound
    unrelated = library.insert_record(bytes(other), kind="voice")
    library.close()

    app = Tg500edApp(
        device=device,
        demo=True,
        library_path=path,
        favorites_path=str(tmp_path / "favorites.db"),
    )
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.demo = False  # the demo device still answers record reads
        view = next(b for b in app.banks if b.key == "int1-voices")
        app.current_bank_index = app.banks.index(view)
        app._populate_slots()
        await pilot.pause()
        app.query_one("#slot-table").focus()
        await pilot.press("f")
        await pilot.pause()

    check = syxdb.SyxLibrary(path)
    try:
        assert check.get(same).favourite is True
        assert check.get(unrelated).favourite is False
    finally:
        check.close()
