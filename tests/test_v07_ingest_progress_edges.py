# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Edges of the progress wiring: no copy, cancel while reading, the doc."""

from __future__ import annotations

import inspect
from pathlib import Path

from tg500 import dumps, messages, syxdb
from tg500ed import libraryingest, syxdbui
from tg500ed.libraryingest import import_path
from tg500ed.screens import library_ingest_progress

ROOT = Path(__file__).resolve().parents[1]


def _write_voice(path: Path, name: str, fill: int) -> None:
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, bytes(data)))


def test_no_copy_of_the_window_remains() -> None:
    source = inspect.getsource(library_ingest_progress)
    assert "class LibraryIngestProgressScreen" not in source
    assert library_ingest_progress.__all__ == ["LibraryIngestProgressScreen"]
    assert not (ROOT / "tests" / "test_library_ingest_progress.py").exists()


def test_reading_progress_is_keyword_only_and_last() -> None:
    parameters = inspect.signature(libraryingest.import_path).parameters
    names = list(parameters)
    assert names[-1] == "reading_progress"
    assert parameters["reading_progress"].kind is inspect.Parameter.KEYWORD_ONLY
    assert parameters["reading_progress"].default is None


def test_a_cancel_while_reading_stops_the_reading_ticks(tmp_path: Path) -> None:
    src = tmp_path / "src"
    for index, name in enumerate(("Alpha", "Beta", "Gamma")):
        _write_voice(src / f"{name.lower()}.syx", name, 0x11 + index)
    ticks: list[int] = []
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        summary = import_path(
            src,
            library,
            reading_progress=lambda d, t, s: ticks.append(d),
            cancel=lambda: bool(ticks),
        )
        assert library.list_records() == []
    assert summary.cancelled is True
    assert ticks == [1]


def test_the_window_starts_as_reading() -> None:
    source = inspect.getsource(syxdbui.Tg500LibraryScreen._begin_ingest)
    assert 'verb="reading"' in source


def test_the_doc_names_both_phases() -> None:
    text = (ROOT / "docs" / "LIBRARY-IMPORT-AND-CLEAR.md").read_text(encoding="utf-8")
    assert "`reading n/N`" in text
    assert "`importing n/N`" in text
