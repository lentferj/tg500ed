# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Library send, preview and audition smoke tests."""

from __future__ import annotations

import tempfile
from pathlib import Path

from tg500 import dumps, syxdb
from tg500ed.screens.library_send import LibrarySendScreen, _literal


def _record() -> bytes:
    data = bytearray((index * 7 + 3) & 0x7F for index in range(206))
    from tg500 import dumps

    data[dumps.NAME_SLICE] = dumps.encode_name("Alpha")
    return bytes(data)


def test_library_preview_literal_and_rows() -> None:
    with tempfile.TemporaryDirectory() as td:
        lib = syxdb.SyxLibrary(str(Path(td) / "lib.db"))
        try:
            lib.insert_record(_record(), kind=dumps.VOICE, name="Alpha")
            screen = LibrarySendScreen(library=lib)
            assert _literal("abc") == "abc"
            assert screen.rows()
            assert screen.values()
            assert "preview:" in screen.preview()
        finally:
            lib.close()


def test_library_preview_bindings() -> None:
    screen = LibrarySendScreen()
    assert screen.BINDINGS
