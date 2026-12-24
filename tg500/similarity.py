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
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass, field

from tg500 import dumps, model, sampleplan

__all__ = [
    "DEFAULT_LIMIT",
    "DEFAULT_MIN_SCORE",
    "Difference",
    "SimilarPair",
    "SimilarityReport",
    "compare_voices",
    "find_similar",
    "wave_key",
]

#: Pairs scoring below this are not reported unless the caller asks.
DEFAULT_MIN_SCORE = 75.0

#: The most pairs a report keeps, best first.
DEFAULT_LIMIT = 500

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


def _build_plan() -> tuple[tuple[_Plan, ...], frozenset[int]]:
    pages: dict[int, str] = {}
    for page, indexes in model.VOICE_PAGE_INDEXES.items():
        for index in indexes:
            pages[index] = page
    plans: list[_Plan] = []
    covered: set[int] = set()
    for index, binding in enumerate(model.VOICE_BINDINGS.bindings):
        covered.add(binding.offset)
        if binding.offset_hi is not None:
            covered.add(binding.offset_hi)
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
    name_bytes = range(dumps.NAME_OFFSET, dumps.NAME_OFFSET + dumps.NAME_LENGTH)
    covered.update(name_bytes)
    covered.update(_IDENTITY_OFFSETS)
    return tuple(plans), frozenset(covered)


_PLANS, _COVERED = _build_plan()

#: Offsets no parameter row describes; a difference there is still counted.
_UNMAPPED_OFFSETS = tuple(
    offset for offset in range(_VOICE_BYTES) if offset not in _COVERED
)

#: Bytes that never count toward a difference: the name and the wave identity.
_IGNORED_OFFSETS = (
    *range(dumps.NAME_OFFSET, dumps.NAME_OFFSET + dumps.NAME_LENGTH),
    *sorted(_IDENTITY_OFFSETS),
)


@dataclass(frozen=True)
class Difference:
    """One parameter that differs between two voices."""

    page: str
    name: str
    a: str
    b: str
    weight: float
    #: True when either value is outside what the manual allows.
    invalid: bool = False

    def text(self) -> str:
        suffix = " (out of range)" if self.invalid else ""
        return f"{self.name}: {self.a} → {self.b}{suffix}"


@dataclass(frozen=True)
class SimilarPair:
    """Two voices that probably sound alike, and why they are not identical."""

    a: object
    b: object
    score: float
    distance: float
    differences: tuple[Difference, ...] = field(default_factory=tuple)

    @property
    def reason(self) -> str:
        """The heaviest changes in one line."""
        ordered = sorted(self.differences, key=lambda d: -d.weight)
        shown = [d.text() for d in ordered[:2]]
        more = len(ordered) - len(shown)
        if more > 0:
            shown.append(f"+{more} more")
        return "; ".join(shown) if shown else "no parameter differs"

    @property
    def has_invalid(self) -> bool:
        return any(d.invalid for d in self.differences)


@dataclass(frozen=True)
class SimilarityReport:
    """The outcome of one scan."""

    pairs: tuple[SimilarPair, ...] = ()
    #: Voices compared.
    scanned: int = 0
    #: Voices left out because their wave could not be verified.
    unverified: int = 0
    #: Pairs scoring above the cutoff that did not fit the limit.
    truncated: int = 0
    cancelled: bool = False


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


def _cost(plan: _Plan, a: int, b: int, invalid: bool) -> float:
    if invalid or plan.categorical:
        return plan.weight
    moved = min(1.0, abs(a - b) / plan.span)
    return plan.weight * (_CHANGE_FLOOR + (1.0 - _CHANGE_FLOOR) * moved)


def _label(page: str, name: str) -> str:
    """A parameter's name with its page, where the name alone is ambiguous.

    ``rate1`` exists on the AEG, the filter and the PEG pages, and ``wave``
    on the LFO page is not the oscillator's wave.
    """
    if page in ("osc", "aeg", "filter", "peg", "lfo"):
        return f"{page} {name}"
    return name


def compare_voices(a: bytes, b: bytes) -> tuple[float, tuple[Difference, ...]]:
    """The weighted distance between two voice records and what differs.

    The name and the wave identity are not compared; the caller has already
    decided the two share a waveform.
    """
    if len(a) != _VOICE_BYTES or len(b) != _VOICE_BYTES:
        raise ValueError(f"a voice record is {_VOICE_BYTES} bytes")
    differences: list[Difference] = []
    distance = 0.0
    for plan in _PLANS:
        binding = plan.binding
        value_a, bad_a = _value(binding, a)
        value_b, bad_b = _value(binding, b)
        if value_a == value_b and bad_a == bad_b:
            continue
        cost = _cost(plan, value_a, value_b, bad_a or bad_b)
        distance += cost
        differences.append(
            Difference(
                page=plan.page,
                name=_label(plan.page, binding.param.name),
                a=f"invalid ({value_a})" if bad_a else str(value_a),
                b=f"invalid ({value_b})" if bad_b else str(value_b),
                weight=cost,
                invalid=bad_a or bad_b,
            )
        )
    for offset in _UNMAPPED_OFFSETS:
        if a[offset] != b[offset]:
            distance += _UNMAPPED_WEIGHT
            differences.append(
                Difference(
                    page="other",
                    name=f"byte {offset}",
                    a=str(a[offset]),
                    b=str(b[offset]),
                    weight=_UNMAPPED_WEIGHT,
                )
            )
    return distance, tuple(differences)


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


def _masked(data: bytes) -> int:
    """The record as an integer with the ignored bytes cleared."""
    buffer = bytearray(data)
    for offset in _IGNORED_OFFSETS:
        buffer[offset] = 0
    return int.from_bytes(buffer, "big")


def _differing_bytes(a: int, b: int) -> int:
    xor = (a ^ b).to_bytes(_VOICE_BYTES, "big")
    return _VOICE_BYTES - xor.count(0)


def _bucket_voices(
    rows: Iterable[object], resolve_user_wave: WaveResolver | None
) -> tuple[dict[Hashable, list[tuple[object, bytes, int]]], int, int]:
    """Group voices by the waveform they play: ``(buckets, scanned, unverified)``."""
    buckets: dict[Hashable, list[tuple[object, bytes, int]]] = {}
    unverified = 0
    scanned = 0
    for row in rows:
        if getattr(row, "kind", None) != dumps.VOICE:
            continue
        data = bytes(row.record)  # type: ignore[attr-defined]
        if len(data) != _VOICE_BYTES:
            continue
        key = wave_key(row, resolve_user_wave)
        if key is None:
            unverified += 1
            continue
        scanned += 1
        buckets.setdefault(key, []).append((row, data, _masked(data)))
    return buckets, scanned, unverified


def _score_pair(
    first: tuple[object, bytes, int],
    second: tuple[object, bytes, int],
    min_score: float,
) -> SimilarPair | None:
    """One candidate pair's result, or ``None`` when it is not reported."""
    row_a, data_a, int_a = first
    row_b, data_b, int_b = second
    # A silent voice is not similar to an audible one, it is muted.
    if (data_a[_TOTAL_LEVEL_OFFSET] == 0) != (data_b[_TOTAL_LEVEL_OFFSET] == 0):
        return None
    if _same_exact_sound(row_a, row_b):
        return None
    if _differing_bytes(int_a, int_b) > _MAX_DIFFERING_BYTES:
        return None
    distance, differences = compare_voices(data_a, data_b)
    score = max(0.0, 100.0 - distance)
    if score < min_score:
        return None
    ordered = sorted((row_a, row_b), key=lambda r: r.id)  # type: ignore[attr-defined]
    return SimilarPair(ordered[0], ordered[1], score, distance, differences)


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
    buckets, scanned, unverified = _bucket_voices(rows, resolve_user_wave)
    total = sum(len(members) for members in buckets.values())
    done = 0
    found: list[SimilarPair] = []
    for members in buckets.values():
        for index, first in enumerate(members):
            if cancel is not None and cancel():
                return _report(found, scanned, unverified, limit, cancelled=True)
            done += 1
            if progress is not None:
                progress(done, total)
            for second in members[index + 1 :]:
                pair = _score_pair(first, second, min_score)
                if pair is not None:
                    found.append(pair)
    return _report(found, scanned, unverified, limit, cancelled=False)


def _same_exact_sound(a: object, b: object) -> bool:
    """Whether the exact duplicate check already pairs these two rows."""
    digest = getattr(a, "sound_digest", None)
    return bool(digest) and digest == getattr(b, "sound_digest", None)


def _report(
    found: Sequence[SimilarPair],
    scanned: int,
    unverified: int,
    limit: int,
    *,
    cancelled: bool,
) -> SimilarityReport:
    ordered = sorted(
        found,
        key=lambda p: (-p.score, p.a.id, p.b.id),  # type: ignore[attr-defined]
    )
    kept = ordered[: max(0, limit)]
    return SimilarityReport(
        pairs=tuple(kept),
        scanned=scanned,
        unverified=unverified,
        truncated=len(ordered) - len(kept),
        cancelled=cancelled,
    )
