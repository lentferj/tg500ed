# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""``?`` explains the window it is pressed in: library and dedupe."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.binding import Binding

from tg500 import dumps, syxdb
from tg500ed.app import HelpModal, Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.help import (
    DEDUPE_HELP_SECTIONS,
    HELP_SECTIONS,
    LIBRARY_HELP_SECTIONS,
)
from tg500ed.syxdbui import Tg500LibraryScreen
from vinsynlib.ui.dedupe import DedupeScreen


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


def _app(tmp_path: Path) -> Tg500edApp:
    path = str(tmp_path / "library.db")
    library = syxdb.SyxLibrary(path)
    voice = bytearray(DemoDevice().voice)
    voice[dumps.NAME_SLICE] = dumps.encode_name("HelpVc")
    library.insert_record(bytes(voice), kind="voice")
    library.close()
    return Tg500edApp(device=DemoDevice(), demo=True, library_path=path)


def _text(modal: HelpModal) -> str:
    return "\n".join(
        f"{key} {description}"
        for _title, rows in (modal._sections or HELP_SECTIONS)
        for key, description in rows
    )


def _keys(*classes: type) -> set[str]:
    """Every key the classes bind, split the way Textual spells a list."""
    found: set[str] = set()
    for cls in classes:
        for klass in cls.__mro__:
            for binding in vars(klass).get("BINDINGS", ()):
                spec = binding.key if isinstance(binding, Binding) else binding[0]
                found.update(spec.split(","))
    return found


@pytest.mark.asyncio
async def test_question_mark_in_the_library_opens_the_library_help(
    tmp_path: Path,
) -> None:
    app = _app(tmp_path)
    async with app.run_test(size=(140, 50)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        library = app.screen
        assert isinstance(library, Tg500LibraryScreen)
        await pilot.press("question_mark")
        await pilot.pause()
        modal = app.screen
        assert isinstance(modal, HelpModal)
        assert modal._sections is LIBRARY_HELP_SECTIONS
        text = _text(modal)
        for token in ("hidden", "capture", "preview", "erase", "dedupe", "assets"):
            assert token in text
        await pilot.press("question_mark")  # ? closes it again
        await pilot.pause()
        assert app.screen is library


@pytest.mark.asyncio
async def test_question_mark_in_dedupe_opens_the_dedupe_help(tmp_path: Path) -> None:
    app = _app(tmp_path)
    library = syxdb.SyxLibrary(str(tmp_path / "other.db"))
    try:
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause()
            app._open_dedupe(library=library)
            await pilot.pause()
            dedupe = app.screen
            assert isinstance(dedupe, DedupeScreen)
            await pilot.press("s")  # the help is the same from either view
            await app.workers.wait_for_complete()
            await pilot.press("question_mark")
            await pilot.pause()
            modal = app.screen
            assert isinstance(modal, HelpModal)
            assert modal._sections is DEDUPE_HELP_SECTIONS
            text = _text(modal)
            for token in (
                "keep the best",
                "similar",
                "hide",
                "preview",
                "score",
                "linked",
                "backspace",
                "does not turn it off",
            ):
                assert token in text
            await pilot.press("escape")
            await pilot.pause()
            assert app.screen is dedupe
    finally:
        library.close()


@pytest.mark.asyncio
async def test_question_mark_in_the_browser_is_still_the_general_help(
    tmp_path: Path,
) -> None:
    app = _app(tmp_path)
    async with app.run_test(size=(140, 50)) as pilot:
        await pilot.pause()
        await pilot.press("question_mark")
        await pilot.pause()
        modal = app.screen
        assert isinstance(modal, HelpModal)
        assert modal._sections is HELP_SECTIONS
        assert "sysex library browser" in _text(modal)


def test_the_dedupe_help_only_names_keys_the_window_binds() -> None:
    bound = _keys(DedupeScreen)
    documented = {
        *("k", "b", "enter", "m", "d", "H", "r", "s", "left", "right", "tab"),
        *(
            "1",
            "2",
            "l",
            "w",
            "a",
            "p",
            "escape",
            "q",
            "backspace",
            "question_mark",
            "slash",
        ),
    }
    assert documented <= bound, sorted(documented - bound)
    # and every row the help lists is one of those keys
    listed = {
        part.strip()
        for _title, rows in DEDUPE_HELP_SECTIONS
        for key, _description in rows
        for part in key.split(" / ")  # a lone "/" is the search key itself
        if key
    }
    names = {"k", "b", "enter", "m", "d", "H", "r", "s", "left", "right", "tab",
             "1", "2", "l", "w", "a", "p", "esc", "q", "backspace", "/"}  # fmt: skip
    assert listed - names == set(), sorted(listed - names)


def test_the_library_help_only_names_keys_the_library_binds() -> None:
    from vinsynlib.ui.library import LibraryScreen

    bound = _keys(Tg500LibraryScreen, LibraryScreen)
    documented = {"home", "end", "slash", "v", "T", "s", "V", "d", "f", "asterisk",
                  "t", "n", "I", "c", "l", "a", "p", "i", "w", "A", "D", "H", "E",
                  "B", "C", "escape", "q", "question_mark"}  # fmt: skip
    assert documented <= bound, sorted(documented - bound)


def test_every_help_row_is_a_key_and_text_pair() -> None:
    for sections in (LIBRARY_HELP_SECTIONS, DEDUPE_HELP_SECTIONS):
        for title, rows in sections:
            assert title and rows
            for key, description in rows:
                assert isinstance(key, str) and description.strip()
