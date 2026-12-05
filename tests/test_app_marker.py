"""The marker column distinguishes favourites and printed/live disagreements."""

from __future__ import annotations

import pytest
from textual.coordinate import Coordinate
from textual.widgets import DataTable

from tg500ed.app import Tg500edApp


class FakeCatalog:
    def __init__(self, names: dict[tuple[str, int], str]) -> None:
        self._names = names

    def name(self, bank_id: str, number: int) -> str:
        return self._names.get((bank_id, number), "")


def _use_catalog(app: Tg500edApp, names: dict[tuple[str, int], str]) -> None:
    app._catalog = FakeCatalog(names)  # type: ignore[assignment]


@pytest.mark.asyncio
async def test_marker_shows_a_printed_live_disagreement() -> None:
    app = Tg500edApp(demo=True, favorites_path=":memory:")
    async with app.run_test() as pilot:
        await pilot.pause()
        bank = app.banks[0]
        _use_catalog(app, {(app._favourite_bank_id(bank), 0): "Printed Voice 1"})
        app._populate_slots()
        table = app.query_one("#slot-table", DataTable)
        assert table.get_cell_at(Coordinate(0, 1)) == "≠"


@pytest.mark.asyncio
async def test_marker_is_quiet_when_names_agree() -> None:
    app = Tg500edApp(demo=True, favorites_path=":memory:")
    async with app.run_test() as pilot:
        await pilot.pause()
        bank = app.banks[0]
        _use_catalog(app, {(app._favourite_bank_id(bank), 0): "Demo Voice 1"})
        app._populate_slots()
        table = app.query_one("#slot-table", DataTable)
        assert table.get_cell_at(Coordinate(0, 1)) == ""


@pytest.mark.asyncio
async def test_favourite_and_disagreement_combine() -> None:
    app = Tg500edApp(demo=True, favorites_path=":memory:")
    async with app.run_test() as pilot:
        await pilot.pause()
        bank = app.banks[0]
        _use_catalog(app, {(app._favourite_bank_id(bank), 0): "Printed Voice 1"})
        bank_id = app._favourite_bank_id(bank)
        app.favourites.toggle(bank_id, 0, name=bank.slots[0].name)
        app._populate_slots()
        table = app.query_one("#slot-table", DataTable)
        assert table.get_cell_at(Coordinate(0, 1)) == "♥≠"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("printed", "live"),
    [
        ("BA Syn 10", "BA Syn10"),
        ("BA SYN 10", "ba syn 10"),
        ("  BA Syn 10  ", "BA Syn 10"),
    ],
)
async def test_spacing_and_case_do_not_raise_the_marker(
    printed: str, live: str
) -> None:
    app = Tg500edApp(demo=True, favorites_path=":memory:")
    async with app.run_test() as pilot:
        await pilot.pause()
        bank = app.banks[0]
        _use_catalog(app, {(app._favourite_bank_id(bank), 0): printed})
        bank.slots[0].name = live
        app._populate_slots()
        table = app.query_one("#slot-table", DataTable)
        assert table.get_cell_at(Coordinate(0, 1)) == ""


@pytest.mark.asyncio
async def test_a_real_name_difference_still_raises_the_marker() -> None:
    app = Tg500edApp(demo=True, favorites_path=":memory:")
    async with app.run_test() as pilot:
        await pilot.pause()
        bank = app.banks[0]
        _use_catalog(app, {(app._favourite_bank_id(bank), 0): "BA Syn 10"})
        bank.slots[0].name = "BA Syn 12"
        app._populate_slots()
        table = app.query_one("#slot-table", DataTable)
        assert table.get_cell_at(Coordinate(0, 1)) == "≠"
