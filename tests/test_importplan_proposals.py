# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""Pure planner helpers: proposals, required banks and snapshot merge."""

from __future__ import annotations

from dataclasses import replace

from tg500 import banks, dumps, importplan, model
from tg500.importer import ImportSource, SourceRecord

# Performance layers: (bank index, memory, number, switch).
Layer = tuple[int, int, int, bool]
# Multi parts: (bank index, memory, number, is_voice, switch).
Part = tuple[int, int, int, bool, bool]


def voice(
    name: str,
    number: int = 0,
    bank: str = "voice1",
    *,
    source_profile: str = "sy85",
) -> SourceRecord:
    """A voice record whose ``mn`` and ``index`` both equal *number*."""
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
        source_profile=source_profile,
    )


def performance(
    name: str,
    refs: tuple[Layer, ...] = (),
    number: int = 0,
    bank: str = "perf1",
    *,
    source_profile: str = "sy85",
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
        source_profile=source_profile,
    )


def multi(
    name: str,
    parts: tuple[Part, ...] = (),
    number: int = 0,
    bank: str = "multi",
    *,
    source_profile: str = "tg500",
) -> SourceRecord:
    data = bytearray(254)
    for position, (index, memory, target, is_voice, switch) in enumerate(
        parts, start=1
    ):
        bindings = model.MULTI_BINDINGS[position]
        bindings.binding("inst_memory_bank").set(data, index)
        bindings.binding("inst_memory").set(data, memory)
        bindings.binding("inst_voice_number").set(data, target)
        bindings.binding("inst_v_p_select").set(data, int(is_voice))
        bindings.binding("inst_switch").set(data, int(switch))
    return SourceRecord(
        index=number,
        kind=dumps.MULTI,
        name=name,
        raw=bytes(data),
        fmt=dumps.FMT_MULTI,
        mt=None,
        mn=number,
        device=None,
        source_bank=bank,
        source_profile=source_profile,
    )


def drum(name: str = "Kit", bank: str = "int1-drum") -> SourceRecord:
    data = bytearray(675)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return SourceRecord(
        index=63,
        kind=dumps.DRUM,
        name=name,
        raw=bytes(data),
        fmt=dumps.FMT_DRUM,
        mt=0,
        mn=63,
        device=None,
        source_bank=bank,
        source_profile="tg500",
    )


def make_source(*records: SourceRecord) -> ImportSource:
    return ImportSource(
        path="synthetic.g01",
        container="g01",
        records=tuple(records),
        device=None,
    )


def empty_destination() -> importplan.Destination:
    return importplan.Destination.from_profile(banks.TG500, {})


def tg500_bank(key: str) -> banks.Bank:
    return banks.bank(banks.TG500, key)


# --- propose_whole ------------------------------------------------------------


def test_propose_whole_matches_plan_bank_slots() -> None:
    records = (
        voice("One", 0),
        voice("", 1),
        voice("Two", 2),
        voice("Three", 3),
        voice("Far", 100),
    )
    plan = importplan.Planner(make_source(*records), empty_destination()).plan_bank(
        "voice1", "int1-voices"
    )
    proposal = importplan.propose_whole(records, tg500_bank("int1-voices"))

    # "Far" (number 100) is outside the bank, so both paths give it the
    # running cursor slot after "Three".
    assert proposal.pairs == ((0, 0), (2, 2), (3, 3), (4, 4))
    assert proposal.skipped_empty == 1
    assert proposal.unplaced == 0
    assert proposal.total == len(records)
    by_name = {records[position].name: slot for position, slot in proposal.pairs}
    assert by_name == {step.source_name: step.target.slot for step in plan.steps}
    assert {slot for _position, slot in proposal.pairs} == {
        step.target.slot for step in plan.steps
    }


def test_propose_whole_cursor_overflows_into_unplaced() -> None:
    tiny = banks.Bank(
        key="tiny-voices",
        label="Tiny voices",
        kind=dumps.VOICE,
        count=3,
        memory_type=0,
        first=10,
        format=dumps.FMT_VOICE,
        writable=True,
        rom=False,
        direct_read=True,
        drum_slot=None,
    )
    records = (
        voice("A", 0),
        voice("B", 99),
        voice("C", 99),
        voice("D", 99),
    )
    proposal = importplan.propose_whole(records, tiny)

    assert proposal.pairs == ((0, 10), (1, 11), (2, 12))
    assert proposal.unplaced == 1
    assert proposal.skipped_empty == 0
    assert proposal.total == 4


def test_propose_whole_uses_index_when_mn_is_none() -> None:
    # A bare-record file carries no memory number, so ``mn`` is None and
    # the record's index is its number, as plan_bank computes it.
    records = (replace(voice("Fallback", 5), mn=None), voice("Named", 7))
    proposal = importplan.propose_whole(records, tg500_bank("int1-voices"))

    assert proposal.pairs == ((0, 5), (1, 7))
    assert proposal.total == 2


def test_propose_whole_wrong_kind_is_unplaced_never_raises() -> None:
    records = (
        voice("One", 0),
        performance("Perf", (), 0),
        voice("", 1),
        performance("", (), 1),
        drum(),
    )
    proposal = importplan.propose_whole(records, tg500_bank("int1-voices"))

    assert proposal.pairs == ((0, 0),)
    # Only the empty voice is skipped_empty; wrong-kind records are
    # unplaced whether named or not.
    assert proposal.skipped_empty == 1
    assert proposal.unplaced == 3
    assert proposal.total == len(records)


def test_propose_whole_empty_sequence() -> None:
    proposal = importplan.propose_whole((), tg500_bank("int1-voices"))

    assert proposal == importplan.Proposal((), 0, 0, 0)


# --- propose_append -----------------------------------------------------------


def test_propose_append_matches_plan_append_slots() -> None:
    records = (voice("One", 0), voice("", 1), voice("Two", 2))
    destination = importplan.Destination.from_profile(
        banks.TG500, {"int1-voices": {0: voice("Occ", 0).raw}}
    )
    plan = importplan.Planner(make_source(*records), destination).plan_append(
        "voice1", "int1-voices"
    )
    proposal = importplan.propose_append(
        records, tg500_bank("int1-voices"), destination
    )

    assert proposal.pairs == ((0, 1), (2, 2))
    assert proposal.skipped_empty == 1
    assert proposal.unplaced == 0
    assert proposal.total == len(records)
    by_name = {records[position].name: slot for position, slot in proposal.pairs}
    assert by_name == {step.source_name: step.target.slot for step in plan.steps}


def test_propose_append_remainder_is_unplaced() -> None:
    occupied = {slot: voice(f"T{slot}", slot).raw for slot in range(63) if slot != 5}
    destination = importplan.Destination.from_profile(
        banks.TG500, {"int1-voices": occupied}
    )
    records = (voice("One", 0), voice("Two", 1), voice("Three", 2))
    proposal = importplan.propose_append(
        records, tg500_bank("int1-voices"), destination
    )

    assert proposal.pairs == ((0, 5),)
    assert proposal.unplaced == 2
    assert proposal.skipped_empty == 0


def test_propose_append_wrong_kind_and_unread_bank_are_unplaced() -> None:
    records = (voice("One", 0), performance("Perf", (), 0), voice("", 1))
    unread_destination = importplan.Destination.from_profile(banks.TG500, {})
    unread_destination.unread = frozenset({"int1-voices"})

    proposal = importplan.propose_append(
        records, tg500_bank("int1-voices"), unread_destination
    )

    assert proposal.pairs == ()
    assert proposal.skipped_empty == 1
    assert proposal.unplaced == 2
    assert proposal.total == len(records)


# --- required_banks -----------------------------------------------------------


def test_required_banks_performance_voice_dependency_other_source_bank() -> None:
    image = make_source(
        voice("Dep", 3, bank="voice2"),
        performance("Root", ((1, 0, 3, True),)),
    )

    assert importplan.required_banks(
        image, [("perf1", 0)], "int1-performances", banks.TG500
    ) == ("int1-performances", "int2-voices")


def test_required_banks_inactive_and_external_refs_add_nothing() -> None:
    image = make_source(
        voice("Dep", 3, bank="voice2"),
        performance("Inactive", ((1, 0, 3, False),), 0),
        performance("External", ((1, 1, 4, True),), 1),
    )

    assert importplan.required_banks(
        image, [("perf1", 0), ("perf1", 1)], "int1-performances", banks.TG500
    ) == ("int1-performances",)


def test_required_banks_recurses_multi_perf_voice_and_deduplicates() -> None:
    image = make_source(
        voice("Deep1", 3, bank="int1-voices", source_profile="tg500"),
        voice("Deep2", 7, bank="int2-voices", source_profile="tg500"),
        performance(
            "Mid",
            ((0, 0, 3, True),),
            0,
            bank="int1-performances",
            source_profile="tg500",
        ),
        multi(
            "Root",
            ((0, 0, 0, False, True), (1, 0, 7, True, True)),
            0,
        ),
    )

    # Depth-first: the performance dependency, then its voice, then the
    # multi's second (voice) part.
    assert importplan.required_banks(image, [("multi", 0)], "multi", banks.TG500) == (
        "multi",
        "int1-performances",
        "int1-voices",
        "int2-voices",
    )
    # Re-selecting the same root does not repeat banks.
    assert importplan.required_banks(
        image, [("multi", 0), ("multi", 0)], "multi", banks.TG500
    ) == ("multi", "int1-performances", "int1-voices", "int2-voices")


def test_required_banks_self_reference_is_cycle_safe() -> None:
    image = make_source(
        performance("Loop", ((0, 0, 0, True),), 0, bank="voice1"),
    )

    assert importplan.required_banks(
        image, [("voice1", 0)], "int1-performances", banks.TG500
    ) == ("int1-performances", "int1-voices")


def test_required_banks_filters_unreadable_and_missing() -> None:
    image = make_source(
        voice("Dep", 3, bank="voice2"),
        performance("Root", ((1, 0, 3, True),)),
    )

    # A ROM target is filtered out; the dependency bank remains.
    assert importplan.required_banks(
        image, [("perf1", 0)], "pre1-performances", banks.TG500
    ) == ("int2-voices",)
    # An unknown target likewise.
    assert importplan.required_banks(
        image, [("perf1", 0)], "no-such-bank", banks.TG500
    ) == ("int2-voices",)
    # The SY85 profile is read-only, so nothing in it is snapshot-readable.
    assert (
        importplan.required_banks(
            image, [("perf1", 0)], "int1-performances", banks.SY85
        )
        == ()
    )
    # A missing selection contributes nothing beyond the target.
    assert importplan.required_banks(
        image, [("perf1", 99)], "int1-performances", banks.TG500
    ) == ("int1-performances",)


def test_required_banks_drum_target_included_only_as_target() -> None:
    image = make_source(drum())

    assert importplan.required_banks(
        image, [("int1-drum", 63)], "int1-drum", banks.TG500
    ) == ("int1-drum",)
    # The same drum bank as a ROM-shaped profile entry is not readable.
    rom_drum = replace(
        banks.TG500,
        banks=tuple(
            replace(bank, rom=True) if bank.key == "int1-drum" else bank
            for bank in banks.TG500.banks
        ),
    )
    assert (
        importplan.required_banks(image, [("int1-drum", 63)], "int1-drum", rom_drum)
        == ()
    )


def test_required_banks_voice_selection_needs_only_target() -> None:
    image = make_source(voice("One", 0))

    assert importplan.required_banks(
        image, [("voice1", 0)], "int1-voices", banks.TG500
    ) == ("int1-voices",)


# --- Destination.merge --------------------------------------------------------


def test_merge_clears_unread_for_banks_now_in_records() -> None:
    first = importplan.Destination(
        records={"int1-voices": {0: b"a"}},
        counts={"int1-voices": 63},
        first={"int1-voices": 0},
        unread=frozenset({"int2-voices", "int1-performances"}),
    )
    second = importplan.Destination(
        records={"int2-voices": {0: b"b"}},
        counts={"int2-voices": 63},
        first={"int2-voices": 0},
        unread=frozenset({"int2-voices", "multi"}),
    )

    merged = first.merge(second)

    assert merged.records == {"int1-voices": {0: b"a"}, "int2-voices": {0: b"b"}}
    assert merged.unread == frozenset({"int1-performances", "multi"})


def test_merge_read_bank_wins_other_fills_the_rest() -> None:
    first = importplan.Destination(
        records={"int1-voices": {0: b"self"}},
        counts={"int1-voices": 63, "int2-voices": 63},
        first={"int1-voices": 0, "int2-voices": 0},
        unread=frozenset({"int2-voices"}),
    )
    second = importplan.Destination(
        records={
            "int1-voices": {0: b"other", 1: b"other2"},
            "int2-voices": {0: b"other-read"},
        },
        counts={"int1-voices": 99, "int2-voices": 11, "multi": 16},
        first={"int1-voices": 5, "int2-voices": 7, "multi": 0},
        unread=frozenset(),
    )

    merged = first.merge(second)

    # Bank-level: the already-read bank keeps this snapshot's slots,
    # counts and first; the unread bank takes other's.
    assert merged.records["int1-voices"] == {0: b"self"}
    assert merged.records["int2-voices"] == {0: b"other-read"}
    assert merged.counts == {"int1-voices": 63, "int2-voices": 11, "multi": 16}
    assert merged.first == {"int1-voices": 0, "int2-voices": 7, "multi": 0}
    assert merged.unread == frozenset()


def test_merge_fills_missing_counts_for_a_read_bank_and_copies() -> None:
    first = importplan.Destination(records={"int1-voices": {0: b"self"}})
    second = importplan.Destination(
        records={"int1-voices": {1: b"other"}},
        counts={"int1-voices": 63},
        first={"int1-voices": 0},
    )

    merged = first.merge(second)
    merged.records["int1-voices"][9] = b"new"

    assert merged.counts == {"int1-voices": 63}
    assert merged.first == {"int1-voices": 0}
    assert 9 not in first.records["int1-voices"]
    assert 9 not in second.records["int1-voices"]
    assert first.records == {"int1-voices": {0: b"self"}}
    assert second.records == {"int1-voices": {1: b"other"}}


def test_merge_unread_minus_any_bank_present_in_records() -> None:
    first = importplan.Destination(
        records={"multi": {}},
        unread=frozenset({"multi", "int1-voices"}),
    )
    second = importplan.Destination(unread=frozenset({"multi"}))

    merged = first.merge(second)

    # "multi" is present in the merged records (even with no slots), so
    # it is no longer unread.
    assert merged.unread == frozenset({"int1-voices"})
