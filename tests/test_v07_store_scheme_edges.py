# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Edges of the shared re-index and clear behind the tg500 wrapper."""

from __future__ import annotations

import inspect
import sqlite3
from pathlib import Path

import pytest

from tg500 import dumps, syxdb
from tg500.codec import Tg500Codec


def _voice(name: str) -> bytes:
    data = bytearray((index * 5 + 1) & 0x7F for index in range(206))
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def test_reindex_keeps_a_human_name_and_counts_hidden_rows(tmp_path: Path) -> None:
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        kept = library.insert_record(_voice("Device"), kind="voice", name="Mine")
        hidden = library.insert_record(_voice("Other"), kind="voice")
        library.set_active(hidden, False)
        assert library.reindex() == 2
        row = library.get(kept)
    assert row is not None
    assert row.name == "Mine"


def test_clear_records_and_reindex_delegate_to_the_shared_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        monkeypatch.setattr(library.shared, "clear_records", lambda: 7)
        monkeypatch.setattr(library.shared, "reindex", lambda: 5)
        assert library.clear_records() == 7
        assert library.reindex() == 5


def test_an_exact_codec_library_gets_no_stamp(tmp_path: Path) -> None:
    path = tmp_path / "exact.db"
    with syxdb.SyxLibrary(str(path), codec=Tg500Codec()):
        pass
    connection = sqlite3.connect(path)
    try:
        rows = connection.execute(
            "SELECT key FROM library_meta WHERE key = 'tg500_digest_scheme'"
        ).fetchall()
    finally:
        connection.close()
    assert rows == []


def test_the_wrapper_no_longer_reaches_into_the_private_connection() -> None:
    source = inspect.getsource(syxdb)
    assert '"_db"' not in source
    assert "_ensure_digest_scheme" not in source
    assert not hasattr(syxdb, "_DIGEST_SCHEME")
    assert not hasattr(syxdb, "_DIGEST_SCHEME_KEY")
