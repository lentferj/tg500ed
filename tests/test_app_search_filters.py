# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""A22: search fields and filters.

Search is a case-insensitive substring over printed name, live name, favourite
tags and favourite note (simple substring is always the fallback). Field
toggles restrict what is matched. ``V`` rating filter and ``C`` category
(bank-kind) filter combine with search and the favourites view.  ``S`` opens
the shared ``SearchScreen``.  No MIDI port is opened; names are invented.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import Checkbox, Input, Static

from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from vinsynlib.ui.modals import CategoryScreen, RatingFilter, SearchScreen


def _make_app(tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=DemoDevice(),
        demo=True,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=str(tmp_path / "favorites.db"),
    )


def _names(app: Tg500edApp) -> list[str]:
    return [slot.name for slot in app._filtered_slots()]


@pytest.mark.asyncio
async def test_search_matches_printed_and_live_name(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        slots = app.banks[0].slots
        slots[0].name = "LiveZenith"
        slots[0].printed = "PrintedVelvet"
        slots[1].name = "Something Else"

        app.search_query = "livezen"
        assert _names(app) == ["LiveZenith"]

        app.search_query = "printedvelvet"
        assert _names(app) == ["LiveZenith"]

        app.search_query = "something"
        assert _names(app) == ["Something Else"]


@pytest.mark.asyncio
async def test_search_matches_favourite_tags_and_note(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        bank_id = app._favourite_bank_id(app.banks[0])
        app.favourites.set_tags(bank_id, 0, "bright, bass")
        app.favourites.set_note(bank_id, 1, "evening set lead")

        app.search_query = "bass"
        assert app._filtered_slots()[0].name == app.banks[0].slots[0].name

        app.search_query = "evening"
        got = app._filtered_slots()
        assert len(got) == 1
        assert got[0] is app.banks[0].slots[1]

        # nothing matching
        app.search_query = "zzz-no-such"
        assert app._filtered_slots() == []


@pytest.mark.asyncio
async def test_search_field_toggles_restrict_matching(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        bank_id = app._favourite_bank_id(app.banks[0])
        app.favourites.set_tags(bank_id, 0, "needleword")

        # tag search works when 'tags' field is on
        app.search_query = "needleword"
        assert len(app._filtered_slots()) == 1

        # turning off tags means a needle only in tags no longer matches
        app.search_fields["tags"] = False
        assert app._filtered_slots() == []

        # restore tags, then turn off live + printed + note:
        # a needle only in a tag still matches...
        app.search_fields["tags"] = True
        app.search_fields["live"] = False
        app.search_fields["printed"] = False
        app.search_fields["note"] = False
        app.search_query = "needleword"
        assert len(app._filtered_slots()) == 1
        # ...but a needle only in the slot name no longer does
        app.search_query = app.banks[0].slots[1].name.lower()
        assert app._filtered_slots() == []


@pytest.mark.asyncio
async def test_simple_substring_is_the_fallback(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        name = app.banks[0].slots[0].name
        app.search_query = name[1:4].lower()  # inner substring
        assert name in _names(app)


@pytest.mark.asyncio
async def test_ctrl_f_opens_search_screen_and_applies_fields(
    tmp_path: Path,
) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("ctrl+f")
        await pilot.pause()
        assert isinstance(app.screen, SearchScreen)
        app.screen.query_one("#search-needle", Input).value = "Demo"
        # Turn one field off to prove the checkboxes are applied, not ignored.
        app.screen.query_one("#search-tags", Checkbox).value = False
        await pilot.press("enter")
        await pilot.pause()
        assert not isinstance(app.screen, SearchScreen)
        assert app.search_query == "Demo"
        assert app.search_fields["printed"] is True
        assert app.search_fields["live"] is True
        assert app.search_fields["tags"] is False
        assert app.search_fields["note"] is True
        assert _names(app)


@pytest.mark.asyncio
async def test_inline_search_keeps_simple_substring(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        inp = app.query_one("#search", Input)
        inp.value = "Voice 1"
        app.search_query = "Voice 1"
        app._populate_slots()
        assert _names(app)


@pytest.mark.asyncio
async def test_category_filter_restricts_kind_and_banks(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        kinds = {b.kind for b in app.banks}
        assert len(kinds) > 1

        app.category_filter = {"voice"}
        app._populate_banks()
        app._populate_slots()
        visible_kinds = {b.kind for b in app._visible_banks()}
        assert visible_kinds == {"voice"}

        # current bank (index 0, a voice bank in demo) still yields slots
        assert app.banks[app.current_bank_index].kind == "voice"

        # choosing a kind that excludes the current bank moves to the first
        # visible bank instead of leaving the slot pane blank.
        app.category_filter = {"setup"}
        app.current_bank_index = 0  # a voice bank, now hidden
        await pilot.pause()  # let any pending events process
        slots = app._filtered_slots()
        assert app.banks[app.current_bank_index].kind == "setup"
        assert slots == app.banks[app.current_bank_index].slots
        app._update_detail()
        detail = str(app.query_one("#detail", Static).content)
        assert "Category: setup" in detail


@pytest.mark.asyncio
async def test_C_opens_category_screen_and_applies(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("C")
        await pilot.pause()
        assert isinstance(app.screen, CategoryScreen)
        app.screen.action_toggle_item()  # toggle first listed kind on
        await pilot.press("enter")
        await pilot.pause()
        await pilot.pause()  # extra pause for screen transition
        assert app.category_filter  # non-empty after applying
        app.category_filter = None
        await pilot.pause()  # let screen transition complete
        app._populate_banks()
        app._populate_slots()


@pytest.mark.asyncio
async def test_rating_filter_combines_with_search_and_category(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        bank_id = app._favourite_bank_id(app.banks[0])
        app.favourites.set_rating(bank_id, 0, 5)
        app.favourites.set_rating(bank_id, 1, 1)

        app.rating_filter = RatingFilter(stars=4, at_least=True)
        assert [s is app.banks[0].slots[0] for s in app._filtered_slots()] == [True]

        app.search_query = app.banks[0].slots[0].name.lower()
        assert len(app._filtered_slots()) == 1

        app.search_query = app.banks[0].slots[1].name.lower()
        assert app._filtered_slots() == []  # name matches but rating filtered out

        app.category_filter = {"voice"}
        app.search_query = ""
        assert len(app._filtered_slots()) == 1

        app.category_filter = {"setup"}
        assert app._filtered_slots() == []


def test_no_real_names_in_demo() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        for bank in app.banks:
            for slot in bank.slots:
                assert slot.name.startswith("Demo")
    finally:
        app.favourites.close()
