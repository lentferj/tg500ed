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

"""References and rewrites for the TG500's layered records.

A performance points at up to four voices and a multi points at up to sixteen
performances or voices.  Those pointers are part of an import, not part of the
record's own sound: the importer resolves the closure, assigns destination
slots, and rewrites every pointer to the final address.

The field offsets are :mod:`tg500.model`'s bindings, which are themselves
built from :mod:`tg500.params`.  Nothing here re-types a byte offset: the
stride constants are the record layout's (43 bytes per performance layer, 10
per multi part), and the field names are the manual's.
"""

from __future__ import annotations

from dataclasses import dataclass

from tg500 import banks, dumps, model

__all__ = [
    "MULTI_PARTS",
    "MULTI_PART_STRIDE",
    "PERF_LAYERS",
    "PERF_LAYER_STRIDE",
    "PROFILE_SY85",
    "PROFILE_TG500",
    "Reference",
    "bank_exists",
    "multi_references",
    "performance_references",
    "reference_mask_runs",
    "rewrite_multi",
    "rewrite_performance",
]

#: The two source conventions this module understands.
PROFILE_SY85 = "sy85"
PROFILE_TG500 = "tg500"

#: One performance layer occupies 43 payload bytes; one multi part 10.
PERF_LAYER_STRIDE = 43
MULTI_PART_STRIDE = 10
PERF_LAYERS = 4
MULTI_PARTS = 16

_VOICE = dumps.VOICE
_PERFORMANCE = dumps.PERFORMANCE


@dataclass(frozen=True)
class Reference:
    """One layer's or part's pointer, before a destination is assigned."""

    kind: str
    bank: str
    number: int
    active: bool
    position: int


def _sy85_bank(kind: str, memory: int, index: int) -> str:
    """A `.G01` source bank key, or a named external group.

    An SY85 `.G01` stores internal voices as ``voice1``..``voice4`` and its
    performances as ``perf1``/``perf2``.  A layer or part that points at a
    preset or card bank is not in the container; the key still names the
    group so the caller can report it as an external dependency.
    """
    if memory == 0:
        if kind == _VOICE:
            return f"voice{index + 1}"
        return f"perf{index + 1}"
    group = "pre" if memory == 1 else "card"
    suffix = "voices" if kind == _VOICE else "performances"
    return f"{group}{index + 1}-{suffix}"


def _tg500_performance_bank(kind: str, memory: int, index: int) -> str:
    """A TG500 performance layer's target bank key.

    A performance layer has one memory bit: ``0`` is the mixed
    int/card group (Int1, Int2, Card1, Card2) and ``1`` is Pre1..Pre4.
    """
    if memory == 1:
        suffix = "voices" if kind == _VOICE else "performances"
        return f"pre{index + 1}-{suffix}"
    if kind == _VOICE:
        return ("int1-voices", "int2-voices", "card1-voices", "card2-voices")[index]
    return (
        "int1-performances",
        "int2-performances",
        "card1-performances",
        "card2-performances",
    )[index]


def _tg500_multi_bank(kind: str, memory: int, index: int) -> str:
    """A TG500 multi part's target bank key: int, card or pre."""
    group = {0: "int", 1: "card", 2: "pre"}.get(memory, "pre")
    suffix = "voices" if kind == _VOICE else "performances"
    return f"{group}{index + 1}-{suffix}"


def _reference_bank(profile: str, kind: str, memory: int, index: int) -> str:
    if profile == PROFILE_SY85:
        return _sy85_bank(kind, memory, index)
    return _tg500_performance_bank(kind, memory, index)


def performance_references(
    data: bytes, profile: str = PROFILE_TG500
) -> tuple[Reference, ...]:
    """The four layer pointers of one 256-byte performance payload."""
    refs: list[Reference] = []
    for position in range(1, PERF_LAYERS + 1):
        bindings = model.PERF_BINDINGS[position]
        index = bindings.get(data, "layer_memory_bank")
        memory = bindings.get(data, "layer_memory")
        number = bindings.get(data, "layer_voice_number")
        active = bool(bindings.get(data, "layer_switch"))
        refs.append(
            Reference(
                kind=_VOICE,
                bank=_reference_bank(profile, _VOICE, memory, index),
                number=number,
                active=active,
                position=position,
            )
        )
    return tuple(refs)


def multi_references(
    data: bytes, profile: str = PROFILE_TG500
) -> tuple[Reference, ...]:
    """The sixteen part pointers of one 254-byte multi payload."""
    refs: list[Reference] = []
    for position in range(1, MULTI_PARTS + 1):
        bindings = model.MULTI_BINDINGS[position]
        index = bindings.get(data, "inst_memory_bank")
        memory = bindings.get(data, "inst_memory")
        number = bindings.get(data, "inst_voice_number")
        select = bindings.get(data, "inst_v_p_select")
        active = bool(bindings.get(data, "inst_switch"))
        kind = _PERFORMANCE if select == 0 else _VOICE
        if profile == PROFILE_SY85:
            bank = _sy85_bank(kind, memory, index)
        else:
            bank = _tg500_multi_bank(kind, memory, index)
        refs.append(
            Reference(
                kind=kind,
                bank=bank,
                number=number,
                active=active,
                position=position,
            )
        )
    return tuple(refs)


def _performance_encoding(bank: str) -> tuple[int, int]:
    """``(index, memory)`` for a performance layer's target voice bank."""
    group, _, suffix = bank.partition("-")
    if suffix != "voices":
        raise ValueError(f"not a voice bank: {bank!r}")
    number = int(group[-1])
    prefix = group[:-1]
    if prefix == "pre":
        return number - 1, 1
    if prefix == "int":
        if number <= 2:
            return number - 1, 0
        raise ValueError(f"a performance layer cannot reach {bank!r}")
    if prefix == "card":
        if number <= 2:
            return number + 1, 0
        raise ValueError(f"a performance layer cannot reach {bank!r}")
    raise ValueError(f"unknown voice bank {bank!r}")


def _multi_encoding(kind: str, bank: str) -> tuple[int, int]:
    """``(index, memory)`` for a multi part's target bank."""
    group, _, suffix = bank.partition("-")
    expected = "voices" if kind == _VOICE else "performances"
    if suffix != expected:
        raise ValueError(f"{bank!r} is not a {kind} bank")
    number = int(group[-1])
    prefix = group[:-1]
    memory = {"int": 0, "card": 1, "pre": 2}[prefix]
    return number - 1, memory


def _mapping(
    mapping: dict[tuple[str, int], tuple[str, int]] | None,
    reference: Reference,
) -> tuple[str, int] | None:
    if mapping is None:
        return None
    return mapping.get((reference.bank, reference.number))


def rewrite_performance(
    data: bytes,
    mapping: dict[tuple[str, int], tuple[str, int]] | None,
    profile: str = PROFILE_TG500,
) -> bytes:
    """Rewrite a performance's layer pointers through ``mapping``.

    Keys are ``(source bank, source number)``; values are
    ``(target bank, target number)``.  A pointer with no entry is left alone,
    which is how an external preset/card voice stays visible instead of being
    silently redirected.
    """
    out = bytearray(data)
    for reference in performance_references(data, profile):
        target = _mapping(mapping, reference)
        if target is None:
            continue
        target_bank, target_number = target
        index, memory = _performance_encoding(target_bank)
        bindings = model.PERF_BINDINGS[reference.position]
        bindings.binding("layer_memory_bank").set(out, index)
        bindings.binding("layer_memory").set(out, memory)
        bindings.binding("layer_voice_number").set(out, target_number)
    return bytes(out)


def rewrite_multi(
    data: bytes,
    mapping: dict[tuple[str, int], tuple[str, int]] | None,
    profile: str = PROFILE_TG500,
) -> bytes:
    """Rewrite a multi's part pointers through ``mapping``."""
    out = bytearray(data)
    for reference in multi_references(data, profile):
        target = _mapping(mapping, reference)
        if target is None:
            continue
        target_bank, target_number = target
        index, memory = _multi_encoding(reference.kind, target_bank)
        bindings = model.MULTI_BINDINGS[reference.position]
        bindings.binding("inst_memory_bank").set(out, index)
        bindings.binding("inst_memory").set(out, memory)
        bindings.binding("inst_voice_number").set(out, target_number)
    return bytes(out)


def reference_mask_runs(kind: str) -> tuple[tuple[int, int], ...]:
    """Bit runs a performance/multi fingerprint must ignore.

    The runs are the bank pair and the low payload-number bits of each
    pointer; the switches and the v/p select bit stay significant.  Bit
    offsets are absolute, the shape :class:`vinsynlib.syxdb.Mask` wants.
    """
    if kind == _PERFORMANCE:
        runs: list[tuple[int, int]] = []
        for position in range(PERF_LAYERS):
            base = 84 + position * PERF_LAYER_STRIDE
            runs.extend(
                (
                    (base * 8, 8),
                    ((base + 1) * 8, 8),
                    ((base + 2) * 8, 8),
                    ((base + 3) * 8, 7),
                )
            )
        return tuple(runs)
    if kind == dumps.MULTI:
        runs = []
        for position in range(MULTI_PARTS):
            base = 94 + position * MULTI_PART_STRIDE
            runs.extend(
                (
                    (base * 8, 8),
                    ((base + 1) * 8, 8),
                    ((base + 2) * 8, 8),
                    ((base + 3) * 8, 6),
                )
            )
        return tuple(runs)
    return ()


def bank_exists(profile: banks.Profile, key: str) -> bool:
    """Whether ``profile`` has a bank named ``key``."""
    try:
        banks.bank(profile, key)
    except KeyError:
        return False
    return True
