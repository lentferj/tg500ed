# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Library import, capture and dedupe tests."""

from __future__ import annotations

import tempfile
from pathlib import Path

from tg500 import dumps, syxdb
from tg500ed.screens.library_dedupe import LibraryDedupeScreen
from tg500ed.screens.library_dedupe import _literal as dedupe_literal
from tg500ed.screens.library_import import LibraryImportScreen, _literal


def _record() -> bytes:
    data = bytearray((index * 7 + 3) & 0x7F for index in range(206))
    from tg500 import dumps

    data[dumps.NAME_SLICE] = dumps.encode_name("Alpha")
    return bytes(data)


def test_library_import_literal_and_rows() -> None:
    with tempfile.TemporaryDirectory() as td:
        lib = syxdb.SyxLibrary(str(Path(td) / "lib.db"))
        try:
            lib.insert_record(_record(), kind=dumps.VOICE, name="Alpha")
            screen = LibraryImportScreen(library=lib)
            assert _literal("abc") == "abc"
            assert screen.rows() == ["import"]
            assert screen.values() == [0]
        finally:
            lib.close()


def test_library_import_empty_state() -> None:
    screen = LibraryImportScreen()
    assert screen.rows() == ["import"]
    assert screen.values() == [0]


def test_library_import_bindings() -> None:
    screen = LibraryImportScreen()
    assert screen.BINDINGS


def test_library_dedupe_literal_and_rows() -> None:
    with tempfile.TemporaryDirectory() as td:
        lib = syxdb.SyxLibrary(str(Path(td) / "lib.db"))
        try:
            lib.insert_record(_record(), kind=dumps.VOICE, name="Alpha")
            screen = LibraryDedupeScreen(library=lib)
            assert dedupe_literal("abc") == "abc"
            rows = screen.rows()
            values = screen.values()
            assert rows and values
            assert len(rows) == len(values)
        finally:
            lib.close()


def test_library_dedupe_empty_state() -> None:
    screen = LibraryDedupeScreen()
    assert screen.rows() == ["dedupe"]
    assert screen.values() == [0]


def test_library_dedupe_bindings() -> None:
    screen = LibraryDedupeScreen()
    assert screen.BINDINGS
