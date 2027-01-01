# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Library import with the similar-sounds option: skip or import hidden."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tg500 import dumps, messages, similarity, syxdb
from tg500ed.demo import DemoDevice
from tg500ed.libraryingest import (
    DEFAULT_SIMILAR_THRESHOLD,
    SIMILAR_HIDE,
    SIMILAR_SKIP,
    IngestSummary,
    import_path,
)
from tg500ed.syxdbui import Tg500LibraryScreen, _parse_similar_threshold
from vinsynlib.syxdb import DuplicatePolicy

TOTAL_LEVEL = 117
USER_BANK = 3


def _voice(name: str = "Base", **changes: int) -> bytes:
    data = bytearray(DemoDevice().voice)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[119] = 0
    data[120], data[121] = 0, 10
    data[TOTAL_LEVEL] = 127
    for offset, value in changes.items():
        data[int(offset.removeprefix("b"))] = value
    return bytes(data)


def _write(path: Path, record: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, record))
    return path


def _row(data: bytes, digest: str = "") -> SimpleNamespace:
    return SimpleNamespace(kind="voice", record=data, sound_digest=digest)


def _seed(library: syxdb.SyxLibrary, record: bytes) -> int:
    return library.insert_record(record, kind=dumps.VOICE, name="Base")


# --- the index -----------------------------------------------------------


def test_index_scores_a_near_copy_on_the_same_wave() -> None:
    base = _row(_voice())
    index = similarity.SimilarIndex([base])
    hit = index.best_match(_row(_voice("Other", b117=105)), min_score=80.0)
    assert hit is not None
    assert hit.row is base
    distance, _ = similarity.compare_voices(_voice(), _voice(b117=105))
    assert hit.score == pytest.approx(100.0 - distance)
    assert index.best_match(_row(_voice(b117=105)), min_score=100.0) is None


def test_index_leaves_other_waves_silence_and_exact_sounds_alone() -> None:
    index = similarity.SimilarIndex([_row(_voice(), digest="same")])
    other_wave = _row(_voice(b121=11, b117=105))
    silent = _row(_voice(b117=0))
    exact = _row(_voice(b117=105), digest="same")
    for probe in (other_wave, silent, exact):
        assert index.best_match(probe, min_score=0.0) is None


def test_index_counts_user_waves_as_unverified_without_a_resolver() -> None:
    user = _row(_voice(b119=USER_BANK))
    index = similarity.SimilarIndex()
    assert index.key(user) is None
    assert index.add(user) is False
    assert index.key(_row(_voice())) == ("pre", 0, 10)


def test_index_discard_forgets_a_row() -> None:
    base = _row(_voice())
    index = similarity.SimilarIndex([base])
    index.discard(base)
    assert index.best_match(_row(_voice(b117=105)), min_score=0.0) is None


# --- import_path ---------------------------------------------------------


def test_skip_mode_leaves_out_similar_voices_and_keeps_the_rest(
    tmp_path: Path,
) -> None:
    src = tmp_path / "src"
    _write(src / "a.syx", _voice("Near", b117=105))
    _write(src / "b.syx", _voice("Far", b121=11))
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        seeded = _seed(library, _voice())
        summary = import_path(src, library, similar=SIMILAR_SKIP)
        names = sorted(row.name for row in library.list_records(inactive=True))
        kept = library.get(seeded)
        assert kept is not None and kept.active
    assert isinstance(summary, IngestSummary)
    assert (summary.imported, summary.skipped) == (1, 1)
    assert (summary.similar_skipped, summary.similar_hidden) == (1, 0)
    assert summary.hidden_skipped == 0
    assert names == ["Base", "Far"]


def test_hide_mode_imports_similar_voices_hidden(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write(src / "a.syx", _voice("Near", b117=105))
    _write(src / "b.syx", _voice("Far", b121=11))
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        seeded = _seed(library, _voice())
        summary = import_path(src, library, similar=SIMILAR_HIDE)
        visible = sorted(row.name for row in library.list_records())
        hidden = [row.name for row in library.list_records(hidden_only=True)]
        kept = library.get(seeded)
        assert kept is not None and kept.active
    assert (summary.imported, summary.skipped) == (2, 0)
    assert (summary.similar_skipped, summary.similar_hidden) == (0, 1)
    assert visible == ["Base", "Far"]
    assert hidden == ["Near"]


def test_the_threshold_decides_what_counts_as_similar(tmp_path: Path) -> None:
    source = _write(tmp_path / "near.syx", _voice("Near", b117=105))
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        _seed(library, _voice())
        strict = import_path(
            source, library, similar=SIMILAR_SKIP, similar_threshold=100
        )
    assert (strict.imported, strict.similar_skipped) == (1, 0)
    assert DEFAULT_SIMILAR_THRESHOLD == 80.0


def test_voices_this_run_imported_count_as_library_voices(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write(src / "a.syx", _voice("First"))
    _write(src / "b.syx", _voice("Second", b117=105))
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        summary = import_path(src, library, similar=SIMILAR_SKIP)
        names = [row.name for row in library.list_records(inactive=True)]
    assert (summary.imported, summary.similar_skipped) == (1, 1)
    assert names == ["First"]


def test_hidden_library_voices_are_not_compared(tmp_path: Path) -> None:
    source = _write(tmp_path / "near.syx", _voice("Near", b117=105))
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        library.hide(_seed(library, _voice()))
        summary = import_path(source, library, similar=SIMILAR_SKIP)
    assert (summary.imported, summary.similar_skipped) == (1, 0)


def test_exact_duplicates_stay_with_the_duplicate_policy(tmp_path: Path) -> None:
    source = _write(tmp_path / "same.syx", _voice("Renamed"))
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        _seed(library, _voice())
        checked = import_path(source, library, similar=SIMILAR_SKIP)
        bypass = import_path(
            source, library, policy=DuplicatePolicy.BYPASS, similar=SIMILAR_SKIP
        )
    assert (checked.skipped, checked.similar_skipped) == (1, 0)
    assert (bypass.imported, bypass.similar_skipped) == (1, 0)


def test_user_wave_voices_import_unverified(tmp_path: Path) -> None:
    source = _write(tmp_path / "user.syx", _voice("User", b119=USER_BANK, b117=105))
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        _seed(library, _voice(b119=USER_BANK))
        summary = import_path(source, library, similar=SIMILAR_SKIP)
    assert (summary.imported, summary.similar_skipped) == (1, 0)
    assert summary.similar_unverified == 1


def test_without_the_option_nothing_changes(tmp_path: Path) -> None:
    source = _write(tmp_path / "near.syx", _voice("Near", b117=105))
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        _seed(library, _voice())
        summary = import_path(source, library)
    assert summary.imported == 1
    assert "similar_skipped" not in summary.extra


def test_a_rolled_back_file_forgets_its_similarity_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "src"
    _write(src / "a.syx", _voice("First"))
    _write(src / "b.syx", _voice("Second", b117=105))
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        original = library.insert_record
        calls = {"n": 0}

        def flaky(*args: Any, **kwargs: Any) -> int:
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("disk full")
            return original(*args, **kwargs)

        monkeypatch.setattr(library, "insert_record", flaky)
        failed = import_path(src, library, similar=SIMILAR_SKIP)
        again = import_path(src, library, similar=SIMILAR_SKIP)
    assert (failed.imported, failed.units_rolled_back) == (0, 1)
    assert failed.similar_skipped == 0
    assert (again.imported, again.similar_skipped) == (1, 1)


@pytest.mark.parametrize(
    ("mode", "threshold"), [("merge", 80.0), (SIMILAR_SKIP, -1.0), (SIMILAR_HIDE, 101)]
)
def test_bad_options_are_refused(tmp_path: Path, mode: str, threshold: float) -> None:
    source = _write(tmp_path / "near.syx", _voice())
    with (
        syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library,
        pytest.raises(ValueError),
    ):
        import_path(source, library, similar=mode, similar_threshold=threshold)


# --- the screen's parsing and summary ------------------------------------


@pytest.mark.parametrize(
    ("text", "value"),
    [("80", 80.0), (" 72.5 ", 72.5), ("90 %", 90.0), ("0", 0.0), ("100", 100.0)],
)
def test_threshold_text_is_parsed(text: str, value: float) -> None:
    assert _parse_similar_threshold(text) == value


@pytest.mark.parametrize("text", ["", "abc", "-1", "100.5", "nan"])
def test_bad_threshold_text_is_refused(text: str) -> None:
    assert _parse_similar_threshold(text) is None


def test_summary_line_names_the_similar_counts() -> None:
    summary = IngestSummary(
        scanned=4,
        imported=2,
        skipped=3,
        hidden_skipped=1,
        extra={"similar_skipped": 2, "similar_hidden": 1, "similar_unverified": 1},
    )
    line = Tg500LibraryScreen._ingest_summary_message(summary)
    assert "skipped 3 (1 already hidden, 2 similar)" in line
    assert "1 similar imported hidden" in line
    assert "1 user-wave voice(s) not checked for similarity" in line
