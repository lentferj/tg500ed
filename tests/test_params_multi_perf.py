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

"""Synthetic tests for the multi and performance parameter tables.

The expected rows are a second, deliberately tedious transcription of the
TG500 MIDI Data Format (E2) sections (1) and (2).  They contain no voice,
multi, performance or preset names, and no hardware is involved.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from tg500 import params
from tg500.params import (
    MULTI,
    PCTABLE,
    PERF,
    SETUP,
    SWITCH,
    Encoding,
    ParamTable,
)

#: One expected multi row: (subgroup, name, bulk, bulk_hi, param, bits, shift,
#: data_min, data_max, display_min, display_max, encoding).
MultiCase = tuple[
    int,
    str,
    int,
    int | None,
    int,
    int,
    int,
    int,
    int,
    int | str | None,
    int | str | None,
    Encoding,
]

MULTI_CASES: list[MultiCase] = [
    (0, "effect mode", 1, None, 1, 7, 0, 0, 2, "off", "para", Encoding.RAW),
    (0, "effect1 type", 2, None, 2, 7, 0, 0, 90, 0, 90, Encoding.RAW),
    (0, "effect2 type", 3, None, 3, 7, 0, 0, 90, 0, 90, Encoding.RAW),
    (
        0,
        "effect mix level",
        62,
        None,
        30,
        7,
        0,
        0,
        100,
        0,
        100,
        Encoding.RAW,
    ),
    (
        0,
        "effect lfo wave",
        67,
        None,
        35,
        7,
        0,
        0,
        6,
        "tri",
        "1tm",
        Encoding.RAW,
    ),
    (
        0,
        "multi name top",
        73,
        None,
        49,
        7,
        0,
        32,
        127,
        32,
        127,
        Encoding.ASCII,
    ),
    (
        0,
        "multi name bottom",
        80,
        None,
        56,
        7,
        0,
        32,
        127,
        32,
        127,
        Encoding.ASCII,
    ),
    (1, "inst memory bank", 94, 95, 0, 2, 0, 0, 3, 1, 4, Encoding.RAW),
    (1, "inst memory", 94, 95, 0, 2, 2, 0, 3, "int", "pre", Encoding.RAW),
    (
        1,
        "inst off/on for ind1..4",
        94,
        95,
        0,
        4,
        4,
        0,
        15,
        0,
        1,
        Encoding.RAW,
    ),
    (1, "inst voice number", 96, 97, 1, 6, 0, 0, 63, 0, 63, Encoding.RAW),
    (1, "inst v,p select", 96, 97, 1, 1, 6, 0, 1, "pfm", "vce", Encoding.RAW),
    (1, "inst switch", 96, 97, 1, 1, 7, 0, 1, "off", "on", Encoding.RAW),
    (1, "inst volume", 98, None, 2, 7, 0, 0, 127, 0, 127, Encoding.RAW),
    (1, "inst tune", 99, None, 3, 7, 0, 1, 127, -63, 63, Encoding.OFFSET64),
    (
        1,
        "inst note shift",
        100,
        None,
        4,
        7,
        0,
        1,
        127,
        -63,
        63,
        Encoding.OFFSET64,
    ),
    (1, "inst pan", 101, None, 5, 6, 0, 0, 63, -31, 31, Encoding.OFFSET32),
    (
        1,
        "inst pan source",
        101,
        None,
        5,
        1,
        6,
        0,
        1,
        "multi",
        "vce/pfm",
        Encoding.RAW,
    ),
    (
        1,
        "inst off/on for send1..4",
        102,
        None,
        6,
        4,
        0,
        0,
        15,
        "off",
        "on",
        Encoding.RAW,
    ),
    (1, "inst effect send", 103, None, 7, 7, 0, 0, 127, 0, 127, Encoding.RAW),
]

#: One expected performance row, same shape as :data:`MultiCase`.
PerfCase = MultiCase

PERF_CASES: list[PerfCase] = [
    (0, "effect mode", 1, None, 1, 7, 0, 0, 2, "off", "par", Encoding.RAW),
    (
        0,
        "effect control1 parameter",
        4,
        None,
        4,
        7,
        0,
        0,
        31,
        "off",
        "Ef_Ins2b",
        Encoding.RAW,
    ),
    (
        0,
        "performance name top",
        73,
        None,
        49,
        7,
        0,
        32,
        127,
        32,
        127,
        Encoding.ASCII,
    ),
    (
        0,
        "performance name bottom",
        80,
        None,
        56,
        7,
        0,
        32,
        127,
        32,
        127,
        Encoding.ASCII,
    ),
    (
        0,
        "performance total level",
        83,
        None,
        59,
        7,
        0,
        0,
        127,
        0,
        127,
        Encoding.RAW,
    ),
    (1, "layer memory bank", 84, 85, 0, 2, 0, 0, 3, 1, 4, Encoding.RAW),
    (1, "layer memory", 84, 85, 0, 1, 3, 0, 1, "int", "pre", Encoding.RAW),
    (1, "layer voice number", 86, 87, 1, 7, 0, 0, 62, 0, 62, Encoding.RAW),
    (1, "layer switch", 86, 87, 1, 1, 7, 0, 1, "off", "on", Encoding.RAW),
    (1, "layer volume", 88, None, 2, 7, 0, 0, 127, 0, 127, Encoding.RAW),
    (1, "layer detune", 89, None, 3, 4, 0, 0, 15, -7, 7, Encoding.SIGNMAG),
    (1, "MC3,4 enable", 89, None, 3, 2, 4, 0, 3, "off", "on", Encoding.RAW),
    (
        1,
        "layer note shift",
        90,
        None,
        4,
        7,
        0,
        1,
        127,
        -63,
        63,
        Encoding.OFFSET64,
    ),
    (1, "layer pan", 91, None, 5, 6, 0, 0, 63, -31, 31, Encoding.OFFSET32),
    (
        1,
        "layer note limit low",
        96,
        None,
        9,
        7,
        0,
        0,
        127,
        "C-2",
        "G8",
        Encoding.RAW,
    ),
    (
        1,
        "layer note limit high",
        97,
        None,
        10,
        7,
        0,
        0,
        127,
        "C-2",
        "G8",
        Encoding.RAW,
    ),
    (
        1,
        "layer velocity limit low",
        98,
        None,
        11,
        7,
        0,
        1,
        127,
        1,
        127,
        Encoding.RAW,
    ),
    (
        1,
        "layer velocity limit high",
        99,
        None,
        12,
        7,
        0,
        1,
        127,
        1,
        127,
        Encoding.RAW,
    ),
    (1, "layer AEG R1", 100, 101, 13, 8, 0, 0, 255, -63, 63, Encoding.TWOS8X2),
    (
        1,
        "layer AEG D1R",
        102,
        103,
        14,
        8,
        0,
        0,
        255,
        -63,
        63,
        Encoding.TWOS8X2,
    ),
    (
        1,
        "layer AEG D2R",
        104,
        105,
        15,
        8,
        0,
        0,
        255,
        -63,
        63,
        Encoding.TWOS8X2,
    ),
    (
        1,
        "layer AEG RR",
        106,
        107,
        16,
        8,
        0,
        0,
        255,
        -63,
        63,
        Encoding.TWOS8X2,
    ),
    (
        1,
        "layer AEG velocity sensitivity",
        108,
        109,
        17,
        8,
        0,
        0,
        255,
        -14,
        14,
        Encoding.TWOS8X2,
    ),
    (
        1,
        "layer filter cutoff",
        110,
        111,
        18,
        8,
        0,
        0,
        255,
        -127,
        127,
        Encoding.TWOS8X2,
    ),
    (
        1,
        "layer filter velocity sensitivity",
        112,
        113,
        19,
        8,
        0,
        0,
        255,
        -127,
        127,
        Encoding.TWOS8X2,
    ),
    (
        1,
        "layer filter resonance",
        114,
        115,
        20,
        8,
        0,
        0,
        255,
        -99,
        99,
        Encoding.TWOS8X2,
    ),
    (
        1,
        "layer LFO speed",
        116,
        117,
        21,
        8,
        0,
        0,
        255,
        -99,
        99,
        Encoding.TWOS8X2,
    ),
    (
        1,
        "layer LFO depth",
        118,
        119,
        22,
        8,
        0,
        0,
        255,
        -99,
        99,
        Encoding.TWOS8X2,
    ),
    (
        1,
        "fixed mode note#",
        124,
        125,
        25,
        7,
        0,
        0,
        127,
        "C-2",
        "G8",
        Encoding.RAW,
    ),
    (
        1,
        "frequency fix switch",
        124,
        125,
        25,
        1,
        7,
        0,
        1,
        "normal",
        "fix",
        Encoding.RAW,
    ),
]

MULTI_PAIRS = {(92, 93)} | {
    (bulk + 10 * (subgroup - 1), bulk_hi + 10 * (subgroup - 1))
    for subgroup in range(1, 17)
    for bulk, bulk_hi in ((94, 95), (96, 97))
}
PERF_PAIRS = {
    (bulk + 43 * (subgroup - 1), bulk_hi + 43 * (subgroup - 1))
    for subgroup in range(1, 5)
    for bulk, bulk_hi in (
        (84, 85),
        (86, 87),
        (94, 95),
        (100, 101),
        (102, 103),
        (104, 105),
        (106, 107),
        (108, 109),
        (110, 111),
        (112, 113),
        (114, 115),
        (116, 117),
        (118, 119),
        (120, 121),
        (122, 123),
        (124, 125),
    )
}
UNKNOWN_PARAMS = set(range(10, 18)) | set(range(20, 28))
UNKNOWN_BULK = {10: 10, 17: 33, 20: 36, 27: 59}


def _one(table: ParamTable, subgroup: int, name: str) -> params.Param:
    """The single row with this name and sub-group."""
    rows = [row for row in table if row.subgroup == subgroup and row.name == name]
    assert len(rows) == 1, (table.name, subgroup, name, len(rows))
    return rows[0]


@pytest.mark.parametrize(
    "case",
    MULTI_CASES,
    ids=[f"{case[0]}-{case[1]}" for case in MULTI_CASES],
)
def test_multi_rows_match_e2(case: MultiCase) -> None:
    (
        subgroup,
        name,
        bulk,
        bulk_hi,
        param,
        bits,
        shift,
        data_min,
        data_max,
        display_min,
        display_max,
        encoding,
    ) = case
    row = _one(MULTI, subgroup, name)
    assert row.group == params.G_MULTI
    assert row.subgroup == subgroup
    assert row.bulk == bulk
    assert row.bulk_hi == bulk_hi
    assert row.param == param
    assert row.bits == bits
    assert row.shift == shift
    assert row.data_min == data_min
    assert row.data_max == data_max
    assert row.display_min == display_min
    assert row.display_max == display_max
    assert row.encoding is encoding
    assert row.reserved is False
    assert row.unknown is False


@pytest.mark.parametrize(
    "case",
    PERF_CASES,
    ids=[f"{case[0]}-{case[1]}" for case in PERF_CASES],
)
def test_perf_rows_match_e2(case: PerfCase) -> None:
    (
        subgroup,
        name,
        bulk,
        bulk_hi,
        param,
        bits,
        shift,
        data_min,
        data_max,
        display_min,
        display_max,
        encoding,
    ) = case
    row = _one(PERF, subgroup, name)
    assert row.group == params.G_PERF
    assert row.subgroup == subgroup
    assert row.bulk == bulk
    assert row.bulk_hi == bulk_hi
    assert row.param == param
    assert row.bits == bits
    assert row.shift == shift
    assert row.data_min == data_min
    assert row.data_max == data_max
    assert row.display_min == display_min
    assert row.display_max == display_max
    assert row.encoding is encoding
    assert row.reserved is False
    assert row.unknown is False


def test_multi_row_counts_and_subgroup_span() -> None:
    # 61 common rows plus 16 instruments of 15 rows each. The instrument
    # rows carry their own bulk block, so no placeholder spans are needed.
    assert len(MULTI) == 61 + 16 * 15
    assert sum(1 for row in MULTI if row.subgroup == 0) == 61
    assert {row.subgroup for row in MULTI} == set(range(17))
    for subgroup in range(1, 17):
        assert sum(1 for row in MULTI if row.subgroup == subgroup) == 15
    assert all(row.group == params.G_MULTI for row in MULTI)


def test_perf_row_counts_and_subgroup_span() -> None:
    # 52 common rows plus 4 layers of 41 rows each.
    assert len(PERF) == 52 + 4 * 41
    assert sum(1 for row in PERF if row.subgroup == 0) == 52
    assert {row.subgroup for row in PERF} == set(range(5))
    for subgroup in range(1, 5):
        assert sum(1 for row in PERF if row.subgroup == subgroup) == 41
    assert all(row.group == params.G_PERF for row in PERF)


def _covered(table: ParamTable, subgroup: int) -> set[int]:
    covered: set[int] = set()
    for row in table:
        if row.subgroup != subgroup:
            continue
        if row.bulk is not None:
            covered.add(row.bulk)
        if row.bulk_hi is not None:
            covered.add(row.bulk_hi)
    return covered


@pytest.mark.parametrize(
    ("table", "subgroup", "low", "high"),
    [
        (MULTI, 0, 0, 94),
        (PERF, 0, 0, 84),
    ],
)
def test_bulk_slots_cover_the_common_block(
    table: ParamTable, subgroup: int, low: int, high: int
) -> None:
    expected = set(range(low, high))
    if table is MULTI and subgroup == 0:
        # The effect parameter slots the manual prints as "|" have no bulk
        # number in E2, so they stay unaddressed rather than invented.
        expected -= set(range(11, 33)) | set(range(37, 59))
    if table is PERF and subgroup == 0:
        expected -= set(range(11, 33)) | set(range(37, 59))
    assert _covered(table, subgroup) == expected


def test_bulk_slots_cover_every_sub_block() -> None:
    for subgroup in range(1, 17):
        start = 94 + 10 * (subgroup - 1)
        assert _covered(MULTI, subgroup) == set(range(start, start + 10))
    for subgroup in range(1, 5):
        start = 84 + 43 * (subgroup - 1)
        assert _covered(PERF, subgroup) == set(range(start, start + 43))


def test_effect_parameter_rows_are_explicitly_unknown() -> None:
    for table in (MULTI, PERF):
        rows = [row for row in table if row.unknown]
        assert len(rows) == 16
        assert all(row.subgroup == 0 for row in rows)
        assert {row.param for row in rows} == UNKNOWN_PARAMS
        by_param = {row.param: row for row in rows}
        for param, bulk in UNKNOWN_BULK.items():
            assert by_param[param].bulk == bulk
        for param in (11, 12, 13, 14, 15, 16, 21, 22, 23, 24, 25, 26):
            assert by_param[param].bulk is None
        for row in rows:
            assert row.encoding is Encoding.UNKNOWN
            assert row.name.startswith(("effect1 parameter", "effect2 parameter"))
            assert row.bits == row.shift == 0
            assert row.data_min == row.data_max == 0
            assert row.display_min is None
            assert row.display_max is None
            assert "???" in row.note
            assert "Not in order" in row.note


def test_only_the_effect_parameter_rows_are_unknown() -> None:
    for table in (MULTI, PERF):
        for row in table:
            if row.unknown:
                assert "parameter" in row.name
            assert not (row.reserved and row.unknown)


def test_bulk_hi_marks_exactly_the_two_byte_pairs() -> None:
    assert {
        (row.bulk, row.bulk_hi) for row in MULTI if row.bulk_hi is not None
    } == MULTI_PAIRS
    assert {
        (row.bulk, row.bulk_hi) for row in PERF if row.bulk_hi is not None
    } == PERF_PAIRS
    for table in (MULTI, PERF, SETUP, PCTABLE, SWITCH):
        for row in table:
            if row.bulk_hi is not None:
                assert row.bulk is not None
                assert row.bulk_hi == row.bulk + 1
            if row.bits > 7:
                assert row.bulk_hi is not None


def test_at_bulk_returns_the_packed_rows_in_shift_order() -> None:
    bank = MULTI.at_bulk(0, 1, 94)
    assert [row.name for row in bank] == [
        "inst memory bank",
        "inst memory",
        "inst off/on for ind1..4",
    ]
    assert [row.shift for row in bank] == [0, 2, 4]
    assert [row.bits for row in bank] == [2, 2, 4]
    assert all(row.bulk == 94 and row.bulk_hi == 95 for row in bank)

    voice = MULTI.at_bulk(0, 1, 96)
    assert [row.name for row in voice] == [
        "inst voice number",
        "inst v,p select",
        "inst switch",
    ]
    assert [row.shift for row in voice] == [0, 6, 7]

    pan = MULTI.at_bulk(0, 1, 101)
    assert [row.name for row in pan] == ["inst pan", "inst pan source"]
    assert [row.shift for row in pan] == [0, 6]

    sends = MULTI.at_bulk(0, 1, 102)
    assert [row.shift for row in sends] == [0, 4, 6]

    perf_bank = PERF.at_bulk(1, 1, 84)
    assert [row.name for row in perf_bank] == [
        "layer memory bank",
        "reserved",
        "layer memory",
        "reserved",
    ]
    assert [row.shift for row in perf_bank] == [0, 2, 3, 4]
    layer4 = PERF.at_bulk(1, 4, 213)
    assert [row.name for row in layer4] == [
        "layer memory bank",
        "reserved",
        "layer memory",
        "reserved",
    ]
    assert all(row.bulk == 213 and row.bulk_hi == 214 for row in layer4)
    inst2 = MULTI.at_bulk(0, 2, 104)
    assert [row.name for row in inst2][:3] == [
        "inst memory bank",
        "inst memory",
        "inst off/on for ind1..4",
    ]
    assert all(row.bulk == 104 and row.bulk_hi == 105 for row in inst2)
    assert MULTI.at_bulk(0, 1, 95) == ()
    assert MULTI.at_bulk(0, 1, 999) == ()


def test_reserved_rows_are_marked_explicitly() -> None:
    common = [row for row in MULTI if row.subgroup == 0 and row.reserved]
    assert {row.bulk for row in common} == {0} | set(range(81, 93))
    assert any(row.bulk == 92 and row.bulk_hi == 93 for row in common)
    inst = [row for row in MULTI if row.subgroup >= 1 and row.reserved]
    assert inst == []
    for row in common:
        assert row.group == params.G_MULTI
        assert row.param is None
        assert row.encoding is Encoding.RESERVED
        assert row.data_min == row.data_max == 0
        assert row.display_min is None
        assert row.display_max is None

    perf_common = [row for row in PERF if row.subgroup == 0 and row.reserved]
    assert {row.bulk for row in perf_common} == {0, 81, 82}
    for subgroup in range(1, 5):
        offset = 43 * (subgroup - 1)
        layer = [row for row in PERF if row.subgroup == subgroup and row.reserved]
        assert {row.bulk for row in layer} == {
            84 + offset,
            120 + offset,
            122 + offset,
            126 + offset,
        }


def test_validate_rejects_a_single_byte_field_wider_than_seven_bits() -> None:
    row = replace(MULTI.rows[1], bits=2, shift=6)
    with pytest.raises(ValueError, match="exceeds 7 bits"):
        ParamTable("wide-byte", (row,)).validate()


def test_validate_rejects_a_field_wider_than_the_two_byte_pair() -> None:
    row = replace(PERF.at_bulk(1, 1, 84)[0], bits=2, shift=13)
    with pytest.raises(ValueError, match="exceeds 14 bits"):
        ParamTable("wide-pair", (row,)).validate()


def test_validate_rejects_a_bad_bulk_hi() -> None:
    row = replace(PERF.at_bulk(1, 1, 84)[0], bulk_hi=86)
    with pytest.raises(ValueError, match="not bulk\\+1"):
        ParamTable("bad-pair", (row,)).validate()
    row = replace(MULTI.rows[1], bulk=None, bulk_hi=2)
    with pytest.raises(ValueError, match="bulk_hi needs a bulk number"):
        ParamTable("orphan-pair", (row,)).validate()


def test_validate_rejects_duplicate_keys_even_with_a_new_name() -> None:
    row = MULTI.rows[1]
    bulk_table = ParamTable("dup-bulk", (row, replace(row, name="duplicate")))
    with pytest.raises(ValueError, match="duplicate bulk key"):
        bulk_table.validate()
    param_table = ParamTable(
        "dup-param",
        (row, replace(row, name="duplicate", bulk=99)),
    )
    with pytest.raises(ValueError, match="duplicate param key"):
        param_table.validate()


def test_validate_accepts_packed_rows_and_rejects_a_shared_shift() -> None:
    rows = MULTI.at_bulk(0, 1, 94)[:2]
    ParamTable("packed-ok", rows).validate()
    table = ParamTable(
        "packed-dup",
        (rows[0], replace(rows[0], name="duplicate")),
    )
    with pytest.raises(ValueError, match="duplicate bulk key"):
        table.validate()


@pytest.mark.parametrize(
    "changes",
    [
        {"bits": 0},
        {"bits": 15},
        {"shift": -1},
        {"data_max": 4},
        {"data_min": 20, "data_max": 10},
    ],
)
def test_validate_rejects_bad_packed_shape(changes: dict[str, Any]) -> None:
    row = replace(MULTI.at_bulk(0, 1, 94)[0], **changes)
    with pytest.raises(ValueError):
        ParamTable("bad-packed", (row,)).validate()


def test_by_bulk_refuses_a_packed_slot_and_at_bulk_serves_it() -> None:
    with pytest.raises(ValueError, match="ambiguous bulk key"):
        MULTI.by_bulk()
    with pytest.raises(ValueError, match="ambiguous param key"):
        PERF.by_param()
    with pytest.raises(ValueError, match="packed"):
        MULTI.get(0, 1, bulk=94)
    assert MULTI.get(0, 1, bulk=103) is _one(MULTI, 1, "inst effect send")
    assert len(SETUP.by_bulk()) == 32


def test_new_tables_validate() -> None:
    MULTI.validate()
    PERF.validate()
    assert params.MULTI is MULTI
    assert params.PERF is PERF
