# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Hiding library records: the store, the import and the library browser."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import DataTable, Static

from tg500 import banks, dumps, messages, syxdb
from tg500ed import cli
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.libraryingest import import_path
from vinsynlib.syxdb import DuplicatePolicy
from vinsynlib.ui.library import CaptureItem


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The app's default config path is relative to the working directory.

    These tests press ``a``/``p``, which save the library's toggles, and the
    screen reads them back; run in a scratch directory so neither touches (or
    depends on) the developer's own ``config.toml``.
    """
    monkeypatch.chdir(tmp_path)


def _voice(name: str, fill: int = 0x11, **changes: int) -> bytes:
    """An invented voice; ``changes`` set single bytes by offset."""
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    for offset, value in changes.items():
        data[int(offset.removeprefix("b"))] = value
    return bytes(data)


def _syx(data: bytes, mn: int = 0) -> bytes:
    return messages.bulk_dump(0, dumps.FMT_VOICE, 0, mn, data)


def _library(path: Path) -> syxdb.SyxLibrary:
    return syxdb.SyxLibrary(str(path))


# --- the store ---------------------------------------------------------------


def test_hide_and_restore_keep_the_row_intact(tmp_path: Path) -> None:
    with _library(tmp_path / "lib.db") as library:
        record_id = library.insert_record(
            _voice("Keep"),
            kind=dumps.VOICE,
            rating=4,
            tags="warm",
            note="n",
            source_path="/x/a.g01",
            source_slot=7,
        )
        before = library.get(record_id)
        library.hide(record_id)
        assert library.list_records() == []
        assert library.count() == 0
        assert [row.id for row in library.list_hidden()] == [record_id]
        library.restore(record_id)
        assert library.list_hidden() == []
        after = library.get(record_id)
    assert after is not None and before is not None
    assert after.id == record_id
    assert (after.rating, after.tags, after.note) == (4, "warm", "n")
    assert (after.source_path, after.source_slot) == ("/x/a.g01", 7)
    assert after.active is True


def test_hiding_a_missing_row_is_refused(tmp_path: Path) -> None:
    with _library(tmp_path / "lib.db") as library, pytest.raises(KeyError):
        library.hide(999)


def test_hidden_sounds_match_exactly_but_ignore_the_name(tmp_path: Path) -> None:
    with _library(tmp_path / "lib.db") as library:
        hidden_id = library.insert_record(_voice("Alpha"), kind=dumps.VOICE)
        library.insert_record(_voice("Visible", 0x22), kind=dumps.VOICE)
        library.hide(hidden_id)
        index = library.hidden_sounds()
        assert len(index) == 1
        assert [r.id for r in index.find(_voice("Renamed"), dumps.VOICE)] == [hidden_id]
        # a changed parameter is another sound
        assert index.find(_voice("Alpha", b10=5), dumps.VOICE) == []
        # an effect setting is part of the sound for this test
        assert index.find(_voice("Alpha", b1=9), dumps.VOICE) == []
        # active rows are never in the index
        assert index.find(_voice("Visible", 0x22), dumps.VOICE) == []


# --- import ------------------------------------------------------------------


def test_reimport_of_a_hidden_sound_stays_hidden(tmp_path: Path) -> None:
    source = tmp_path / "again.syx"
    source.write_bytes(_syx(_voice("Alpha", 0x33)))
    with _library(tmp_path / "lib.db") as library:
        first = import_path(source, library)
        assert first.imported == 1
        (row,) = library.list_records()
        library.hide(row.id)
        second = import_path(source, library)
        assert (second.imported, second.skipped, second.hidden_skipped) == (0, 1, 1)
        assert library.list_records() == []
        assert [r.id for r in library.list_hidden()] == [row.id]


def test_reimport_under_another_name_is_still_skipped(tmp_path: Path) -> None:
    original = tmp_path / "a.syx"
    original.write_bytes(_syx(_voice("Alpha", 0x33)))
    renamed = tmp_path / "b.syx"
    renamed.write_bytes(_syx(_voice("Zulu", 0x33)))
    with _library(tmp_path / "lib.db") as library:
        import_path(original, library)
        (row,) = library.list_records()
        library.hide(row.id)
        summary = import_path(renamed, library)
        assert summary.hidden_skipped == 1
        assert library.count(inactive=True) == 1


def test_a_variant_of_a_hidden_sound_still_imports(tmp_path: Path) -> None:
    original = tmp_path / "a.syx"
    original.write_bytes(_syx(_voice("Alpha", 0x33)))
    variant = tmp_path / "b.syx"
    variant.write_bytes(_syx(_voice("Alpha", 0x33, b117=90)))
    with _library(tmp_path / "lib.db") as library:
        import_path(original, library)
        (row,) = library.list_records()
        library.hide(row.id)
        summary = import_path(variant, library)
        assert (summary.imported, summary.hidden_skipped) == (1, 0)
        assert len(library.list_records()) == 1


def test_a_hidden_sound_survives_the_keep_fx_variants_policy(
    tmp_path: Path,
) -> None:
    source = tmp_path / "again.syx"
    source.write_bytes(_syx(_voice("Alpha", 0x33)))
    with _library(tmp_path / "lib.db") as library:
        import_path(source, library)
        (row,) = library.list_records()
        library.hide(row.id)
        summary = import_path(source, library, policy=DuplicatePolicy.DISCARD_FULL)
        assert summary.hidden_skipped == 1


def test_bypass_ignores_hidden_rows(tmp_path: Path) -> None:
    source = tmp_path / "again.syx"
    source.write_bytes(_syx(_voice("Alpha", 0x33)))
    with _library(tmp_path / "lib.db") as library:
        import_path(source, library)
        (row,) = library.list_records()
        library.hide(row.id)
        summary = import_path(source, library, policy=DuplicatePolicy.BYPASS)
        assert (summary.imported, summary.hidden_skipped) == (1, 0)


def test_restore_makes_the_same_sound_a_normal_duplicate_again(
    tmp_path: Path,
) -> None:
    source = tmp_path / "again.syx"
    source.write_bytes(_syx(_voice("Alpha", 0x33)))
    with _library(tmp_path / "lib.db") as library:
        import_path(source, library)
        (row,) = library.list_records()
        library.hide(row.id)
        library.restore(row.id)
        summary = import_path(source, library)
        assert (summary.imported, summary.skipped, summary.hidden_skipped) == (0, 1, 0)
        assert [r.id for r in library.list_records()] == [row.id]


def test_hidden_state_survives_reopening_the_library(tmp_path: Path) -> None:
    source = tmp_path / "again.syx"
    source.write_bytes(_syx(_voice("Alpha", 0x33)))
    path = tmp_path / "lib.db"
    with _library(path) as library:
        import_path(source, library)
        (row,) = library.list_records()
        library.hide(row.id)
    with _library(path) as reopened:
        summary = import_path(source, reopened)
        assert summary.hidden_skipped == 1
        assert [r.id for r in reopened.list_hidden()] == [row.id]


# --- the library browser -----------------------------------------------------


def _app(tmp_path: Path, names: tuple[str, ...]) -> tuple[Tg500edApp, list[int]]:
    path = str(tmp_path / "library.db")
    library = syxdb.SyxLibrary(path)
    ids = [
        library.insert_record(_voice(name, 0x10 + i), kind=dumps.VOICE)
        for i, name in enumerate(names)
    ]
    library.close()
    return Tg500edApp(device=DemoDevice(), demo=True, library_path=path), ids


def _title(screen) -> str:
    return str(screen.query_one("#library-title", Static).render())


@pytest.mark.asyncio
async def test_H_hides_the_row_and_the_hidden_view_restores_it(tmp_path: Path) -> None:
    app, ids = _app(tmp_path, ("Aaa", "Bbb", "Ccc"))
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        table = screen.query_one("#library-table", DataTable)
        await pilot.press("down")  # Bbb
        await pilot.pause()
        await pilot.press("H")
        await pilot.pause()
        assert [r.id for r in screen._rows] == [ids[0], ids[2]]
        assert table.row_count == 2
        assert screen._rows[table.cursor_row].id == ids[2]
        assert [r.id for r in screen.library.list_hidden()] == [ids[1]]

        # v: all -> favs -> non-favs -> hidden
        await pilot.press("v", "v", "v")
        await pilot.pause()
        assert screen._view == "hidden"
        assert [r.id for r in screen._rows] == [ids[1]]
        assert "hidden" in _title(screen)

        await pilot.press("H")  # restores in the hidden view
        await pilot.pause()
        assert screen._rows == []
        assert screen.library.list_hidden() == []
        assert screen.library.get(ids[1]).active is True

        await pilot.press("v")  # hidden is last: the cycle wraps to all
        await pilot.pause()
        assert screen._view == "all"
        assert [r.id for r in screen._rows] == ids


@pytest.mark.asyncio
async def test_hidden_view_is_last_in_the_cycle(tmp_path: Path) -> None:
    app, _ids = _app(tmp_path, ("Aaa",))
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        seen = []
        for _ in range(5):
            await pilot.press("v")
            await pilot.pause()
            seen.append(screen._view)
        assert seen == ["favs", "non-favs", "hidden", "all", "favs"]


@pytest.mark.asyncio
async def test_empty_hidden_view_says_nothing_is_hidden(tmp_path: Path) -> None:
    app, _ids = _app(tmp_path, ("Aaa",))
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        await pilot.press("v", "v", "v")
        await pilot.pause()
        assert screen._rows == []
        assert "nothing is hidden" in _title(screen)
        detail = str(screen.query_one("#library-detail", Static).render())
        assert "Nothing is hidden" in detail
        await pilot.press("H")  # nothing selected: refused, no crash
        await pilot.pause()


@pytest.mark.asyncio
async def test_hiding_one_of_two_same_named_rows_renumbers_the_other(
    tmp_path: Path,
) -> None:
    app, ids = _app(tmp_path, ("Twin", "Twin", "Solo"))
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert screen._display[ids[0]] == "Twin #1"
        await pilot.press("H")  # hides the first Twin
        await pilot.pause()
        assert screen._display[ids[1]] == "Twin"
        assert [r.id for r in screen._rows] == [ids[1], ids[2]]


@pytest.mark.asyncio
async def test_hide_is_listed_next_to_erase_in_the_legend(tmp_path: Path) -> None:
    from tg500ed.syxdbui import LIBRARY_KEY_HINTS

    erase = LIBRARY_KEY_HINTS.index("E erase")
    assert LIBRARY_KEY_HINTS[erase + 1].startswith("H ")


@pytest.mark.asyncio
@pytest.mark.parametrize("twins", [False, True])
async def test_hiding_keeps_the_scroll_window_in_place(
    tmp_path: Path, twins: bool
) -> None:
    # Same-named rows rebuild the whole table (their #n suffixes change);
    # unique names take the one-row path.  Both must keep the window.
    names = tuple(f"Row{i // 2 if twins else i:02d}" for i in range(60))
    app, ids = _app(tmp_path, names)
    async with app.run_test(size=(120, 24)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        table = screen.query_one("#library-table", DataTable)
        for _ in range(30):
            await pilot.press("down")
        for _ in range(8):  # scroll back so the cursor is mid-window
            await pilot.press("up")
        await pilot.pause()
        before_scroll = table.scroll_y
        before_offset = table.cursor_row - before_scroll
        assert before_scroll > 0 and before_offset > 0
        await pilot.press("H")
        await pilot.pause()
        await pilot.pause()
        assert table.scroll_y == before_scroll
        assert table.cursor_row - table.scroll_y == before_offset
        assert screen._rows[table.cursor_row].id == ids[table.cursor_row + 1]


@pytest.mark.asyncio
async def test_D_in_the_library_opens_the_dedupe_screen(tmp_path: Path) -> None:
    from vinsynlib.ui.dedupe import DedupeScreen

    app, ids = _app(tmp_path, ("Aaa", "Bbb"))
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        library_screen = app.screen
        await pilot.press("D")
        await pilot.pause()
        dedupe = app.screen
        assert isinstance(dedupe, DedupeScreen)
        assert dedupe._library is library_screen.library
        assert dedupe._similar_kind == "voice"
        assert dedupe._discard_guard is not None
        await pilot.press("s")  # similar sounds is reachable from here
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert dedupe._mode == "similar"
        await pilot.press("escape", "escape")
        await pilot.pause()
        assert app.screen is library_screen
        assert [r.id for r in library_screen._rows] == ids


# --- capture and the main search box -----------------------------------------


async def _capture(pilot, app, *, downs: int = 0) -> None:
    from vinsynlib.ui.modals import ChoiceScreen

    await pilot.press("c")
    for _ in range(50):
        await pilot.pause()
        if isinstance(app.screen, ChoiceScreen):
            break
    assert isinstance(app.screen, ChoiceScreen)
    for _ in range(downs):
        await pilot.press("down")
        await pilot.pause()
    await pilot.press("enter")
    await pilot.pause()


class _StubCapture:
    """A capture source holding fixed voices, like a read bank."""

    failures: list[tuple[int, str]] = []  # noqa: RUF012 -- read-only channel

    def __init__(self, *voices: bytes) -> None:
        self._voices = voices

    def label(self) -> str:
        return "Stub bank"

    def items(self) -> list[CaptureItem]:
        return [
            CaptureItem(
                slot=index,
                name="Cap",
                record=data,
                kind=dumps.VOICE,
                favourite=False,
                rating=0,
                tags="",
                note="",
            )
            for index, data in enumerate(self._voices)
        ]


def _capture_app(tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=DemoDevice(), demo=True, library_path=str(tmp_path / "library.db")
    )


@pytest.mark.asyncio
async def test_capture_does_not_bring_a_hidden_sound_back(tmp_path: Path) -> None:
    app = _capture_app(tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        screen._capture_source = _StubCapture(_voice("Cap", 0x33))
        await _capture(pilot, app)
        (row,) = screen.library.list_records()
        screen.library.hide(row.id)
        screen._refill_keeping_place()

        await _capture(pilot, app)
        assert screen.library.list_records() == []
        assert [r.id for r in screen.library.list_hidden()] == [row.id]
        status = str(screen.query_one("#library-status", Static).render())
        assert "already hidden" in status

        # "Insert without checking" ignores hidden rows, like every other match
        await _capture(pilot, app, downs=1)
        assert len(screen.library.list_records()) == 1


@pytest.mark.asyncio
async def test_capture_stores_what_is_not_hidden_and_counts_the_rest(
    tmp_path: Path,
) -> None:
    app = _capture_app(tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        hidden_id = screen.library.insert_record(_voice("Hid", 0x55), kind=dumps.VOICE)
        screen.library.hide(hidden_id)
        screen._capture_source = _StubCapture(
            _voice("Hid", 0x55),  # the hidden sound, renamed on the unit
            _voice("New", 0x66),
            _voice("Hid", 0x55, b117=90),  # a variant of it
        )
        await _capture(pilot, app)
        names = sorted(r.name for r in screen.library.list_records())
        assert names == ["Hid", "New"]  # the variant and the new voice
        status = str(screen.query_one("#library-status", Static).render())
        assert "1 already hidden" in status
        assert [r.id for r in screen.library.list_hidden()] == [hidden_id]


class _FakeTransport:
    closed = False

    def close(self) -> None:
        self.closed = True


class _FakeDevice:
    """Just enough of the bridge for ``db-capture``."""

    def __init__(self) -> None:
        self.profile = banks.TG500
        self.device_number = 9
        self.transport = _FakeTransport()
        self.gate: object = None

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        width = dumps.FORMATS[fmt][1]
        assert width is not None
        data = bytearray(width)
        data[dumps.NAME_SLICE] = dumps.encode_name(f"Slot{mn:03d}")
        return dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))


def test_db_capture_refuses_a_hidden_sound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "_connect", lambda args: _FakeDevice())
    db = tmp_path / "lib.db"
    args = [
        "--port", "Fake", "--allow-write", "--yes",
        "db-capture", "int1-voices", "0", "--db", str(db),
    ]  # fmt: skip
    assert cli.main(args) == 0
    with syxdb.SyxLibrary(str(db)) as lib:
        (row,) = lib.list_records()
        lib.hide(row.id)
    capsys.readouterr()
    assert cli.main(args) == 0
    assert "not captured" in capsys.readouterr().out
    with syxdb.SyxLibrary(str(db)) as lib:
        assert lib.count(inactive=True) == 1
        assert [r.id for r in lib.list_hidden()] == [row.id]


@pytest.mark.asyncio
async def test_home_end_stay_with_the_search_box_while_it_has_focus() -> None:
    from textual.widgets import Input

    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause()
        slot = app.query_one("#slot-table", DataTable)
        slot.focus()
        await pilot.pause()
        for _ in range(3):
            await pilot.press("down")
        await pilot.press("slash")
        await pilot.pause()
        search = app.query_one("#search", Input)
        assert app.focused is search
        await pilot.press("a", "b", "c")
        row = slot.cursor_row
        await pilot.press("home")
        await pilot.pause()
        assert search.cursor_position == 0
        assert slot.cursor_row == row
        await pilot.press("end")
        await pilot.pause()
        assert search.cursor_position == len(search.value)
        assert slot.cursor_row == row
