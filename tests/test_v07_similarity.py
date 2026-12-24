# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""vinsynlib 0.7.0: similar sounds are ranked by the shared engine."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from tg500 import dumps, similarity
from tg500ed.demo import DemoDevice
from vinsynlib import similarity as engine

TOTAL_LEVEL = 117


def _voice(name: str = "Base", **changes: int) -> bytes:
    data = bytearray(DemoDevice().voice)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[119] = 0
    data[120], data[121] = 0, 10
    data[TOTAL_LEVEL] = 127
    for offset, value in changes.items():
        data[int(offset.removeprefix("b"))] = value
    return bytes(data)


def _row(ident: int, data: bytes) -> SimpleNamespace:
    return SimpleNamespace(
        id=ident, kind="voice", record=data, name=f"V{ident}", sound_digest=f"d{ident}"
    )


def _spy(monkeypatch: pytest.MonkeyPatch) -> list[engine.SimilaritySpec]:
    specs: list[engine.SimilaritySpec] = []
    original = engine.find_similar

    def spy(rows: Any, spec: engine.SimilaritySpec, **kwargs: Any) -> Any:
        specs.append(spec)
        return original(rows, spec, **kwargs)

    monkeypatch.setattr(engine, "find_similar", spy)
    return specs


def test_the_data_types_are_the_shared_ones() -> None:
    assert similarity.Difference is engine.Difference
    assert similarity.SimilarPair is engine.SimilarPair
    assert similarity.SimilarityReport is engine.SimilarityReport
    assert similarity.DEFAULT_MIN_SCORE == engine.DEFAULT_MIN_SCORE
    assert similarity.DEFAULT_LIMIT == engine.DEFAULT_LIMIT


def test_find_similar_runs_the_shared_engine_with_a_tg500_spec(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    specs = _spy(monkeypatch)
    report = similarity.find_similar(
        [_row(1, _voice()), _row(2, _voice(b117=105))], min_score=50.0
    )
    assert len(report.pairs) == 1
    (spec,) = specs
    assert (spec.kind, spec.record_bytes, spec.max_differing_bytes) == (
        "voice",
        206,
        60,
    )
    name_bytes = set(range(dumps.NAME_OFFSET, dumps.NAME_OFFSET + dumps.NAME_LENGTH))
    assert spec.ignored_offsets == frozenset(name_bytes | {81, 82, 83, 119, 120, 121})
    assert (spec.unmapped_weight, spec.change_floor) == (0.5, 0.35)


def test_differences_read_from_the_lower_id_to_the_higher() -> None:
    rows = [_row(9, _voice(b117=105)), _row(4, _voice())]
    (pair,) = similarity.find_similar(rows).pairs
    assert (pair.a.id, pair.b.id) == (4, 9)
    (difference,) = pair.differences
    assert (difference.name, difference.a, difference.b) == (
        "voice total level",
        "127",
        "105",
    )


def test_compare_voices_is_the_shared_compare_with_the_same_numbers() -> None:
    distance, differences = similarity.compare_voices(_voice(), _voice(b117=105))
    assert 0 < distance < 1
    assert [d.name for d in differences] == ["voice total level"]
    assert all(isinstance(d, engine.Difference) for d in differences)
