"""Caller overrides and input navigation are not lost to browser keys."""

import pytest
from textual.app import App
from textual.widgets import Input

from tg500 import syxdb
from tg500ed.syxdbui import Tg500LibraryScreen


def test_explicit_feature_options_win() -> None:
    with syxdb.SyxLibrary(":memory:") as library:
        screen = Tg500LibraryScreen(
            library, kind_cycle=(), detail_provider=None, help_sections=None
        )
        for action in ("cycle_kind", "detail", "help"):
            assert screen.check_action(action, ()) is False


@pytest.mark.asyncio
async def test_home_end_remain_input_keys() -> None:
    with syxdb.SyxLibrary(":memory:") as library:
        screen = Tg500LibraryScreen(library)
        app: App[None] = App()
        async with app.run_test() as pilot:
            await app.push_screen(screen)
            await pilot.press("slash")
            field = app.screen.query_one(Input)
            field.value = "invented"
            field.cursor_position = 3
            await pilot.press("home")
            assert field.cursor_position == 0
            await pilot.press("end")
            assert field.cursor_position == len(field.value)
