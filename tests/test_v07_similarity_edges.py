# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Edges of the shared-engine similarity: spec details, exports, no copies."""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from typing import Any

import pytest

from tg500 import dumps, similarity
from tg500ed.demo import DemoDevice
from vinsynlib import similarity as engine


def _voice(**changes: int) -> bytes:
    data = bytearray(DemoDevice().voice)
    data[dumps.NAME_SLICE] = dumps.encode_name("Base")
    data[119] = 0
    data[120], data[121] = 0, 10
    data[117] = 127
    for offset, value in changes.items():
        data[int(offset.removeprefix("b"))] = value
    return bytes(data)


def _row(ident: int, data: bytes) -> SimpleNamespace:
    return SimpleNamespace(
        id=ident, kind="voice", record=data, name=f"V{ident}", sound_digest=f"d{ident}"
    )


def _spec(monkeypatch: pytest.MonkeyPatch) -> engine.SimilaritySpec:
    specs: list[engine.SimilaritySpec] = []
    original = engine.find_similar

    def spy(rows: Any, spec: engine.SimilaritySpec, **kwargs: Any) -> Any:
        specs.append(spec)
        return original(rows, spec, **kwargs)

    monkeypatch.setattr(engine, "find_similar", spy)
    similarity.find_similar([])
    return specs[0]


def test_the_spec_says_silent_and_audible_are_incompatible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spec = _spec(monkeypatch)
    assert spec.incompatible(_voice(b117=0), _voice()) is True
    assert spec.incompatible(_voice(b117=0), _voice(b117=0)) is False
    assert spec.incompatible(_voice(b117=3), _voice()) is False


def test_every_field_names_its_bytes_and_no_identity_byte(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spec = _spec(monkeypatch)
    assert spec.fields
    for field in spec.fields:
        assert field.offsets
        assert not set(field.offsets) & spec.ignored_offsets


def test_the_bucket_key_is_wave_key_with_the_resolver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[Any] = []
    original = engine.find_similar

    def spy(rows: Any, spec: engine.SimilaritySpec, **kwargs: Any) -> Any:
        seen.append(spec.bucket_key(_row(1, _voice(b119=3))))
        return original(rows, spec, **kwargs)

    monkeypatch.setattr(engine, "find_similar", spy)
    similarity.find_similar([], resolve_user_wave=lambda row, wave: "content")
    assert seen == [("user", "content")]


def test_options_are_passed_through(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int]] = []
    rows = [_row(1, _voice()), _row(2, _voice(b117=126)), _row(3, _voice(b117=125))]
    report = similarity.find_similar(
        rows, limit=1, min_score=0.0, progress=lambda d, t: calls.append((d, t))
    )
    assert (len(report.pairs), report.truncated) == (1, 2)
    assert calls == [(1, 3), (2, 3), (3, 3)]
    cancelled = similarity.find_similar(rows, cancel=lambda: True)
    assert cancelled.cancelled is True


def test_a_short_record_is_refused() -> None:
    with pytest.raises(ValueError, match="a voice record is 206 bytes"):
        similarity.compare_voices(b"\x00" * 10, _voice())


def test_the_module_keeps_no_copy_of_the_engine() -> None:
    source = inspect.getsource(similarity)
    for name in (
        "class Difference",
        "class SimilarPair",
        "class SimilarityReport",
        "def _score_pair",
        "def _bucket_voices",
        "def _report",
        "_UNMAPPED_OFFSETS",
    ):
        assert name not in source
    assert similarity.__all__ == [
        "DEFAULT_LIMIT",
        "DEFAULT_MIN_SCORE",
        "Difference",
        "SimilarHit",
        "SimilarIndex",
        "SimilarPair",
        "SimilarityReport",
        "compare_voices",
        "find_similar",
        "wave_key",
    ]
