# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""A17: sysex-library dedupe (duplicate groups, keep-best/merge/discard)."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from textual.widgets import DataTable, Footer

from tg500 import dumps, syxdb
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.library_dedupe import (
    DedupeModal,
    dedupe,
    discard,
    duplicate_groups,
    keep_best,
    merge,
)


def _voice(name: str) -> bytes:
    """An invented 206-byte voice; only the name bytes differ."""
    data = bytearray((index * 7 + 3) & 0x7F for index in range(206))
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def _lib_with_duplicate(td: str) -> syxdb.SyxLibrary:
    lib = syxdb.SyxLibrary(str(Path(td) / "lib.db"))
    base = _voice("Alpha")
    # same sound, two different (invented) names -> one duplicate group
    lib.insert_record(base, kind=dumps.VOICE, name="Alpha", rating=3)
    renamed = (
        base[: dumps.NAME_OFFSET]
        + dumps.encode_name("Beta")
        + base[dumps.NAME_OFFSET + dumps.NAME_LENGTH :]
    )
    lib.insert_record(renamed, kind=dumps.VOICE, name="Beta", rating=1)
    return lib


def test_duplicate_groups_and_dedupe_operations() -> None:
    with tempfile.TemporaryDirectory() as td:
        lib = _lib_with_duplicate(td)
        try:
            groups = duplicate_groups(lib)
            assert len(groups) == 1
            group = groups[0]
            assert group.best.name in ("Alpha", "Beta")
            assert len(group.others) == 1

            # keep-best + merge annotations; survivor keeps higher rating
            survivor_id = group.best.id
            assert keep_best(lib, group) == 1
            assert lib.duplicate_groups() == []
            survivor = lib.get(survivor_id)
            assert survivor is not None and survivor.rating == 3

            # merge: discard one row folding annotations into a survivor
            lib.insert_record(_voice("Gamma"), kind=dumps.VOICE, name="Gamma")
            lib.insert_record(
                _voice("Gamma"),
                kind=dumps.VOICE,
                name="Delta",
                rating=5,
            )
            g2 = lib.duplicate_groups()[0]
            other_id = g2.others[0].id
            merge(lib, other_id, g2.best.id)
            winner = lib.get(g2.best.id)
            assert winner is not None and winner.rating == 5
            assert all(r.id != other_id for r in lib.list_records())

            # discard: no merge
            lib.insert_record(_voice("Eps"), kind=dumps.VOICE, name="Eps")
            lib.insert_record(_voice("Eps"), kind=dumps.VOICE, name="Zeta")
            g3 = lib.duplicate_groups()[0]
            victim = g3.others[0].id
            discard(lib, victim)
            assert all(r.id != victim for r in lib.list_records(inactive=True))

            # one-shot dedupe == CLI db-dedupe
            lib.insert_record(_voice("Eta"), kind=dumps.VOICE, name="Eta")
            lib.insert_record(_voice("Eta"), kind=dumps.VOICE, name="Theta")
            assert dedupe(lib) >= 1
            assert lib.duplicate_groups() == []
        finally:
            lib.close()


@pytest.mark.asyncio
async def test_dedupe_modal_lists_duplicate_groups() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        with tempfile.TemporaryDirectory() as td:
            lib = _lib_with_duplicate(td)
            try:
                app._open_dedupe(library=lib)
                await pilot.pause()
                screen = app.screen
                assert isinstance(screen, DedupeModal)
                table = screen.query_one("#dedupe-table", DataTable)
                assert table.row_count == 2  # best + one duplicate
                # no native Textual Footer; shared Legend instead
                assert not list(screen.query(Footer))
                # demo device: no MIDI port opened, nothing sent
            finally:
                lib.close()


@pytest.mark.asyncio
async def test_dedupe_key_opens_modal(monkeypatch: pytest.MonkeyPatch) -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        with tempfile.TemporaryDirectory() as td:
            lib = _lib_with_duplicate(td)
            monkeypatch.setattr(syxdb, "SyxLibrary", lambda *a, **k: lib)
            try:
                await pilot.press("D")
                await pilot.pause()
                assert isinstance(app.screen, DedupeModal)
            finally:
                # Windows refuses to remove the temp directory while SQLite
                # still holds lib.db open; Linux only hid the leak.
                lib.close()


@pytest.mark.asyncio
async def test_dedupe_keeps_the_favourited_duplicate_as_survivor() -> None:
    """The duplicate connection is favourite-aware: equal ratings, fav wins."""
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        with tempfile.TemporaryDirectory() as td:
            lib = syxdb.SyxLibrary(str(Path(td) / "lib.db"))
            try:
                base = _voice("Alpha")
                lib.insert_record(
                    base,
                    kind=dumps.VOICE,
                    name="Alpha",
                    rating=3,
                    favourite=True,
                )
                renamed = (
                    base[: dumps.NAME_OFFSET]
                    + dumps.encode_name("Beta")
                    + base[dumps.NAME_OFFSET + dumps.NAME_LENGTH :]
                )
                lib.insert_record(renamed, kind=dumps.VOICE, name="Beta", rating=3)
                group = lib.duplicate_groups()[0]
                assert group.best.favourite is True
                assert group.best.name == "Alpha"

                app._open_dedupe(library=lib)
                await pilot.pause()
                screen = app.screen
                assert isinstance(screen, DedupeModal)
                best_row = next(row for row in screen._rows if row.is_best)
                assert best_row.record.favourite is True
                table = screen.query_one("#dedupe-table", DataTable)
                assert "♥" in str(table.get_row_at(0))
            finally:
                lib.close()


@pytest.mark.asyncio
async def test_keep_best_action_discards_with_confirmation() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        with tempfile.TemporaryDirectory() as td:
            lib = _lib_with_duplicate(td)
            try:
                app._open_dedupe(library=lib)
                await pilot.pause()
                await pilot.press("k")
                await pilot.pause()
                await pilot.press("y")  # danger confirmation
                await pilot.pause()
                assert lib.duplicate_groups() == []
            finally:
                lib.close()


@pytest.mark.asyncio
async def test_discard_action_discards_one_row_with_confirmation() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        with tempfile.TemporaryDirectory() as td:
            lib = _lib_with_duplicate(td)
            try:
                app._open_dedupe(library=lib)
                await pilot.pause()
                before = lib.count(inactive=True)
                await pilot.press("d")
                await pilot.pause()
                await pilot.press("y")
                await pilot.pause()
                assert lib.count(inactive=True) == before - 1
            finally:
                lib.close()
