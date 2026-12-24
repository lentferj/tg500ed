# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""vinsynlib 0.7.0: import_path reads every file, then commits each one whole.

These replace the cancel and store-failure tests whose counts belonged to the
old record-by-record walk: ``scanned`` now counts every staged file (they are
all read before the first commit), and a store failure rolls the whole file
back instead of keeping the records before it.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from tg500 import dumps, messages, syxdb
from tg500ed import libraryassets, libraryingest
from tg500ed.libraryingest import import_path
from vinsynlib import ingest


def _syx(name: str, fill: int = 0x11, mn: int = 0) -> bytes:
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return messages.bulk_dump(0, dumps.FMT_VOICE, 0, mn, bytes(data))


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _three_files(root: Path) -> Path:
    _write(root / "a.syx", _syx("Alpha", 0x11))
    _write(root / "b.syx", _syx("Beta", 0x22))
    _write(root / "c.syx", _syx("Gamma", 0x33))
    return root


def test_cancel_stops_further_files(tmp_path: Path) -> None:
    src = _three_files(tmp_path / "src")
    calls: list[tuple[int, int, str]] = []
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        summary = import_path(
            src,
            library,
            progress=lambda done, total, display: calls.append((done, total, display)),
            cancel=lambda: bool(calls),
        )
        rows = library.list_records()
    assert summary.cancelled is True
    assert (summary.imported, summary.scanned) == (1, 3)
    assert calls == [(1, 3, "a.syx")]
    assert [row.name for row in rows] == ["Alpha"]


def test_cancel_before_first_file(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write(src / "a.syx", _syx("Alpha"))
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        summary = import_path(src, library, cancel=lambda: True)
        rows = library.list_records()
    assert summary.cancelled is True
    assert (summary.imported, summary.scanned) == (0, 1)
    assert rows == []


def test_a_cancel_while_reading_commits_nothing(tmp_path: Path) -> None:
    src = _three_files(tmp_path / "src")
    answers = iter([False, True])
    calls: list[tuple[int, int, str]] = []
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        summary = import_path(
            src,
            library,
            progress=lambda done, total, display: calls.append((done, total, display)),
            cancel=lambda: next(answers, True),
        )
        rows = library.list_records()
    assert summary.cancelled is True
    assert summary.imported == 0
    assert rows == []
    assert calls == []


def test_a_store_failure_rolls_the_whole_file_back_and_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "src"
    _write(src / "a.syx", _syx("Alpha", 0x11) + _syx("Beta", 0x22, mn=1))
    _write(src / "b.syx", _syx("Gamma", 0x33))
    capture_calls: list[Any] = []

    def fake_capture(*args: Any, **kwargs: Any) -> int:
        capture_calls.append(args)
        return 0

    monkeypatch.setattr(libraryassets, "capture_and_link", fake_capture)
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        original_insert = library.insert_record
        inserts = 0

        def flaky_insert(*args: Any, **kwargs: Any) -> Any:
            nonlocal inserts
            inserts += 1
            if inserts == 2:
                raise RuntimeError("simulated store failure")
            return original_insert(*args, **kwargs)

        library.insert_record = flaky_insert  # type: ignore[method-assign]
        summary = import_path(src, library, store=object())
        rows = library.list_records()
    assert rows == []
    assert (summary.scanned, summary.imported, summary.files_failed) == (2, 0, 1)
    assert summary.units_rolled_back == 1
    assert [issue.path for issue in summary.issues] == ["a.syx"]
    assert summary.issues[0].reason == "record store failed: simulated store failure"
    assert capture_calls == []
    assert summary.linked == 0


@pytest.mark.parametrize(
    "exc",
    [ValueError("bad record"), RuntimeError("store exploded"), sqlite3.Error("locked")],
)
def test_a_lookup_failure_stops_further_files(tmp_path: Path, exc: Exception) -> None:
    src = _three_files(tmp_path / "src")
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        original_find = library.find_matches
        finds = 0

        def flaky_find(*args: Any, **kwargs: Any) -> Any:
            nonlocal finds
            finds += 1
            if finds == 2:
                raise exc
            return original_find(*args, **kwargs)

        library.find_matches = flaky_find  # type: ignore[method-assign]
        summary = import_path(src, library)
        rows = library.list_records()
    assert (summary.scanned, summary.imported, summary.files_failed) == (3, 1, 1)
    assert [issue.path for issue in summary.issues] == ["b.syx"]
    assert summary.issues[0].reason == f"record store failed: {exc}"
    assert [row.name for row in rows] == ["Alpha"]


def test_the_summary_is_the_shared_one_with_linked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "src"
    _write(src / "a.syx", _syx("Alpha"))
    monkeypatch.setattr(libraryassets, "capture_and_link", lambda *a, **k: 2)
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        summary = import_path(src, library, store=object())
    assert isinstance(summary, ingest.IngestSummary)
    assert isinstance(summary, libraryingest.IngestSummary)
    assert summary.linked == 2
    assert summary.extra == {"linked": 2}
    assert libraryingest.IngestIssue is ingest.IngestIssue
    assert libraryingest.IngestSummary().linked == 0
