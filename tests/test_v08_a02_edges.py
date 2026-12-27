"""BYPASS and compound hidden filters keep their independent meaning."""

import pytest
from textual.app import App

from tg500 import dumps, syxdb
from tg500ed.syxdbui import Tg500LibraryScreen
from vinsynlib.syxdb import DuplicatePolicy
from vinsynlib.ui.library import SourceRow


def _voice(name: str) -> bytes:
    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


@pytest.mark.asyncio
async def test_bypass_inserts_hidden_twin_and_restore_keeps_metadata() -> None:
    with syxdb.SyxLibrary(":memory:") as library:
        row_id = library.insert_record(
            _voice("Hidden"), kind="voice", rating=4, note="invented", tags="warm"
        )
        library.hide(row_id)
        screen = Tg500LibraryScreen(library)
        app: App[None] = App()
        async with app.run_test() as pilot:
            await app.push_screen(screen)
            await pilot.press("v", "v", "v", "T")
            assert [row.id for row in screen.current_rows()] == [row_id]
            await pilot.press("H")
            row = library.get(row_id)
            assert row is not None
            assert row.active and row.note == "invented" and row.rating == 4
            library.hide(row_id)
            screen._run_import(
                [SourceRow("Renamed", _voice("Renamed"), "voice")],
                DuplicatePolicy.BYPASS,
            )
            await pilot.pause()
            assert library.count(inactive=True) == 2
