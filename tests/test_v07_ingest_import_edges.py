# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Edges of the rebuilt import_path: capture, progress, hidden rows, wiring."""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any

import pytest

from tg500 import dumps, messages, syxdb
from tg500ed import libraryassets, libraryingest
from tg500ed.libraryingest import import_path
from vinsynlib import ingest
from vinsynlib.syxdb import DuplicatePolicy


def _syx(name: str, fill: int = 0x11) -> bytes:
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, bytes(data))


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _capturing(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []

    def capture(store: Any, library: Any, provenance: str, **kwargs: Any) -> int:
        seen.append(provenance)
        return 1

    monkeypatch.setattr(libraryassets, "capture_and_link", capture)
    return seen


def test_capture_runs_only_for_files_that_inserted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _capturing(monkeypatch)
    src = tmp_path / "src"
    first = _write(src / "a.syx", _syx("Alpha", 0x11))
    _write(src / "b.syx", _syx("Alpha", 0x11))  # a duplicate of a.syx
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        summary = import_path(src, library, store=object())
        no_store = import_path(src, library, policy=DuplicatePolicy.BYPASS)
        no_capture = import_path(
            src,
            library,
            store=object(),
            policy=DuplicatePolicy.BYPASS,
            capture_samples=False,
        )
    assert seen == [str(first.absolute())]
    assert (summary.imported, summary.skipped, summary.linked) == (1, 1, 1)
    assert (no_store.linked, no_capture.linked) == (0, 0)


def test_a_quietly_skipped_file_still_ticks_progress(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write(src / "Samples" / "kick.syx", b"\xf0\x7e\x00\x01\xf7")
    _write(src / "a.syx", _syx("Alpha"))
    calls: list[tuple[int, int, str]] = []
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        summary = import_path(
            src, library, progress=lambda d, t, s: calls.append((d, t, s))
        )
    assert calls == [(1, 2, "Samples/kick.syx"), (2, 2, "a.syx")]
    assert (summary.scanned, summary.imported, summary.files_failed) == (2, 1, 0)
    assert summary.issues == ()


def test_hidden_rows_are_skipped_unless_bypassed(tmp_path: Path) -> None:
    source = _write(tmp_path / "a.syx", _syx("Alpha"))
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        import_path(source, library)
        (row,) = library.list_records()
        library.hide(row.id)
        again = import_path(source, library)
        bypass = import_path(source, library, policy=DuplicatePolicy.BYPASS)
    assert (again.imported, again.skipped, again.hidden_skipped) == (0, 1, 1)
    assert (bypass.imported, bypass.hidden_skipped) == (1, 0)


def test_read_failures_come_before_store_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "src"
    _write(src / "a.syx", _syx("Alpha"))
    _write(src / "z.syx", b"not a dump")
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:

        def broken(*args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("disk full")

        library.insert_record = broken  # type: ignore[method-assign]
        summary = import_path(src, library)
    assert [issue.path for issue in summary.issues] == ["z.syx", "a.syx"]
    assert summary.files_failed == 2


def test_the_commit_runs_through_the_shared_driver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict[str, Any]] = []
    original = ingest.commit_units

    def spy(library: Any, units: Any, **kwargs: Any) -> Any:
        seen.append(kwargs)
        return original(library, units, **kwargs)

    monkeypatch.setattr(ingest, "commit_units", spy)
    source = _write(tmp_path / "a.syx", _syx("Alpha"))
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        import_path(source, library, policy=DuplicatePolicy.DISCARD_FULL)
    (kwargs,) = seen
    assert kwargs["on_store_error"] == "stop"
    assert kwargs["hidden"] == "auto"
    assert kwargs["policy"] is DuplicatePolicy.DISCARD_FULL


def test_the_record_walk_is_gone() -> None:
    source = inspect.getsource(libraryingest)
    gone = ("_store_records", "_hidden_index", "apply_policy", "class IngestIssue")
    for name in gone:
        assert name not in source
