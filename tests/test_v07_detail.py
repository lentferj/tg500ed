# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""vinsynlib 0.7.0: the detail window and the compare text are the shared ones."""

from __future__ import annotations

from types import SimpleNamespace

from tg500ed import recorddetail
from tg500ed.screens.library_dedupe import DedupeModal
from vinsynlib.similarity import Difference, SimilarPair
from vinsynlib.ui import detail


def _row(ident: int, name: str, source: str = "", slot: int | None = None) -> object:
    return SimpleNamespace(id=ident, name=name, source_path=source, source_slot=slot)


def test_the_detail_window_is_the_shared_one() -> None:
    assert recorddetail.RecordDetailScreen is detail.RecordDetailScreen
    assert "RecordDetailScreen" in recorddetail.__all__


def test_the_compare_text_is_the_shared_one_with_the_waveform_line() -> None:
    pair = SimilarPair(
        _row(3, "Alpha", "/disk/a.syx", 7),
        _row(9, "Alpha2"),
        97.5,
        2.5,
        (Difference("common", "voice total level", "127", "105", 0.4),),
    )
    lines = DedupeModal.compare_lines(pair)
    assert lines == detail.compare_lines(
        pair, preamble=("Both voices play the same waveform.",)
    )
    assert lines[:5] == [
        "A: id 3 'Alpha' · /disk/a.syx · slot 7",
        "B: id 9 'Alpha2'",
        "",
        "Similarity 97.5 / 100 — a ranking, not a probability.",
        "Both voices play the same waveform.",
    ]
