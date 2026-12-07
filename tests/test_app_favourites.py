# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""A21: persistent favourites, ratings, tags, notes and filters.

The TUI stores these in the shared ``vinsynlib.favorites`` SQLite database,
keyed on bank + slot index.  ``f`` toggles, ``*``/``t``/``n`` edit annotations,
``v``/``F`` cycle the view and ``V`` filters by rating.  Demo apps use an
isolated in-memory database; no MIDI port is opened and names are invented.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import DataTable, Input, Static

from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from vinsynlib.ui.modals import RatingFilter, RatingFilterScreen
from vinsynlib.ui.prompt import PromptScreen


def _make_app(tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=DemoDevice(),
        demo=True,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=str(tmp_path / "favorites.db"),
    )


def _bank_id(app: Tg500edApp) -> str:
    return app._favourite_bank_id(app.banks[0])


def _focus_slots(app: Tg500edApp) -> DataTable:
    table = app.query_one("#slot-table", DataTable)
    table.focus()
    return table


def _detail(app: Tg500edApp) -> str:
    return str(app.query_one("#detail", Static).content)


@pytest.mark.asyncio
async def test_favourite_toggle_persists_across_apps(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        table = _focus_slots(app)
        await pilot.press("f")
        await pilot.pause()
        bank_id = _bank_id(app)
        assert app.favourites.get(bank_id, 0) is not None
        assert "♥" in str(table.get_row_at(0)[2])
        assert "Favourite: yes" in _detail(app)

    reopened = _make_app(tmp_path)
    async with reopened.run_test() as pilot:
        await pilot.pause()
        assert reopened.banks[0].slots[0].favourite is True
        assert "Favourite: yes" in _detail(reopened)
        assert "♥" in str(reopened.query_one("#slot-table", DataTable).get_row_at(0)[2])


@pytest.mark.asyncio
async def test_rating_prompt_submits_with_enter(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        _focus_slots(app)
        await pilot.press("asterisk")
        await pilot.pause()
        assert isinstance(app.screen, PromptScreen)
        app.screen.query_one(Input).value = "4"
        await pilot.press("enter")
        await pilot.pause()
        assert not isinstance(app.screen, PromptScreen)
        fav = app.favourites.get(_bank_id(app), 0)
        assert fav is not None
        assert fav.rating == 4
        assert "Rating: 4/5" in _detail(app)


@pytest.mark.asyncio
async def test_rating_outside_zero_to_five_is_rejected(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        _focus_slots(app)
        await pilot.press("asterisk")
        await pilot.pause()
        await pilot.pause()
        app.screen.query_one(Input).value = "9"
        await pilot.press("enter")
        await pilot.pause()
        assert app.favourites.get(_bank_id(app), 0) is None
        assert "0-5" in str(app.query_one("#status", Static).content)


@pytest.mark.asyncio
async def test_tags_and_note_persist(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        _focus_slots(app)
        await pilot.press("t")
        await pilot.pause()
        app.screen.query_one(Input).value = "bright, bass"
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("n")
        await pilot.pause()
        app.screen.query_one(Input).value = "evening set"
        await pilot.press("enter")
        await pilot.pause()

    reopened = _make_app(tmp_path)
    async with reopened.run_test() as pilot:
        await pilot.pause()
        fav = reopened.favourites.get(_bank_id(reopened), 0)
        assert fav is not None
        assert fav.tags == "bright, bass"
        assert fav.note == "evening set"
        assert "Tags: bright, bass" in _detail(reopened)
        assert "Note: evening set" in _detail(reopened)


@pytest.mark.asyncio
async def test_view_cycle_and_rating_filter(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        bank_id = _bank_id(app)
        app.favourites.set_rating(bank_id, 0, 5)
        app.favourites.set_rating(bank_id, 1, 2)
        table = app.query_one("#slot-table", DataTable)

        await pilot.press("v")
        await pilot.pause()
        await pilot.pause()
        assert app.view_mode == "favs"
        assert table.row_count == 2

        await pilot.press("v")
        await pilot.pause()
        await pilot.pause()
        assert app.view_mode == "kind-favs"
        assert table.row_count == 2

        await pilot.press("v")
        await pilot.pause()
        await pilot.pause()
        assert app.view_mode == "all"
        assert table.row_count == 4

        await pilot.press("V")
        await pilot.pause()
        await pilot.pause()
        assert isinstance(app.screen, RatingFilterScreen)
        app.screen.query_one("#rating-stars", Input).value = "4"
        await pilot.press("enter")
        await pilot.pause()
        assert app.rating_filter == RatingFilter(4, True)
        assert table.row_count == 1
        assert "Filter: ≥4" in _detail(app)


@pytest.mark.asyncio
async def test_duplicate_names_are_keyed_by_slot_index(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.banks[0].slots[1].name = app.banks[0].slots[0].name
        _focus_slots(app)
        await pilot.press("down")
        await pilot.pause()
        await pilot.press("f")
        await pilot.pause()
        bank_id = _bank_id(app)
        assert app.favourites.get(bank_id, 1) is not None
        assert app.favourites.get(bank_id, 0) is None


def test_demo_app_uses_an_isolated_memory_database() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        assert app.favourites.path == ":memory:"
    finally:
        app.favourites.close()


@pytest.mark.asyncio
async def test_favouriting_keeps_the_slot_cursor() -> None:
    app = Tg500edApp(demo=True, favorites_path=":memory:")
    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one("#slot-table", DataTable)
        table.focus()
        table.move_cursor(row=2)
        await pilot.pause()
        slot = app._filtered_slots()[2]
        await pilot.press("f")
        await pilot.pause()
        assert table.cursor_row == 2
        assert slot.favourite is True
        assert "♥" in str(table.get_row_at(2)[2])


@pytest.mark.asyncio
async def test_kind_view_collects_favourites_from_every_bank_of_the_kind(
    tmp_path: Path,
) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.favourites.toggle("int1-voices", 0, name="one")
        app.favourites.toggle("int1-voices", 1, name="two")
        app.favourites.toggle("int2-voices", 0, name="other voice bank")
        app.favourites.toggle("int1-performances", 0, name="not a voice")
        table = app.query_one("#slot-table", DataTable)
        await pilot.press("v")
        await pilot.pause()
        assert app.view_mode == "favs"
        assert table.row_count == 2
        await pilot.press("v")
        await pilot.pause()
        assert app.view_mode == "kind-favs"
        assert app._view_label() == "favourites in all voice banks"
        # Both voice banks, not the performance bank.
        assert table.row_count == 3
        ids = [str(table.get_row_at(row)[0]) for row in range(table.row_count)]
        assert ids == ["I1-00", "I1-01", "I2-00"]
