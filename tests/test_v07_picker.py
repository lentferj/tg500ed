# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""vinsynlib 0.7.0: the import picker is the shared picker, family keys and all."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.app import App, ComposeResult
from textual.widgets import Label

from tg500ed.screens.file_picker import PRIORITY_SUFFIXES, FilePickerScreen
from vinsynlib.ui import picker


class _Host(App[None]):
    def compose(self) -> ComposeResult:
        yield Label("host")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    top = tmp_path / "top"
    (top / "inner").mkdir(parents=True)
    (top / "inner" / "zz.txt").write_text("x", encoding="utf-8")
    (top / "inner" / "voice.syx").write_bytes(b"\xf0\xf7")
    return top


def test_it_is_the_shared_picker_with_the_import_suffixes() -> None:
    screen = FilePickerScreen()
    assert isinstance(screen, picker.FilePickerScreen)
    assert screen._title == "Open an import file"
    assert screen._priority_suffixes == PRIORITY_SUFFIXES
    assert FilePickerScreen(title="Other")._title == "Other"


async def test_backspace_on_an_empty_filter_and_home(tree: Path) -> None:
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(tree / "inner"))
        await app.push_screen(screen)
        await pilot.pause()
        await pilot.press("backspace")
        await pilot.pause()
        assert screen.folder == tree
        await pilot.press("home")
        await pilot.pause()
        assert screen.folder == tree / "inner"


async def test_a_folder_answer_remembers_the_parent(tree: Path) -> None:
    answers: list[str | None] = []
    app = _Host()
    async with app.run_test(size=(100, 40)) as pilot:
        screen = FilePickerScreen(start=str(tree / "inner"), allow_directories=True)
        await app.push_screen(screen, answers.append)
        await pilot.pause()
        await pilot.press("ctrl+d")
        await pilot.pause()
    assert answers == [str(tree / "inner")]
    assert screen.remembered_folder == str(tree)
