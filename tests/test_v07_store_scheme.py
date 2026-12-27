# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The vinsynlib floor and the shared digest-scheme stamp.

The dependency floor is now vinsynlib 0.8.0 (see ``test_v08_a06.py`` for the
entry-guard conformance).  The FX-tier re-index came with the 0.7 adoption and
used to be the wrapper's own; the shared store now runs it from the codec's
``digest_scheme``.  Existing libraries carry the stamp
``tg500_digest_scheme = fx-tier-1``, so the codec must name exactly that, or
every library would re-index on its next open.  The 0.7 storage adoption
remains a historical fact, not a new schema migration.
"""

from __future__ import annotations

import sqlite3
import tomllib
from pathlib import Path

import pytest

import vinsynlib
from tg500 import dumps, syxdb
from tg500.codec import Tg500Codec
from tg500ed import entry
from vinsynlib import syxdb as shared

ROOT = Path(__file__).resolve().parents[1]


def _voice(name: str, effect: int = 0) -> bytes:
    data = bytearray((index * 7 + 3) & 0x7F for index in range(206))
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[17] ^= effect
    return bytes(data)


def _stamp(path: Path) -> str | None:
    connection = sqlite3.connect(path)
    try:
        row = connection.execute(
            "SELECT value FROM library_meta WHERE key = 'tg500_digest_scheme'"
        ).fetchone()
    finally:
        connection.close()
    return None if row is None else str(row[0])


def _count_reindex(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []
    original = shared.SyxLibrary.reindex

    def counting(self: shared.SyxLibrary) -> int:
        count = original(self)
        calls.append(count)
        return count

    monkeypatch.setattr(shared.SyxLibrary, "reindex", counting)
    return calls


def test_the_dependency_floor_is_vinsynlib_080_with_the_ui_extra() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = data["project"]["dependencies"]
    assert "vinsynlib[ui]>=0.8.0" in dependencies
    assert "textual>=0.80" in dependencies
    assert not [d for d in dependencies if d.startswith("vinsynlib>=")]


def test_the_start_up_guard_asks_for_080(monkeypatch: pytest.MonkeyPatch) -> None:
    assert entry.MINIMUM == (0, 8, 0)
    assert entry.SOURCE == "vinsynlib[ui]>=0.8.0"
    monkeypatch.setattr(vinsynlib, "__version__", "0.7.1")
    problem = entry._diagnose("tg500ed")
    assert problem is not None
    assert "needs vinsynlib 0.8.0 or newer, and 0.7.1 is installed" in problem
    monkeypatch.setattr(vinsynlib, "__version__", "0.8.0")
    assert entry._diagnose("tg500ed") is None


def test_only_the_fx_tier_codec_names_a_digest_scheme() -> None:
    library_codec = Tg500Codec(fx_tier=True)
    exact = Tg500Codec()
    assert library_codec.digest_scheme == "fx-tier-1"
    assert library_codec.digest_scheme_key == "tg500_digest_scheme"
    assert exact.digest_scheme == ""


def test_a_library_from_before_the_fx_tier_is_reindexed_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "old.db"
    stored = _voice("Vespa")
    variant = _voice("Vespa", effect=1)
    with syxdb.SyxLibrary(str(path), codec=Tg500Codec()) as old:
        first = old.insert_record(stored, kind="voice")
        second = old.insert_record(variant, kind="voice")
    assert _stamp(path) is None

    calls = _count_reindex(monkeypatch)
    with syxdb.SyxLibrary(str(path)) as migrated:
        assert calls == [2]
        rows = {row.id: row for row in migrated.list_records()}
        assert rows[first].sound_digest == rows[second].sound_digest
    assert _stamp(path) == "fx-tier-1"
    with syxdb.SyxLibrary(str(path)):
        pass
    assert calls == [2]


def test_a_library_already_stamped_by_tg500ed_is_not_reindexed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # What the previous tg500ed release left behind: its own stamp row.
    path = tmp_path / "current.db"
    with syxdb.SyxLibrary(str(path), codec=Tg500Codec()) as library:
        library.insert_record(_voice("Alpha"), kind="voice")
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "INSERT INTO library_meta (key, value) "
            "VALUES ('tg500_digest_scheme', 'fx-tier-1')"
        )
        connection.commit()
    finally:
        connection.close()
    calls = _count_reindex(monkeypatch)
    with syxdb.SyxLibrary(str(path)) as again:
        assert again.count() == 1
    assert calls == []


def test_the_wrapper_exposes_the_shared_store(tmp_path: Path) -> None:
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        assert isinstance(library.shared, shared.SyxLibrary)
        assert library.shared.path == library.path
