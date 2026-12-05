"""Browser state survives a restart: bank, slot, view and filters."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import DataTable

from tg500ed.app import VIEW_FAVS, Tg500edApp
from vinsynlib.ui.modals import RatingFilter


def _app(path: Path) -> Tg500edApp:
    return Tg500edApp(
        demo=True,
        config_path=str(path),
        favorites_path=":memory:",
    )


@pytest.mark.asyncio
async def test_view_and_filters_restore(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    app = _app(path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("v")
        await pilot.pause()
        assert app.view_mode == VIEW_FAVS
        app.rating_filter = RatingFilter(stars=4, at_least=True)
        app.category_filter = {"voice"}
        app._save_ui_state()

    restored = _app(path)
    async with restored.run_test() as pilot:
        await pilot.pause()
        assert restored.view_mode == VIEW_FAVS
        assert restored.rating_filter is not None
        assert restored.rating_filter.stars == 4
        assert restored.rating_filter.at_least is True
        assert restored.category_filter == {"voice"}


@pytest.mark.asyncio
async def test_bank_and_slot_cursor_restore(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    app = _app(path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.query_one("#bank-table", DataTable).move_cursor(row=2)
        await pilot.pause()
        app.query_one("#slot-table", DataTable).move_cursor(row=2)
        await pilot.pause()

    restored = _app(path)
    async with restored.run_test() as pilot:
        await pilot.pause()
        bank = restored.banks[restored.current_bank_index]
        assert bank.name == "Int1 performances"
        assert restored.query_one("#slot-table", DataTable).cursor_row == 2


@pytest.mark.asyncio
async def test_missing_or_bad_state_starts_clean(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        'ui_bank = ""\nui_slot = -3\nui_view = "nonsense"\nui_rating = 99\n',
        encoding="utf-8",
    )
    app = _app(path)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.view_mode == "all"
        assert app.rating_filter is None
        assert app.category_filter is None
        assert app.current_bank_index == 0
