# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under
# the terms of the GNU General Public License as published by the Free
# Software Foundation, either version 2 of the License, or (at your option)
# any later version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""The import file browser: rows, navigation and the answer.

Only the screen is exercised.  No file is opened, no unit is touched and
no MIDI is sent: every check runs against a temporary directory holding
a SysEx file, an unrelated text file and a subdirectory.

The checks pin what the app relies on: the table lists ``..``,
directories and every file (with the import extensions first), ``⏎`` on
a directory rebuilds the table without closing the screen, ``⏎`` on a
file answers its absolute path, cancelling answers ``None``, and a
directory that cannot be read at startup falls back to the home folder.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from rich.text import Text
from textual.app import App, ComposeResult
from textual.coordinate import Coordinate
from textual.widgets import DataTable, Label, Static

from tg500ed.screens.file_picker import (
    PRIORITY_SUFFIXES,
    FilePickerScreen,
    start_folder,
)


class _Host(App[None]):
    """An app to hold the modal screen, with no bindings of its own."""

    def compose(self) -> ComposeResult:
        yield Label("host")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A directory with a SysEx file, a text file and a subdirectory."""
    (tmp_path / "song.syx").write_bytes(b"\xf0\xf7")
    (tmp_path / "notes.txt").write_text("not a MIDI file", encoding="utf-8")
    sub = tmp_path / "Sub"
    sub.mkdir()
    (sub / "inner.mid").write_bytes(b"\x90\x40\x7f")
    return tmp_path


def _table(screen: FilePickerScreen) -> DataTable:
    """The screen's own table."""
    return screen.query_one(f"#{FilePickerScreen.TABLE_ID}", DataTable)


def _listing(screen: FilePickerScreen) -> list[str]:
    """Every row's name, top to bottom."""
    table = _table(screen)
    return [
        str(table.get_cell_at(Coordinate(row, 0))) for row in range(table.row_count)
    ]


def _folder_line(screen: FilePickerScreen) -> str:
    """What the header says the current directory is."""
    label = screen.query_one(f"#{FilePickerScreen.FOLDER_ID}", Static)
    return str(label.content)


def _status(screen: FilePickerScreen) -> str:
    """What the status line says, if anything."""
    label = screen.query_one(f"#{FilePickerScreen.STATUS_ID}", Static)
    return str(label.content)


def _hint(screen: FilePickerScreen) -> str:
    """What the hint line says."""
    return str(screen.query_one(".hint", Static).content)


async def test_start_row_puts_the_cursor_back(folder: Path) -> None:
    """The app reopens the browser on the row it was left on."""
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder), start_row=2)
        await app.push_screen(screen)
        await pilot.pause()
        assert _table(screen).cursor_row == 2


async def test_the_listing_shows_parent_directories_and_files(folder: Path) -> None:
    """``..`` first, then directories, then files; every file is shown."""
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder))
        await app.push_screen(screen)
        await pilot.pause()

        # `notes.txt` would sort before `song.syx` alphabetically; the
        # import extensions are ahead of it, and the text file still has
        # a row of its own.
        assert _listing(screen) == ["..", "Sub/", "song.syx", "notes.txt"]
        assert _folder_line(screen) == str(folder)
        assert _status(screen) == ""


async def test_a_g01_file_sorts_with_the_other_import_extensions(
    tmp_path: Path,
) -> None:
    """Supported suffix groups follow their configured priority."""
    (tmp_path / "bank.g01").write_bytes(b"G01")
    (tmp_path / "song.mid").write_bytes(b"\x90\x40\x7f")
    (tmp_path / "notes.txt").write_text("not a dump", encoding="utf-8")

    assert ".g01" in PRIORITY_SUFFIXES

    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(tmp_path))
        await app.push_screen(screen)
        await pilot.pause()

        assert _listing(screen) == ["..", "song.mid", "bank.g01", "notes.txt"]


async def test_enter_on_a_directory_navigates_in_place(folder: Path) -> None:
    """``⏎`` on a directory rebuilds the table and keeps the screen open."""
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder))
        await app.push_screen(screen)
        await pilot.pause()

        await pilot.press("down")  # `..` -> `Sub/`
        await pilot.press("enter")
        await pilot.pause()

        assert app.screen is screen
        assert _folder_line(screen) == str(folder / "Sub")
        assert _listing(screen) == ["..", "inner.mid"]

        # The cursor is back on `..`, so one more `⏎` walks out again.
        await pilot.press("enter")
        await pilot.pause()
        assert _listing(screen) == ["..", "Sub/", "song.syx", "notes.txt"]


async def test_enter_on_a_file_answers_its_absolute_path(folder: Path) -> None:
    """The answer is the file the cursor is on, absolute."""
    answered: list[str | None] = []
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder))
        await app.push_screen(screen, answered.append)
        await pilot.pause()

        await pilot.press("down")  # `..` -> `Sub/`
        await pilot.press("down")  # `Sub/` -> `song.syx`
        await pilot.press("enter")
        await pilot.pause()

        assert answered == [os.path.abspath(folder / "song.syx")]


async def test_cancelling_answers_none(folder: Path) -> None:
    """``escape`` and ``q`` both back out without an answer."""
    answered: list[str | None] = []
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder))
        await app.push_screen(screen, answered.append)
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert answered == [None]

    answered = []
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder))
        await app.push_screen(screen, answered.append)
        await pilot.pause()
        await pilot.press("q")
        await pilot.pause()
        assert answered == [None]


def test_start_folder_maps_a_file_to_its_parent(folder: Path) -> None:
    """What the app persists after a file is chosen is the file's folder."""
    assert start_folder(str(folder / "song.syx")) == str(folder)


def test_start_folder_keeps_a_directory(folder: Path) -> None:
    """A directory is its own starting folder."""
    assert start_folder(str(folder)) == str(folder)


def test_start_folder_falls_back_to_home(folder: Path) -> None:
    """An empty or unusable path opens at home."""
    assert start_folder("") == str(Path.home())
    assert start_folder(str(folder / "missing.syx")) == str(Path.home())


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="mode-000 needs POSIX permissions; root can read it anyway",
)
async def test_an_unreadable_start_directory_falls_back_to_home(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Permission denied at startup opens a readable home folder instead."""
    denied = tmp_path / "locked"
    denied.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    denied.chmod(0o000)
    try:
        app = _Host()
        async with app.run_test(size=(100, 40)) as pilot:
            screen = FilePickerScreen(start=str(denied))
            await app.push_screen(screen)
            await pilot.pause()

            assert app.screen is screen
            assert screen.folder == home
            assert _listing(screen) == [".."]
            assert _status(screen) == ""
    finally:
        # Leave the directory removable for pytest's cleanup.
        denied.chmod(0o700)


async def test_typing_filters_the_visible_entries(tmp_path: Path) -> None:
    """Typing narrows the table to substring matches, directories first."""
    (tmp_path / "gamma.syx").write_bytes(b"\xf0\xf7")
    (tmp_path / "other.syx").write_bytes(b"\xf0\xf7")
    (tmp_path / "notes.txt").write_text("not a dump", encoding="utf-8")
    (tmp_path / "GammaDir").mkdir()
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(tmp_path))
        await app.push_screen(screen)
        await pilot.pause()

        await pilot.press("g", "a", "m")
        await pilot.pause()

        # `..` stays visible regardless of the filter; the matching
        # directory still sorts ahead of the matching file, and the
        # match is case-insensitive (`GammaDir`).
        assert _listing(screen) == ["..", "GammaDir/", "gamma.syx"]
        assert screen._filter == "gam"
        assert _status(screen) == "filter: gam"
        assert "filter: gam" in _folder_line(screen)
        # The cursor lands on the first visible row after each change.
        assert _table(screen).cursor_row == 0
        hint = str(screen.query_one(".hint", Static).content)
        assert "type to filter" in hint


async def test_no_match_shows_none_and_enter_is_harmless(folder: Path) -> None:
    """A filter matching nothing leaves only ``..``; ``⏎`` does nothing."""
    answered: list[str | None] = []
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder))
        await app.push_screen(screen, answered.append)
        await pilot.pause()

        await pilot.press("z", "z", "z")
        await pilot.pause()
        assert _listing(screen) == [".."]
        assert _status(screen) == "no entry matches 'zzz'"

        await pilot.press("enter")
        await pilot.pause()
        assert app.screen is screen
        assert answered == []
        assert screen.folder == folder


async def test_backspace_widens_the_filter(folder: Path) -> None:
    """``⌫`` erases one filter character at a time until none is left."""
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder))
        await app.push_screen(screen)
        await pilot.pause()

        await pilot.press("s", "o", "n", "g", "x")
        await pilot.pause()
        assert _listing(screen) == [".."]

        await pilot.press("backspace")
        await pilot.pause()
        assert _listing(screen) == ["..", "song.syx"]
        assert screen._filter == "song"
        assert _status(screen) == "filter: song"

        await pilot.press("backspace", "backspace", "backspace", "backspace")
        await pilot.pause()
        assert screen._filter == ""
        assert _listing(screen) == ["..", "Sub/", "song.syx", "notes.txt"]
        assert _status(screen) == ""


async def test_q_and_r_extend_an_active_filter(folder: Path) -> None:
    """With a filter, ``q`` and ``r`` are text; with none, ``q`` cancels."""
    answered: list[str | None] = []
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder))
        await app.push_screen(screen, answered.append)
        await pilot.pause()

        await pilot.press("s", "o")
        await pilot.pause()
        assert _listing(screen) == ["..", "song.syx"]

        # `q` extends the filter instead of cancelling.
        await pilot.press("q")
        await pilot.pause()
        assert app.screen is screen
        assert answered == []
        assert screen._filter == "soq"
        assert _status(screen) == "no entry matches 'soq'"

        await pilot.press("backspace")
        await pilot.pause()
        assert screen._filter == "so"

        # `r` extends the filter instead of refreshing.
        await pilot.press("r")
        await pilot.pause()
        assert app.screen is screen
        assert screen._filter == "sor"
        assert _listing(screen) == [".."]

        # Erase the filter; now `q` is the cancel key again.
        await pilot.press("backspace", "backspace", "backspace")
        await pilot.pause()
        assert screen._filter == ""
        await pilot.press("q")
        await pilot.pause()
        assert answered == [None]


async def test_escape_cancels_with_a_filter_active(folder: Path) -> None:
    """``escape`` always cancels, filter or no filter."""
    answered: list[str | None] = []
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder))
        await app.push_screen(screen, answered.append)
        await pilot.pause()
        await pilot.press("s", "o")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert answered == [None]


async def test_refresh_reads_again_and_keeps_the_filter(folder: Path) -> None:
    """``r`` with no filter refreshes; a refresh never clears a filter."""
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder))
        await app.push_screen(screen)
        await pilot.pause()

        (folder / "added.syx").write_bytes(b"\xf0\xf7")
        await pilot.press("r")
        await pilot.pause()
        assert _listing(screen) == [
            "..",
            "Sub/",
            "added.syx",
            "song.syx",
            "notes.txt",
        ]

        await pilot.press("s", "o")
        await pilot.pause()
        assert _listing(screen) == ["..", "song.syx"]
        (folder / "song2.syx").write_bytes(b"\xf0\xf7")
        screen.action_refresh()
        await pilot.pause()
        assert screen._filter == "so"
        assert _listing(screen) == ["..", "song.syx", "song2.syx"]
        assert _status(screen) == "filter: so"


async def test_entering_and_leaving_a_directory_clears_the_filter(
    folder: Path,
) -> None:
    """Navigation clears the filter; a failed stay would keep it."""
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder))
        await app.push_screen(screen)
        await pilot.pause()

        await pilot.press("s", "u")
        await pilot.pause()
        assert _listing(screen) == ["..", "Sub/"]
        await pilot.press("down")  # `..` -> `Sub/`
        await pilot.press("enter")
        await pilot.pause()
        assert screen._filter == ""
        assert _status(screen) == ""
        assert _folder_line(screen) == str(folder / "Sub")
        assert _listing(screen) == ["..", "inner.mid"]

        await pilot.press("i", "n", "n")
        await pilot.pause()
        assert _listing(screen) == ["..", "inner.mid"]
        await pilot.press("enter")  # on `..`, back to the parent folder
        await pilot.pause()
        assert screen._filter == ""
        assert _status(screen) == ""
        assert _folder_line(screen) == str(folder)
        assert _listing(screen) == ["..", "Sub/", "song.syx", "notes.txt"]


async def test_enter_on_a_filtered_file_answers_its_absolute_path(
    tmp_path: Path,
) -> None:
    """``⏎`` on a visible filtered file answers it, as an absolute path."""
    gamma = tmp_path / "gamma.syx"
    gamma.write_bytes(b"\xf0\xf7")
    (tmp_path / "other.syx").write_bytes(b"\xf0\xf7")
    answered: list[str | None] = []
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(tmp_path))
        await app.push_screen(screen, answered.append)
        await pilot.pause()

        await pilot.press("g", "a", "m")
        await pilot.pause()
        assert _listing(screen) == ["..", "gamma.syx"]
        await pilot.press("down")  # `..` -> `gamma.syx`
        await pilot.press("enter")
        await pilot.pause()

        assert answered == [os.path.abspath(gamma)]
        # `last_row` is the index within the visible (filtered) list.
        assert screen.last_row == 1


async def test_a_bracket_name_renders_literally_as_a_filter(tmp_path: Path) -> None:
    """``[b]`` in a name -- and in the typed filter -- is data, not markup."""
    (tmp_path / "take[b].syx").write_bytes(b"\xf0\xf7")
    (tmp_path / "notes.txt").write_text("not a dump", encoding="utf-8")
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(tmp_path))
        await app.push_screen(screen)
        await pilot.pause()

        # The cells hold markup-escaped text; rendered as markup, the
        # plain text is the name itself, brackets and all.
        def rendered_names() -> list[str]:
            table = _table(screen)
            return [
                Text.from_markup(str(table.get_row_at(row)[0])).plain
                for row in range(table.row_count)
            ]

        assert "take[b].syx" in rendered_names()

        await pilot.press("[", "b", "]")
        await pilot.pause()
        assert rendered_names() == ["..", "take[b].syx"]
        assert _status(screen) == "filter: [b]"
        assert _folder_line(screen) == f"{tmp_path}  filter: [b]"


async def test_a_bracket_folder_is_data_not_markup(tmp_path: Path) -> None:
    """A bracket-carrying directory name is drawn verbatim, not parsed."""
    bracket_folder = tmp_path / "take[1]"
    bracket_folder.mkdir()
    (bracket_folder / "song.syx").write_bytes(b"\xf0\xf7")
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(bracket_folder))
        await app.push_screen(screen)
        await pilot.pause()
        label = screen.query_one(f"#{FilePickerScreen.FOLDER_ID}", Static)
        assert _folder_line(screen) == str(bracket_folder)
        # The widget must render the path with markup off: with markup on,
        # Textual would parse the bracket as a tag and swallow it.
        assert label._render_markup is False


async def test_ctrl_d_answers_the_current_folder_when_allowed(
    folder: Path,
) -> None:
    """``ctrl+d`` answers with the current folder, absolute."""
    answered: list[str | None] = []
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder), allow_directories=True)
        await app.push_screen(screen, answered.append)
        await pilot.pause()
        assert "ctrl+d use this folder" in _hint(screen)

        await pilot.press("ctrl+d")
        await pilot.pause()

        assert answered == [os.path.abspath(folder)]


async def test_ctrl_d_after_navigating_answers_that_subdirectory(
    folder: Path,
) -> None:
    """Navigation is unchanged, and ``ctrl+d`` answers where it landed."""
    answered: list[str | None] = []
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder), allow_directories=True)
        await app.push_screen(screen, answered.append)
        await pilot.pause()

        await pilot.press("down")  # `..` -> `Sub/`
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen is screen
        assert _folder_line(screen) == str(folder / "Sub")
        assert _listing(screen) == ["..", "inner.mid"]

        await pilot.press("ctrl+d")
        await pilot.pause()

        assert answered == [os.path.abspath(folder / "Sub")]


async def test_ctrl_d_answers_the_folder_with_a_filter_active(
    folder: Path,
) -> None:
    """A filter -- even one matching nothing -- does not block ``ctrl+d``."""
    answered: list[str | None] = []
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder), allow_directories=True)
        await app.push_screen(screen, answered.append)
        await pilot.pause()

        await pilot.press("s", "o")
        await pilot.pause()
        assert _listing(screen) == ["..", "song.syx"]
        assert _status(screen) == "filter: so"

        # Extend the filter until nothing matches: `⏎` would do
        # nothing here, but the folder itself is still the answer.
        await pilot.press("z", "z")
        await pilot.pause()
        assert _listing(screen) == [".."]
        assert _status(screen) == "no entry matches 'sozz'"

        await pilot.press("ctrl+d")
        await pilot.pause()

        assert answered == [os.path.abspath(folder)]


async def test_ctrl_d_does_nothing_when_directories_are_not_allowed(
    folder: Path,
) -> None:
    """By default ``ctrl+d`` is ignored: screen, filter, status stay."""
    answered: list[str | None] = []
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder))
        await app.push_screen(screen, answered.append)
        await pilot.pause()
        assert "ctrl+d use this folder" not in _hint(screen)

        await pilot.press("s", "o")
        await pilot.pause()
        assert _status(screen) == "filter: so"

        await pilot.press("ctrl+d")
        await pilot.pause()

        assert app.screen is screen
        assert answered == []
        assert screen._filter == "so"
        assert _status(screen) == "filter: so"
        assert _listing(screen) == ["..", "song.syx"]


async def test_hint_mentions_ctrl_d_folder_only_when_allowed(
    folder: Path,
) -> None:
    """The hint names ``ctrl+d use this folder`` only for a directory picker."""
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder))
        await app.push_screen(screen)
        await pilot.pause()
        assert _hint(screen) == (
            "⏎ open · type to filter · ⌫ erase/up · home start · r refresh "
            "· esc / q cancel"
        )

    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder), allow_directories=True)
        await app.push_screen(screen)
        await pilot.pause()
        assert _hint(screen) == (
            "⏎ open · type to filter · ⌫ erase/up · home start · r refresh "
            "· ctrl+d use this folder · esc / q cancel"
        )


async def test_enter_on_a_file_still_answers_when_directories_are_allowed(
    folder: Path,
) -> None:
    """Allowing directories does not change the file answer."""
    answered: list[str | None] = []
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder), allow_directories=True)
        await app.push_screen(screen, answered.append)
        await pilot.pause()

        await pilot.press("down")  # `..` -> `Sub/`
        await pilot.press("down")  # `Sub/` -> `song.syx`
        await pilot.press("enter")
        await pilot.pause()

        assert answered == [os.path.abspath(folder / "song.syx")]


async def test_cancel_still_answers_none_when_directories_are_allowed(
    folder: Path,
) -> None:
    """``escape`` still cancels a directory picker with ``None``."""
    answered: list[str | None] = []
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(folder), allow_directories=True)
        await app.push_screen(screen, answered.append)
        await pilot.pause()

        await pilot.press("escape")
        await pilot.pause()

        assert answered == [None]
