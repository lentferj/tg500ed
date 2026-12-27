"""Hidden filtering must use the shared walk and the TG500 name-only mask."""

import pytest
from textual.app import App
from textual.widgets import Static

from tg500 import dumps, syxdb
from tg500ed.syxdbui import Tg500LibraryScreen
from vinsynlib.syxdb import DuplicatePolicy
from vinsynlib.ui.library import LibraryScreen, SourceRow


def _voice(name: str, effect: int = 0) -> bytes:
    data = bytearray(206)
    data[1] = effect
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def test_hidden_methods_are_shared() -> None:
    for method in (
        "_visible_records",
        "action_cycle_view",
        "action_toggle_hide",
        "_drop_row",
        "_run_import",
    ):
        assert getattr(Tg500LibraryScreen, method) is getattr(LibraryScreen, method)


@pytest.mark.asyncio
async def test_dry_run_filters_hidden_without_suppressing_fx_variant() -> None:
    with syxdb.SyxLibrary(":memory:") as library:
        row_id = library.insert_record(_voice("Original"), kind="voice")
        library.hide(row_id)
        screen = Tg500LibraryScreen(library)
        app: App[None] = App()
        async with app.run_test() as pilot:
            await app.push_screen(screen)
            renamed = SourceRow("Renamed", _voice("Renamed"), "voice")
            variant = SourceRow("Effect", _voice("Effect", 3), "voice")
            kept, count, note = screen.filter_import_rows(
                [renamed, variant], DuplicatePolicy.DISCARD_FULL, apply=False
            )
            assert kept == [variant]
            assert count == 1
            assert note == " (1 already hidden)"
            screen._run_import([renamed], DuplicatePolicy.DISCARD_FULL, apply=False)
            await pilot.pause()
            status = str(screen.query_one("#library-status", Static).content)
            assert "already hidden" in status
            assert library.count(inactive=True) == 1
