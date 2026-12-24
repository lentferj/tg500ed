# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The picker module keeps no copy of the screen; the app remembers right."""

from __future__ import annotations

import inspect
from pathlib import Path

from tg500ed import app
from tg500ed.screens import file_picker
from vinsynlib.ui import picker

ROOT = Path(__file__).resolve().parents[1]


def test_no_copy_of_the_screen_remains() -> None:
    source = inspect.getsource(file_picker)
    for name in ("def _read_entries", "def on_key", "def action_open", "BINDINGS"):
        assert name not in source
    assert file_picker.start_folder is picker.start_folder
    assert file_picker.__all__ == [
        "PRIORITY_SUFFIXES",
        "FilePickerScreen",
        "start_folder",
    ]
    assert file_picker.PRIORITY_SUFFIXES == (
        ".syx",
        ".sysex",
        ".mid",
        ".midi",
        ".g01",
        ".bin",
    )


def test_both_import_pickers_remember_the_shared_answer() -> None:
    source = inspect.getsource(app)
    assert source.count("picker.remembered_folder") == 2
    assert "str(picker.folder)" not in source


def test_the_import_doc_describes_the_new_keys() -> None:
    text = (ROOT / "docs" / "LIBRARY-IMPORT-AND-CLEAR.md").read_text(encoding="utf-8")
    assert "`home`" in text
    assert "`⌫`" in text
    assert "parent" in text
