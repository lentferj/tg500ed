# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""No copy of the detail window or the compare text remains."""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from typing import Any

import pytest

from tg500ed import recorddetail
from tg500ed.screens import library_dedupe
from tg500ed.screens.library_dedupe import compare_pair_lines
from vinsynlib.similarity import SimilarPair
from vinsynlib.ui import detail


def test_no_copied_window_or_text() -> None:
    assert "class RecordDetailScreen" not in inspect.getsource(recorddetail)
    assert "the screen ---" not in inspect.getsource(recorddetail)
    assert not hasattr(library_dedupe, "DedupeModal")
    source = inspect.getsource(compare_pair_lines)
    assert "def describe" not in source
    assert "parameter(s) differ" not in source
    assert recorddetail.__all__ == [
        "RecordDetailScreen",
        "build_detail",
        "lines_from_image",
        "lines_from_stored_set",
        "wave_reference",
    ]


def test_compare_lines_is_called_through_the_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[Any] = []

    def spy(pair: Any, *, preamble: Any = ()) -> list[str]:
        seen.append(tuple(preamble))
        return ["x"]

    monkeypatch.setattr(library_dedupe, "compare_lines", spy)
    row = SimpleNamespace(id=1, name="A", source_path="", source_slot=None)
    assert compare_pair_lines(SimilarPair(row, row, 100.0, 0.0)) == ["x"]
    assert seen == [("Both voices play the same waveform.",)]


def test_no_differences_says_so() -> None:
    row = SimpleNamespace(id=1, name="A", source_path="", source_slot=None)
    lines = compare_pair_lines(SimilarPair(row, row, 100.0, 0.0))
    assert lines[-1] == "No parameter differs."
    assert lines == detail.compare_lines(
        SimilarPair(row, row, 100.0, 0.0),
        preamble=("Both voices play the same waveform.",),
    )
