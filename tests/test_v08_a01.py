"""Shared keys are configured even for direct TG500 screen constructors."""

import pytest
from textual.app import App
from textual.widgets import DataTable

from tg500 import dumps, syxdb
from tg500ed.screens.help import LIBRARY_HELP_SECTIONS
from tg500ed.syxdbui import Tg500LibraryScreen
from vinsynlib.ui.detail import RecordDetailScreen
from vinsynlib.ui.help import HelpModal
from vinsynlib.ui.library import LibraryScreen


def _voice(name: str) -> bytes:
    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


class _Host(App):
    def __init__(self, screen: Tg500LibraryScreen) -> None:
        super().__init__()
        self.library_screen = screen

    def on_mount(self) -> None:
        self.push_screen(self.library_screen)


@pytest.mark.asyncio
async def test_real_keys_use_configured_shared_actions() -> None:
    with syxdb.SyxLibrary(":memory:") as library:
        library.insert_record(_voice("Invented"), kind="voice")
        screen = Tg500LibraryScreen(library)
        app = _Host(screen)
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("T")
            assert screen._kind_filter == "voice"
            for kind in ("performance", "multi", "drum", "setup", None):
                await pilot.press("T")
                assert screen._kind_filter == kind
            await pilot.press("d")
            assert isinstance(app.screen, RecordDetailScreen)
            await pilot.press("escape", "question_mark")
            assert isinstance(app.screen, HelpModal)
            assert app.screen._sections is LIBRARY_HELP_SECTIONS
            await pilot.press("escape")
            assert app.screen is screen
            assert screen.query_one(f"#{screen.TABLE_ID}", DataTable).row_count == 1


def test_actions_really_are_inherited_and_local_clear_is_enabled() -> None:
    for action in ("detail", "help", "cycle_kind", "cursor_home", "cursor_end"):
        assert getattr(Tg500LibraryScreen, f"action_{action}") is getattr(
            LibraryScreen, f"action_{action}"
        )
    with syxdb.SyxLibrary(":memory:") as library:
        screen = Tg500LibraryScreen(library)
        assert screen.check_action("clear_library", ()) is True
        assert screen.check_action("backup_library", ()) is True
