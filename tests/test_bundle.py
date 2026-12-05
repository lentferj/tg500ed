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

"""Reference decoding and rewriting for performance and multi records."""

from __future__ import annotations

import pytest

from tg500 import bundle, dumps, model

# = (bank index, memory, voice number, switch)
Layer = tuple[int, int, int, bool]


def performance(*layers: Layer) -> bytes:
    data = bytearray(256)
    for position, (index, memory, number, switch) in enumerate(layers, start=1):
        bindings = model.PERF_BINDINGS[position]
        bindings.binding("layer_memory_bank").set(data, index)
        bindings.binding("layer_memory").set(data, memory)
        bindings.binding("layer_voice_number").set(data, number)
        bindings.binding("layer_switch").set(data, int(switch))
    return bytes(data)


def multi(*parts: tuple[int, int, int, bool, bool]) -> bytes:
    data = bytearray(254)
    for position, (index, memory, number, select, switch) in enumerate(parts, start=1):
        bindings = model.MULTI_BINDINGS[position]
        bindings.binding("inst_memory_bank").set(data, index)
        bindings.binding("inst_memory").set(data, memory)
        bindings.binding("inst_voice_number").set(data, number)
        bindings.binding("inst_v_p_select").set(data, int(select))
        bindings.binding("inst_switch").set(data, int(switch))
    return bytes(data)


def test_performance_references_decode_sy85_source_banks() -> None:
    data = performance((0, 0, 3, True), (1, 1, 4, True), (3, 0, 5, False))
    refs = bundle.performance_references(data, bundle.PROFILE_SY85)
    assert [(ref.bank, ref.number, ref.active, ref.position) for ref in refs] == [
        ("voice1", 3, True, 1),
        ("pre2-voices", 4, True, 2),
        ("voice4", 5, False, 3),
        ("voice1", 0, False, 4),
    ]


def test_performance_references_decode_tg500_banks() -> None:
    data = performance((1, 0, 7, True), (2, 0, 8, True), (0, 1, 9, True))
    refs = bundle.performance_references(data, bundle.PROFILE_TG500)
    assert [ref.bank for ref in refs[:3]] == [
        "int2-voices",
        "card1-voices",
        "pre1-voices",
    ]


def test_rewrite_performance_maps_only_the_listed_reference() -> None:
    data = performance((0, 0, 3, True), (0, 0, 4, True))
    rewritten = bundle.rewrite_performance(
        data, {("voice1", 3): ("int1-voices", 10)}, bundle.PROFILE_SY85
    )
    refs = bundle.performance_references(rewritten, bundle.PROFILE_TG500)
    assert (refs[0].bank, refs[0].number) == ("int1-voices", 10)
    assert (refs[1].bank, refs[1].number) == ("int1-voices", 4)


def test_rewrite_keeps_the_layer_switch() -> None:
    data = performance((0, 0, 3, False))
    rewritten = bundle.rewrite_performance(
        data, {("voice1", 3): ("int1-voices", 3)}, bundle.PROFILE_SY85
    )
    assert not bundle.performance_references(rewritten)[0].active


def test_multi_references_decode_voice_and_performance_parts() -> None:
    data = multi((0, 0, 5, False, True), (1, 1, 6, True, True))
    refs = bundle.multi_references(data, bundle.PROFILE_TG500)
    assert (refs[0].kind, refs[0].bank, refs[0].number) == (
        "performance",
        "int1-performances",
        5,
    )
    assert (refs[1].kind, refs[1].bank, refs[1].number) == (
        "voice",
        "card2-voices",
        6,
    )


def test_rewrite_multi_maps_a_performance_part() -> None:
    data = multi((0, 0, 5, False, True))
    rewritten = bundle.rewrite_multi(
        data, {("int1-performances", 5): ("pre2-performances", 9)}
    )
    ref = bundle.multi_references(rewritten)[0]
    assert (ref.kind, ref.bank, ref.number) == ("performance", "pre2-performances", 9)


def test_reference_mask_runs_cover_each_pointer() -> None:
    perf = bundle.reference_mask_runs(dumps.PERFORMANCE)
    assert perf[:4] == ((84 * 8, 8), (85 * 8, 8), (86 * 8, 8), (87 * 8, 7))
    assert len(perf) == 16
    poly = bundle.reference_mask_runs(dumps.MULTI)
    assert poly[:4] == ((94 * 8, 8), (95 * 8, 8), (96 * 8, 8), (97 * 8, 6))
    assert len(poly) == 64
    assert bundle.reference_mask_runs(dumps.VOICE) == ()


def test_a_performance_layer_cannot_reach_card3() -> None:
    with pytest.raises(ValueError, match="cannot reach"):
        bundle.rewrite_performance(
            performance((0, 0, 3, True)),
            {("voice1", 3): ("card3-voices", 3)},
            bundle.PROFILE_SY85,
        )
