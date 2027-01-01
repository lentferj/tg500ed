# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""Find voices that are "probably the same sound", for review only.

Exact duplicate detection (:mod:`tg500.syxdb`) hashes everything but the name
and the effects, so a voice whose total level or one controller range was
nudged is a different sound to it.  Those near-misses are what this module
ranks.  It never decides anything: it returns scored pairs and the reasons,
and the caller shows them to a person.

Candidates must share a waveform, because two voices playing different waves
are different sounds however similar their parameters:

* preset waves (banks pre1/pre2) are identified by bank and wave number;
* card waves also need the same card bank and card ID;
* user-RAM waves are identified by the *content* of the waveform (its sample,
  keymap and pitch digests), never by the slot number, which means different
  things on different source disks.  A voice whose content cannot be resolved
  is counted as unverified and left out rather than guessed at.

Within a waveform, a pair's distance is a weighted sum over the voice's
parameters, read through the same bindings the editor uses so a two-byte
parameter counts once and two settings packed in one byte count separately.
Pitch, envelope and filter settings weigh more than a level or a controller
range.  The score is ``100 - distance`` clamped at zero: a ranking out of 100,
not a probability.

The name and the wave-identity bytes are ignored, a voice with total level 0
is never paired with an audible one (it is silent, not similar), and pairs the
exact duplicate check already reports are left to it.

The engine is ``vinsynlib.similarity``; this module supplies the TG500's half
(field table through the editor's bindings, page weights, ignored bytes,
silent-voice rule, waveform bucket) as one ``SimilaritySpec``; differences read
from the lower library id to the higher.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass
from functools import partial

from tg500 import dumps, model, sampleplan
from vinsynlib import similarity as _engine
from vinsynlib.similarity import (
    DEFAULT_LIMIT,
    DEFAULT_MIN_SCORE,
    Difference,
    SimilarityReport,
    SimilarPair,
)

__all__ = [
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

#: Pairs that differ in more bytes than this are dropped before any scoring.
_MAX_DIFFERING_BYTES = 60

#: The bytes that name the wave; compared as an identity, never as a parameter.
#: Wave card bank (81), card ID (82-83), memory bank (119), wave number
#: (120-121).
_IDENTITY_OFFSETS = frozenset({81, 82, 83, 119, 120, 121})
_CARD_BANK_OFFSET = 81
_CARD_ID_OFFSETS = (82, 83)

#: The voice total level byte; zero means the voice makes no sound.
_TOTAL_LEVEL_OFFSET = 117

#: How much a changed parameter costs, by Voice Edit page.
_PAGE_WEIGHTS: dict[str, float] = {
    "common": 1.0,
    "osc": 8.0,
    "aeg": 5.0,
    "filter": 5.0,
    "peg": 6.0,
    "lfo": 3.0,
    "ctrl": 1.5,
    "effect": 1.0,
}

#: What a byte no parameter row describes costs when it differs.
_UNMAPPED_WEIGHT = 0.5

#: A change always costs at least this share of the parameter's weight; the
#: rest scales with how far the value moved.
_CHANGE_FLOOR = 0.35

#: A parameter with this few steps is a choice, not a quantity, so any change
#: costs its full weight.
_CATEGORICAL_SPAN = 7

#: A voice record's width.
_VOICE_BYTES = 206

WaveResolver = Callable[[object, "sampleplan.VoiceWave"], Hashable | None]


@dataclass(frozen=True)
class _Plan:
    """One parameter's comparison recipe."""

    binding: model.Binding
    page: str
    weight: float
    span: int
    categorical: bool


def _build_plan() -> tuple[_Plan, ...]:
    pages: dict[int, str] = {}
    for page, indexes in model.VOICE_PAGE_INDEXES.items():
        for index in indexes:
            pages[index] = page
    plans: list[_Plan] = []
    for index, binding in enumerate(model.VOICE_BINDINGS.bindings):
        if binding.offset in _IDENTITY_OFFSETS or binding.offset_hi in (
            _IDENTITY_OFFSETS
        ):
            continue
        page = pages.get(index, "ctrl")
        documented = binding.documented_range()
        if documented is not None and documented[1] > documented[0]:
            span = documented[1] - documented[0]
        else:
            low, high = model.scheme_range(binding.encoding, binding.width)
            span = max(1, high - low)
        plans.append(
            _Plan(
                binding=binding,
                page=page,
                weight=_PAGE_WEIGHTS.get(page, 1.0),
                span=span,
                categorical=span <= _CATEGORICAL_SPAN,
            )
        )
    return tuple(plans)


_PLANS = _build_plan()

#: Bytes that never count toward a difference: the name and the wave identity.
_IGNORED_OFFSETS = (
    *range(dumps.NAME_OFFSET, dumps.NAME_OFFSET + dumps.NAME_LENGTH),
    *sorted(_IDENTITY_OFFSETS),
)


def _wire(binding: model.Binding, data: bytes) -> int:
    if binding.offset_hi is None:
        combined = data[binding.offset]
    else:
        combined = (data[binding.offset] << 7) | data[binding.offset_hi]
    return (combined >> binding.shift) & ((1 << binding.width) - 1)


def _value(binding: model.Binding, data: bytes) -> tuple[int, bool]:
    """The decoded value, or the raw wire value flagged invalid."""
    try:
        return binding.get(data), False
    except ValueError:
        return _wire(binding, data), True


def _label(page: str, name: str) -> str:
    """A parameter's name with its page, where the name alone is ambiguous.

    ``rate1`` exists on the AEG, the filter and the PEG pages, and ``wave``
    on the LFO page is not the oscillator's wave.
    """
    if page in ("osc", "aeg", "filter", "peg", "lfo"):
        return f"{page} {name}"
    return name


def wave_key(
    row: object,
    resolve_user_wave: WaveResolver | None = None,
) -> Hashable | None:
    """What waveform a voice plays, or ``None`` when that cannot be verified."""
    data = bytes(row.record)  # type: ignore[attr-defined]
    try:
        wave = sampleplan.parse_voice_wave(data)
    except sampleplan.SamplePlanError:
        return None
    if wave.bank == sampleplan.VOICE_WAVE_USER_BANK:
        if resolve_user_wave is None:
            return None
        content = resolve_user_wave(row, wave)
        return None if content is None else ("user", content)
    if wave.bank == 2:  # card: the wave only means something on its card
        card_id = (data[_CARD_ID_OFFSETS[0]] << 7) | data[_CARD_ID_OFFSETS[1]]
        return ("card", data[_CARD_BANK_OFFSET], card_id, wave.number)
    return ("pre", wave.bank, wave.number)


def _incompatible(a: bytes, b: bytes) -> bool:
    """A silent voice is not similar to an audible one, it is muted."""
    return (a[_TOTAL_LEVEL_OFFSET] == 0) != (b[_TOTAL_LEVEL_OFFSET] == 0)


def _offsets(binding: model.Binding) -> tuple[int, ...]:
    if binding.offset_hi is None:
        return (binding.offset,)
    return (binding.offset, binding.offset_hi)


_FIELDS: tuple[_engine.Field, ...] = tuple(
    _engine.Field(
        name=_label(plan.page, plan.binding.param.name),
        page=plan.page,
        weight=plan.weight,
        span=plan.span,
        categorical=plan.categorical,
        get=partial(_value, plan.binding),
        offsets=_offsets(plan.binding),
    )
    for plan in _PLANS
)


def _voice_spec(resolve_user_wave: WaveResolver | None) -> _engine.SimilaritySpec:
    return _engine.SimilaritySpec(
        kind=dumps.VOICE,
        record_bytes=_VOICE_BYTES,
        bucket_key=lambda row: wave_key(row, resolve_user_wave),
        fields=_FIELDS,
        ignored_offsets=frozenset(_IGNORED_OFFSETS),
        incompatible=_incompatible,
        unmapped_weight=_UNMAPPED_WEIGHT,
        change_floor=_CHANGE_FLOOR,
        max_differing_bytes=_MAX_DIFFERING_BYTES,
    )


def compare_voices(a: bytes, b: bytes) -> tuple[float, tuple[Difference, ...]]:
    """The weighted distance between two voice records and what differs.

    The name and the wave identity are not compared; the caller has already
    decided the two share a waveform.
    """
    return _engine.compare(a, b, _voice_spec(None))


@dataclass(frozen=True)
class SimilarHit:
    """The closest indexed voice to a probe, and its score out of 100."""

    row: object
    score: float


class SimilarIndex:
    """Voices to check single incoming records against, one bucket per wave.

    :func:`find_similar` ranks every pair of a set of rows; an import needs
    the other question -- is *this* record close to anything already kept?
    The rules are the same: only voices sharing a waveform are compared, a
    silent voice never matches an audible one, a pair with the same
    ``sound_digest`` is left to the exact duplicate check, a pair differing
    in more bytes than the scan allows is not scored, and the score is
    ``100 - distance`` clamped at zero.  Rows are read through ``kind``,
    ``record`` and ``sound_digest``.
    """

    def __init__(
        self,
        rows: Iterable[object] = (),
        *,
        resolve_user_wave: WaveResolver | None = None,
    ) -> None:
        self._spec = _voice_spec(resolve_user_wave)
        self._buckets: dict[Hashable, list[tuple[object, bytes]]] = {}
        for row in rows:
            self.add(row)

    def key(self, row: object) -> Hashable | None:
        """The row's waveform bucket; ``None`` for a non-voice or unverified."""
        if getattr(row, "kind", None) != dumps.VOICE:
            return None
        if len(bytes(row.record)) != _VOICE_BYTES:  # type: ignore[attr-defined]
            return None
        return self._spec.bucket_key(row)

    def add(self, row: object) -> bool:
        """Index ``row``; ``False`` when it has no verifiable bucket."""
        key = self.key(row)
        if key is None:
            return False
        data = bytes(row.record)  # type: ignore[attr-defined]
        self._buckets.setdefault(key, []).append((row, data))
        return True

    def discard(self, row: object) -> None:
        """Forget ``row`` (compared by identity) if it was indexed."""
        key = self.key(row)
        members = self._buckets.get(key) if key is not None else None
        if members:
            members[:] = [item for item in members if item[0] is not row]

    def best_match(self, row: object, *, min_score: float) -> SimilarHit | None:
        """The highest-scoring indexed voice at or above ``min_score``."""
        key = self.key(row)
        if key is None:
            return None
        data = bytes(row.record)  # type: ignore[attr-defined]
        digest = getattr(row, "sound_digest", "")
        spec = self._spec
        best: SimilarHit | None = None
        for other, other_data in self._buckets.get(key, ()):
            if digest and digest == getattr(other, "sound_digest", ""):
                continue
            if spec.incompatible(data, other_data):
                continue
            differing = sum(
                1
                for offset in range(_VOICE_BYTES)
                if offset not in spec.ignored_offsets
                and data[offset] != other_data[offset]
            )
            if differing > _MAX_DIFFERING_BYTES:
                continue
            distance, _differences = _engine.compare(data, other_data, spec)
            score = max(0.0, 100.0 - distance)
            if score >= min_score and (best is None or score > best.score):
                best = SimilarHit(other, score)
        return best


def find_similar(  # noqa: PLR0913 -- the scan options are the call contract
    rows: Iterable[object],
    *,
    resolve_user_wave: WaveResolver | None = None,
    min_score: float = DEFAULT_MIN_SCORE,
    limit: int = DEFAULT_LIMIT,
    cancel: Callable[[], bool] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> SimilarityReport:
    """Rank pairs of voices that probably sound alike.

    ``rows`` are library rows (``id``, ``kind``, ``record`` and
    ``sound_digest`` are read); anything that is not a voice is ignored.
    ``cancel`` is polled between voices and a true answer returns what has
    been found so far with ``cancelled`` set.  ``progress(done, total)`` is
    called as voices are compared.  Nothing is written anywhere.
    """
    return _engine.find_similar(
        rows,
        _voice_spec(resolve_user_wave),
        min_score=min_score,
        limit=limit,
        cancel=cancel,
        progress=progress,
    )
