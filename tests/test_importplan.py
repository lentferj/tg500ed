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

"""The import planner: closure, destination choice and pointer rewriting."""

from __future__ import annotations

import pytest

from tg500 import banks, bundle, dumps, importplan, model, sampleplan
from tg500.importer import ImportSource, SourceRecord


def voice(name: str, number: int = 0, bank: str = "voice1") -> SourceRecord:
    data = bytearray(206)
    data[0] = (sum(name.encode()) + number + len(bank)) & 0x7F
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return SourceRecord(
        index=number,
        kind=dumps.VOICE,
        name=name,
        raw=bytes(data),
        fmt=dumps.FMT_VOICE,
        mt=None,
        mn=number,
        device=None,
        source_bank=bank,
        source_profile="sy85",
    )


def performance(
    name: str,
    refs: tuple[tuple[int, int, int, bool], ...],
    number: int = 0,
    bank: str = "perf1",
) -> SourceRecord:
    data = bytearray(256)
    for position, (index, memory, target, switch) in enumerate(refs, start=1):
        bindings = model.PERF_BINDINGS[position]
        bindings.binding("layer_memory_bank").set(data, index)
        bindings.binding("layer_memory").set(data, memory)
        bindings.binding("layer_voice_number").set(data, target)
        bindings.binding("layer_switch").set(data, int(switch))
    return SourceRecord(
        index=number,
        kind=dumps.PERFORMANCE,
        name=name,
        raw=bytes(data),
        fmt=dumps.FMT_PERF,
        mt=None,
        mn=number,
        device=None,
        source_bank=bank,
        source_profile="sy85",
    )


def source(*records: SourceRecord) -> ImportSource:
    return ImportSource(
        path="synthetic.g01",
        container="g01",
        records=tuple(records),
        device=None,
    )


def empty() -> importplan.Destination:
    return importplan.Destination.from_profile(banks.TG500, {})


def _user_voice(name: str, number: int = 0, wave: int = 0) -> SourceRecord:
    record = voice(name, number)
    data = bytearray(record.raw)
    data[sampleplan.VOICE_WAVE_BANK_OFFSET] = sampleplan.VOICE_WAVE_USER_BANK
    data[sampleplan.VOICE_WAVE_NUMBER_OFFSET] = (wave >> 7) & 0x7F
    data[sampleplan.VOICE_WAVE_NUMBER_OFFSET + 1] = wave & 0x7F
    from dataclasses import replace

    return replace(record, raw=bytes(data))


def test_apply_wave_remaps_rewrites_only_user_bank_voices() -> None:
    image = source(_user_voice("User", 0, wave=1), voice("Preset", 1))
    plan = importplan.Planner(image, empty()).plan_bank("voice1", "int1-voices")

    assert importplan.unresolved_voice_waves(plan, {}) == (("voice1", 0, 1),)
    assert importplan.unresolved_voice_waves(plan, {1: 9}) == ()
    remapped = importplan.apply_wave_remaps(plan, {1: 9})

    assert sampleplan.parse_voice_wave(remapped.steps[0].data) == (
        sampleplan.VoiceWave(sampleplan.VOICE_WAVE_USER_BANK, 9)
    )
    assert remapped.steps[1].data == plan.steps[1].data


def test_whole_voice_bank_keeps_the_slot_numbers() -> None:
    image = source(voice("One", 0), voice("Two", 1))
    plan = importplan.Planner(image, empty()).plan_bank("voice1", "int1-voices")
    assert [(step.kind, step.target.bank, step.target.slot) for step in plan.steps] == [
        ("voice", "int1-voices", 0),
        ("voice", "int1-voices", 1),
    ]
    assert all(step.root for step in plan.steps)


def test_a_performance_pulls_in_its_active_voice() -> None:
    image = source(voice("Dep", 3), performance("Root", ((0, 0, 3, True),)))
    plan = importplan.Planner(image, empty()).plan_single(
        [("perf1", 0)], "int1-performances", slots=[7]
    )
    assert [(step.kind, step.target.bank, step.target.slot) for step in plan.steps] == [
        ("voice", "int1-voices", 3),
        ("performance", "int1-performances", 7),
    ]
    root = plan.steps[-1]
    ref = bundle.performance_references(root.data)[0]
    assert (ref.bank, ref.number) == ("int1-voices", 3)
    assert root.root and not plan.steps[0].root


def test_two_performances_share_one_dependency() -> None:
    image = source(
        voice("Dep", 3),
        performance("One", ((0, 0, 3, True),), 0),
        performance("Two", ((0, 0, 3, True),), 1),
    )
    plan = importplan.Planner(image, empty()).plan_bank("perf1", "int1-performances")
    assert [step.kind for step in plan.steps].count("voice") == 1
    assert [step.kind for step in plan.steps].count("performance") == 2


def test_colliding_source_banks_are_relocated_and_rewritten() -> None:
    image = source(
        voice("One", 3, "voice1"),
        voice("Three", 3, "voice3"),
        performance("Root", ((0, 0, 3, True), (2, 0, 3, True))),
    )
    plan = importplan.Planner(image, empty()).plan_single(
        [("perf1", 0)], "int1-performances", slots=[0]
    )
    voices = [step for step in plan.steps if step.kind == "voice"]
    assert sorted(step.target.slot for step in voices) == [0, 3]
    root = next(step for step in plan.steps if step.kind == "performance")
    refs = bundle.performance_references(root.data)
    assert {(ref.bank, ref.number) for ref in refs[:2]} == {
        ("int1-voices", 0),
        ("int1-voices", 3),
    }


def test_an_external_pre_reference_is_left_alone() -> None:
    image = source(
        performance("Root", ((1, 1, 4, True),)),
    )
    plan = importplan.Planner(image, empty()).plan_single(
        [("perf1", 0)], "int1-performances", slots=[0]
    )
    assert len(plan.steps) == 1
    ref = bundle.performance_references(plan.steps[0].data)[0]
    assert (ref.bank, ref.number) == ("pre2-voices", 4)


def test_append_uses_free_slots_and_cuts_the_rest() -> None:
    image = source(voice("One", 0), voice("Two", 1))
    destination = importplan.Destination.from_profile(
        banks.TG500,
        {"int1-voices": {0: voice("Occupied", 0).raw}},
    )
    plan = importplan.Planner(image, destination).plan_append("voice1", "int1-voices")
    assert [(step.target.slot, step.source_name) for step in plan.steps] == [
        (1, "One"),
        (2, "Two"),
    ]


def test_init_named_slots_count_as_free_for_append() -> None:
    image = source(voice("One", 0))
    destination = importplan.Destination.from_profile(
        banks.TG500,
        {
            "int1-voices": {
                0: voice("INITVCE", 0).raw,
                1: voice("Used", 1).raw,
            }
        },
    )
    assert destination.is_free("int1-voices", 0) is True
    assert destination.is_free("int1-voices", 1) is False
    plan = importplan.Planner(image, destination).plan_append("voice1", "int1-voices")
    assert plan.steps[0].target.slot == 0


def test_destination_name_reads_the_payload_name() -> None:
    destination = importplan.Destination.from_profile(
        banks.TG500,
        {
            "int1-voices": {
                0: voice("Init Vce", 0).raw,
                1: voice("Occupied", 1).raw,
            }
        },
    )
    assert destination.name("int1-voices", 0) == "Init Vce"
    assert destination.name("int1-voices", 1) == "Occupied"
    assert destination.name("int1-voices", 2) == ""


def test_an_explicit_target_warning_names_the_current_record() -> None:
    image = source(voice("One", 0))
    destination = importplan.Destination.from_profile(
        banks.TG500, {"int1-voices": {0: voice("Occupied", 0).raw}}
    )
    plan = importplan.Planner(image, destination).plan_single(
        [("voice1", 0)], "int1-voices", slots=[0]
    )
    assert plan.warnings == ("Int1 voices 00 holds 'Occupied'; it will be overwritten",)


def test_an_init_named_explicit_target_is_free() -> None:
    image = source(voice("One", 0))
    destination = importplan.Destination.from_profile(
        banks.TG500, {"int1-voices": {0: voice("Init Vce", 0).raw}}
    )
    plan = importplan.Planner(image, destination).plan_single(
        [("voice1", 0)], "int1-voices", slots=[0]
    )
    assert plan.warnings == ()


def test_a_full_destination_refuses_a_dependency() -> None:
    image = source(voice("Dep", 3), performance("Root", ((0, 0, 3, True),)))
    full = {}
    for slot in range(63):
        payload = bytearray(voice(f"Take{slot:02d}", slot).raw)
        payload[1] = slot + 1
        full[slot] = bytes(payload)
    destination = importplan.Destination.from_profile(
        banks.TG500, {"int1-voices": full}
    )
    with pytest.raises(importplan.PlanError, match="no free slot"):
        importplan.Planner(image, destination).plan_single(
            [("perf1", 0)], "int1-performances", slots=[0]
        )


def test_a_wrong_bank_kind_is_refused() -> None:
    image = source(voice("One", 0))
    with pytest.raises(importplan.PlanError, match="not performance"):
        importplan.Planner(image, empty()).plan_bank("voice1", "int1-performances")


def test_a_voice_bank_with_an_empty_slot_keeps_the_named_slots() -> None:
    empty_voice = voice("", 1)
    image = source(voice("One", 0), empty_voice, voice("Three", 2))
    plan = importplan.Planner(image, empty()).plan_bank("voice1", "int1-voices")
    assert [(step.source_number, step.target.slot) for step in plan.steps] == [
        (0, 0),
        (2, 2),
    ]
    assert "empty; skipped" in plan.skipped[0]


def test_64_selections_into_63_slot_bank_raise_plan_error() -> None:
    """Sequential plan of 64 selections into a 63-slot bank raises PlanError."""
    image = source(*[voice(f"Voice{i}", i) for i in range(64)])
    planner = importplan.Planner(image, importplan.Destination.empty())
    with pytest.raises(importplan.PlanError, match="out of range"):
        planner.plan_single([("voice1", i) for i in range(64)], "int1-voices")


def test_explicit_slot_outside_bank_raise_plan_error() -> None:
    """Explicit slot outside the bank raises PlanError."""
    image = source(voice("One", 0))
    planner = importplan.Planner(image, importplan.Destination.empty())
    with pytest.raises(importplan.PlanError, match="out of range"):
        planner.plan_single([("voice1", 0)], "int1-voices", slots=[63])


def test_fitting_sequential_selection_plans_correctly() -> None:
    """A fitting sequential selection still plans the same targets and order."""
    image = source(*[voice(f"Voice{i}", i) for i in range(3)])
    planner = importplan.Planner(image, importplan.Destination.empty())
    plan = planner.plan_single([("voice1", i) for i in range(3)], "int1-voices")
    assert [(step.kind, step.target.bank, step.target.slot) for step in plan.steps] == [
        ("voice", "int1-voices", 0),
        ("voice", "int1-voices", 1),
        ("voice", "int1-voices", 2),
    ]
