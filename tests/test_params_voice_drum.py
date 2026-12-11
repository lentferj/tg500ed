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

"""Synthetic tests for the normal-voice and drum-voice parameter tables.

The expected rows are a second, deliberately tedious transcription of the
TG500 MIDI Data Format (E2) sections (3) and (4).  They contain no voice,
drum, wave or preset names, and no hardware is involved.
"""

from __future__ import annotations

import pytest

from tg500 import model, params
from tg500.params import (
    DRUM,
    MULTI,
    PCTABLE,
    PERF,
    SETUP,
    SWITCH,
    VOICE,
    Encoding,
    ParamTable,
)

#: One expected table row: (name, bulk, bulk_hi, param, bits, shift,
#: data_min, data_max, display_min, display_max, encoding).
RowCase = tuple[
    str,
    int,
    int | None,
    int | None,
    int,
    int,
    int,
    int,
    int | str | None,
    int | str | None,
    Encoding,
]

VOICE_CASES: list[RowCase] = [
    ("effect mode", 1, None, 1, 7, 0, 0, 2, "off", "para", Encoding.RAW),
    (
        "effect control1 parameter",
        4,
        None,
        4,
        7,
        0,
        0,
        28,
        "off",
        "LFO dly",
        Encoding.RAW,
    ),
    ("effect1 level-a", 34, None, 18, 7, 0, 0, 100, 0, 100, Encoding.RAW),
    ("voice name top", 73, None, 49, 7, 0, 32, 127, 32, 127, Encoding.ASCII),
    ("wave card bank", 81, None, 57, 7, 0, 0, 1, 1, 2, Encoding.RAW),
    ("AWM_CARD ID#", 82, 83, 58, 14, 0, 0, 16383, None, None, Encoding.RAW),
    ("MC1 cutoff range", 87, 88, 63, 8, 0, 0, 255, -127, 127, Encoding.OFFSET128),
    (
        "after touch pitch bend range",
        105,
        106,
        75,
        5,
        0,
        0,
        31,
        -12,
        12,
        Encoding.SIGNMAG,
    ),
    (
        "poly after touch switch",
        107,
        108,
        76,
        1,
        0,
        0,
        1,
        "ch's",
        "key's",
        Encoding.RAW,
    ),
    ("pitch bend range", 109, None, 77, 4, 0, 0, 12, 0, 12, Encoding.RAW),
    (
        "wave memory bank",
        119,
        None,
        87,
        2,
        0,
        0,
        3,
        "pre1",
        "int",
        Encoding.RAW,
    ),
    ("reverse switch", 119, None, 87, 1, 2, 0, 1, "off", "on", Encoding.RAW),
    ("wave number", 120, 121, 88, 8, 0, 0, 244, 0, 244, Encoding.RAW),
    (
        "fixed mode note#/note shift",
        122,
        123,
        89,
        7,
        0,
        0,
        127,
        "C-2",
        63,
        Encoding.RAW,
    ),
    (
        "frequency fix switch",
        122,
        123,
        89,
        1,
        7,
        0,
        1,
        "normal",
        "fix",
        Encoding.RAW,
    ),
    ("fine tune", 124, None, 90, 7, 0, 0, 127, -63, 63, Encoding.OFFSET64),
    ("random pitch depth", 125, None, 91, 3, 4, 0, 7, 0, 7, Encoding.RAW),
    ("rate1", 126, None, 92, 7, 0, 0, 63, 0, 63, Encoding.RAW),
    ("level0", 130, None, 96, 7, 0, 1, 127, -63, 63, Encoding.OFFSET64),
    ("rate scaling", 135, None, 101, 4, 0, 0, 15, -7, 7, Encoding.SIGNMAG),
    ("range", 135, None, 101, 2, 4, 0, 3, "1/12", "2", Encoding.RAW),
    ("loop switch", 135, None, 101, 1, 6, 0, 1, "off", "on", Encoding.RAW),
    (
        "velocity sensitivity",
        136,
        137,
        102,
        4,
        0,
        0,
        15,
        -7,
        7,
        Encoding.SIGNMAG,
    ),
    (
        "rate vel sensitivity",
        136,
        137,
        102,
        4,
        4,
        0,
        15,
        -7,
        7,
        Encoding.SIGNMAG,
    ),
    (
        "type for quick edit",
        138,
        None,
        None,
        7,
        0,
        0,
        3,
        "user",
        "wow",
        Encoding.RAW,
    ),
    ("phase", 145, None, 110, 8, 0, 0, 180, 0, 180, Encoding.RAW),
    ("mode", 149, None, 114, 1, 6, 0, 1, "attack", "hold", Encoding.RAW),
    (
        "level scaling break point1",
        157,
        None,
        122,
        7,
        0,
        0,
        124,
        "C-2",
        "G8",
        Encoding.RAW,
    ),
    (
        "level scaling level1",
        161,
        162,
        126,
        8,
        0,
        1,
        255,
        -127,
        127,
        Encoding.OFFSET128,
    ),
    (
        "velocity sensitivity",
        174,
        None,
        134,
        7,
        0,
        0,
        127,
        -63,
        63,
        Encoding.OFFSET64,
    ),
    ("filter type", 172, None, 132, 3, 0, 0, 7, "THRU", "LPF12", Encoding.RAW),
    (
        "velocity sens type",
        172,
        None,
        132,
        1,
        3,
        0,
        1,
        "attack",
        "shift",
        Encoding.RAW,
    ),
    (
        "filter control source",
        172,
        None,
        132,
        1,
        5,
        0,
        1,
        "eg",
        "lfo",
        Encoding.RAW,
    ),
    (
        "resonance(LPF only)",
        173,
        None,
        133,
        7,
        0,
        0,
        99,
        0,
        99,
        Encoding.RAW,
    ),
    (
        "filter cutoff Band Width",
        178,
        None,
        138,
        7,
        0,
        0,
        127,
        0,
        127,
        Encoding.RAW,
    ),
    (
        "cutoff scaling freq1",
        198,
        199,
        158,
        8,
        0,
        1,
        255,
        -127,
        127,
        Encoding.OFFSET128,
    ),
]

DRUM_COMMON_CASES: list[RowCase] = [
    ("effect mode", 1, None, 1, 7, 0, 0, 2, "off", "para", Encoding.RAW),
    (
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
    ("effect balance out2", 64, None, 32, 7, 0, 0, 100, 0, 100, Encoding.RAW),
    ("drum name top", 73, None, 49, 7, 0, 32, 127, 32, 127, Encoding.ASCII),
    ("wave card bank", 81, None, 57, 7, 0, 0, 1, 1, 2, Encoding.RAW),
    ("AWM_CARD ID#", 82, 83, 58, 14, 0, 0, 16383, None, None, Encoding.RAW),
    ("volume low limit", 84, None, 60, 7, 0, 0, 127, 0, 127, Encoding.RAW),
    (
        "drum voice total level",
        85,
        None,
        61,
        7,
        0,
        0,
        127,
        0,
        127,
        Encoding.RAW,
    ),
]

VOICE_PAIRS = {
    (82, 83),
    (87, 88),
    (89, 90),
    (94, 95),
    (96, 97),
    (101, 102),
    (103, 104),
    (105, 106),
    (107, 108),
    (120, 121),
    (122, 123),
    (136, 137),
    (161, 162),
    (163, 164),
    (165, 166),
    (167, 168),
    (169, 170),
    (198, 199),
    (200, 201),
    (202, 203),
    (204, 205),
}

UNKNOWN_PARAMS = set(range(10, 18)) | set(range(20, 28))
UNKNOWN_BULK = {10: 10, 17: 33, 20: 36, 27: 59}

DRUM_KEY_FIRST = 36
DRUM_KEY_LAST = 84
DRUM_KEY_BASE = 86
DRUM_KEY_STRIDE = 12


def _key_base(key: int) -> int:
    """The first bulk byte of one drum key's twelve-byte block."""
    return DRUM_KEY_BASE + DRUM_KEY_STRIDE * (key - DRUM_KEY_FIRST)


def _row(table: ParamTable, subgroup: int, bulk: int, name: str) -> params.Param:
    """The single row with this sub-group, bulk number and name."""
    rows = [
        row
        for row in table
        if row.subgroup == subgroup and row.bulk == bulk and row.name == name
    ]
    assert len(rows) == 1, (table.name, subgroup, bulk, name, len(rows))
    return rows[0]


def test_voice_row_count_and_group() -> None:
    assert len(VOICE) == 170
    assert all(row.group == params.G_VOICE for row in VOICE)
    assert all(row.subgroup == 0 for row in VOICE)
    assert VOICE.subgroup_range is None


@pytest.mark.parametrize(
    "case",
    VOICE_CASES,
    ids=[f"{case[1]:03d}-{case[0]}" for case in VOICE_CASES],
)
def test_voice_rows_match_e2(case: RowCase) -> None:
    (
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
    row = _row(VOICE, 0, bulk, name)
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


def test_voice_name_rows_are_eight_seven_bit_ascii_bytes() -> None:
    rows = [row for row in VOICE if row.bulk is not None and 73 <= row.bulk <= 80]
    assert [row.bulk for row in rows] == list(range(73, 81))
    assert [row.param for row in rows] == list(range(49, 57))
    assert [row.name for row in rows] == [
        "voice name top",
        "voice name |",
        "voice name |",
        "voice name |",
        "voice name |",
        "voice name |",
        "voice name |",
        "voice name bottom",
    ]
    for row in rows:
        assert row.encoding is Encoding.ASCII
        assert row.bits == 7
        assert row.shift == 0
        assert (row.data_min, row.data_max) == (32, 127)
        assert (row.display_min, row.display_max) == (32, 127)
        assert row.bulk_hi is None


def test_voice_wave_memory_bank_is_bit_packed() -> None:
    rows = VOICE.at_bulk(2, 0, 119)
    assert [row.name for row in rows] == ["wave memory bank", "reverse switch"]
    assert [row.shift for row in rows] == [0, 2]
    assert [row.bits for row in rows] == [2, 1]
    assert rows[0].data_max == 3
    assert rows[0].display_min == "pre1"
    assert rows[0].display_max == "int"
    assert rows[1].display_min == "off"
    assert rows[1].display_max == "on"
    assert all(row.bulk_hi is None for row in rows)


def test_voice_fixed_note_and_frequency_fix_share_the_pair() -> None:
    rows = VOICE.at_bulk(2, 0, 122)
    assert [row.name for row in rows] == [
        "fixed mode note#/note shift",
        "frequency fix switch",
    ]
    assert [row.shift for row in rows] == [0, 7]
    assert [row.bits for row in rows] == [7, 1]
    assert all(row.bulk == 122 and row.bulk_hi == 123 for row in rows)
    assert rows[0].data_max == 127
    assert rows[1].display_min == "normal"
    assert rows[1].display_max == "fix"


def test_voice_packed_bytes_keep_their_reserved_bits() -> None:
    bend = VOICE.at_bulk(2, 0, 109)
    assert [row.shift for row in bend] == [0, 4, 6]
    assert [row.reserved for row in bend] == [False, True, True]
    assert bend[0].bits == 4
    assert bend[1].bits == 2
    assert bend[2].bits == 1

    random = VOICE.at_bulk(2, 0, 125)
    assert [row.shift for row in random] == [0, 3, 4]
    assert [row.reserved for row in random] == [True, True, False]
    assert random[2].name == "random pitch depth"
    assert random[2].bits == 3

    filt = VOICE.at_bulk(2, 0, 172)
    assert [row.shift for row in filt] == [0, 3, 4, 5, 6]
    assert [row.reserved for row in filt] == [False, False, True, False, True]
    assert filt[0].name == "filter type"
    assert filt[3].name == "filter control source"


def test_voice_two_byte_pairs_are_exact() -> None:
    pairs = {(row.bulk, row.bulk_hi) for row in VOICE if row.bulk_hi is not None}
    assert pairs == VOICE_PAIRS
    for row in VOICE:
        if row.bulk_hi is not None:
            assert row.bulk is not None
            assert row.bulk_hi == row.bulk + 1
            assert row.bits <= 14


def test_voice_bulk_slots_cover_the_record_except_the_unknown_effect_gaps() -> None:
    covered: set[int] = set()
    for row in VOICE:
        if row.bulk is not None:
            covered.add(row.bulk)
        if row.bulk_hi is not None:
            covered.add(row.bulk_hi)
    expected = set(range(206)) - set(range(11, 33)) - set(range(37, 59))
    assert covered == expected


def test_voice_effect_parameter_rows_are_explicitly_unknown() -> None:
    rows = [row for row in VOICE if row.unknown]
    assert len(rows) == 16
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


def test_drum_row_count_and_subgroups() -> None:
    assert len(DRUM) == 789
    assert {row.subgroup for row in DRUM} == {0} | set(range(36, 85))
    assert sum(1 for row in DRUM if row.subgroup == 0) == 54
    for key in range(DRUM_KEY_FIRST, DRUM_KEY_LAST + 1):
        assert sum(1 for row in DRUM if row.subgroup == key) == 15
    assert all(row.group == params.G_DRUM for row in DRUM)
    assert DRUM.subgroup_range is None


@pytest.mark.parametrize(
    "case",
    DRUM_COMMON_CASES,
    ids=[f"{case[1]:03d}-{case[0]}" for case in DRUM_COMMON_CASES],
)
def test_drum_common_rows_match_e2(case: RowCase) -> None:
    (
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
    row = _row(DRUM, 0, bulk, name)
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


def test_drum_name_rows_are_eight_seven_bit_ascii_bytes() -> None:
    rows = [
        row
        for row in DRUM
        if row.subgroup == 0 and row.bulk is not None and 73 <= row.bulk <= 80
    ]
    assert [row.bulk for row in rows] == list(range(73, 81))
    assert [row.param for row in rows] == list(range(49, 57))
    assert [row.name for row in rows] == [
        "drum name top",
        "drum name |",
        "drum name |",
        "drum name |",
        "drum name |",
        "drum name |",
        "drum name |",
        "drum name bottom",
    ]
    for row in rows:
        assert row.encoding is Encoding.ASCII
        assert row.bits == 7
        assert row.shift == 0
        assert (row.data_min, row.data_max) == (32, 127)
        assert (row.display_min, row.display_max) == (32, 127)


def test_drum_common_covers_bulk_zero_to_eighty_five() -> None:
    covered: set[int] = set()
    for row in DRUM:
        if row.subgroup != 0:
            continue
        if row.bulk is not None:
            covered.add(row.bulk)
        if row.bulk_hi is not None:
            covered.add(row.bulk_hi)
    expected = set(range(86)) - set(range(11, 33)) - set(range(37, 59))
    assert covered == expected | {674}


def test_drum_key_stride_is_twelve_bytes() -> None:
    bases = []
    for key in range(DRUM_KEY_FIRST, DRUM_KEY_LAST + 1):
        base = _key_base(key)
        bases.append(base)
        rows = [row for row in DRUM if row.subgroup == key]
        assert len(rows) == 15
        covered = {
            number
            for row in rows
            for number in (row.bulk, row.bulk_hi)
            if number is not None
        }
        assert covered == set(range(base, base + DRUM_KEY_STRIDE))
        assert {row.bulk_hi for row in rows if row.bulk_hi is not None} == {
            base + 2,
            base + 4,
        }
    assert bases == [86 + 12 * index for index in range(49)]
    assert bases[0] == 86
    assert bases[-1] == 662
    assert bases[-1] + DRUM_KEY_STRIDE - 1 == 673


def test_drum_key_first_block_matches_e2() -> None:
    base = _key_base(36)
    expected = [
        ("wave memory bank", base, 0, 2, 0, 0, 3),
        ("reverse switch", base, 0, 1, 2, 0, 1),
        ("lnd 1-4 switch", base, 0, 4, 4, 0, 15),
        ("wave number", base + 1, 1, 8, 0, 0, 244),
        ("volume", base + 3, 2, 8, 0, 0, 127),
        ("fine tune", base + 5, 3, 7, 0, 0, 127),
        ("note shift", base + 6, 4, 7, 0, 16, 100),
        ("pan", base + 7, 5, 6, 0, 0, 63),
        ("send1..4", base + 8, 6, 4, 0, 0, 15),
        ("out1,2", base + 8, 6, 2, 4, 0, 3),
        ("effect send", base + 9, 7, 7, 0, 0, 127),
        (
            "effect send velocity sensitivity",
            base + 10,
            8,
            4,
            0,
            0,
            15,
        ),
        ("alternate group", base + 11, 9, 5, 0, 0, 31),
        ("gatetime group", base + 11, 9, 2, 5, 0, 3),
    ]
    for name, bulk, param, bits, shift, data_min, data_max in expected:
        row = _row(DRUM, 36, bulk, name)
        assert row.param == param
        assert row.bits == bits
        assert row.shift == shift
        assert (row.data_min, row.data_max) == (data_min, data_max)

    assert _row(DRUM, 36, base + 1, "wave number").bulk_hi == base + 2
    assert _row(DRUM, 36, base + 3, "volume").bulk_hi == base + 4
    assert _row(DRUM, 36, base + 6, "note shift").encoding is Encoding.OFFSET64
    assert _row(DRUM, 36, base + 7, "pan").encoding is Encoding.OFFSET32
    assert _row(DRUM, 36, base + 5, "fine tune").encoding is Encoding.OFFSET64
    assert (
        _row(DRUM, 36, base + 10, "effect send velocity sensitivity").encoding
        is Encoding.SIGNMAG
    )


def test_drum_key_status_byte_bit_fields_are_separate() -> None:
    rows = DRUM.at_bulk(3, 36, _key_base(36))
    assert [row.name for row in rows] == [
        "wave memory bank",
        "reverse switch",
        "reserved",
        "lnd 1-4 switch",
    ]
    assert [row.shift for row in rows] == [0, 2, 3, 4]
    assert [row.bits for row in rows] == [2, 1, 1, 4]
    assert [row.reserved for row in rows] == [False, False, True, False]
    assert rows[0].data_max == 3
    assert rows[0].display_max == "int"
    assert rows[1].display_min == "off"
    assert rows[3].name == "lnd 1-4 switch"
    assert rows[3].data_max == 15

    last = DRUM.at_bulk(3, 84, _key_base(84))
    assert [row.name for row in last] == [
        "wave memory bank",
        "reverse switch",
        "reserved",
        "lnd 1-4 switch",
    ]


def test_drum_key_sends_and_groups_are_bit_packed() -> None:
    sends = DRUM.at_bulk(3, 36, _key_base(36) + 8)
    assert [row.name for row in sends] == ["send1..4", "out1,2"]
    assert [row.shift for row in sends] == [0, 4]
    assert [row.bits for row in sends] == [4, 2]
    assert [row.data_max for row in sends] == [15, 3]
    assert all(row.display_min == "off" for row in sends)

    groups = DRUM.at_bulk(3, 36, _key_base(36) + 11)
    assert [row.name for row in groups] == ["alternate group", "gatetime group"]
    assert [row.shift for row in groups] == [0, 5]
    assert [row.bits for row in groups] == [5, 2]
    assert groups[0].data_max == 31
    assert (groups[0].display_min, groups[0].display_max) == ("grp1", "grp5")
    assert groups[1].data_max == 3
    assert (groups[1].display_min, groups[1].display_max) == ("sh", "vlng")


def test_drum_key_two_byte_pairs_follow_the_stride() -> None:
    expected: set[tuple[int, int]] = set()
    for key in range(DRUM_KEY_FIRST, DRUM_KEY_LAST + 1):
        base = _key_base(key)
        expected.add((base + 1, base + 2))
        expected.add((base + 3, base + 4))
    pairs = {(row.bulk, row.bulk_hi) for row in DRUM if row.bulk_hi is not None}
    assert pairs == expected | {(82, 83)}
    for row in DRUM:
        if row.bulk_hi is not None:
            assert row.bulk is not None
            assert row.bulk_hi == row.bulk + 1
            assert row.bits <= 14


def test_drum_key_rows_at_the_last_key() -> None:
    base = _key_base(84)
    assert _row(DRUM, 84, base + 1, "wave number").bulk_hi == base + 2
    assert _row(DRUM, 84, base + 3, "volume").bulk_hi == base + 4
    assert _row(DRUM, 84, base + 11, "gatetime group").bulk == 673
    assert _row(DRUM, 84, base + 5, "fine tune").bulk == 667


def test_drum_final_reserved_row_is_674() -> None:
    row = DRUM.get(3, 0, bulk=674)
    assert row is DRUM.rows[-1]
    assert row.name == "reserved"
    assert row.reserved is True
    assert row.param is None
    assert row.bits == row.shift == 0
    assert row.encoding is Encoding.RESERVED
    assert (row.data_min, row.data_max) == (0, 0)
    assert row.bulk_hi is None
    assert all(row.bulk != 674 for row in DRUM if row.subgroup != 0)


def test_drum_effect_parameter_rows_are_explicitly_unknown() -> None:
    rows = [row for row in DRUM if row.unknown]
    assert len(rows) == 16
    assert all(row.subgroup == 0 for row in rows)
    assert {row.param for row in rows} == UNKNOWN_PARAMS
    by_param = {row.param: row for row in rows}
    for param, bulk in UNKNOWN_BULK.items():
        assert by_param[param].bulk == bulk
    for row in rows:
        assert row.encoding is Encoding.UNKNOWN
        assert row.bits == row.shift == 0
        assert row.data_min == row.data_max == 0
        assert row.display_min is None
        assert row.display_max is None
        assert "???" in row.note


def test_drum_bulk_slots_cover_the_675_byte_record_except_unknown_gaps() -> None:
    covered: set[int] = set()
    for row in DRUM:
        if row.bulk is not None:
            covered.add(row.bulk)
        if row.bulk_hi is not None:
            covered.add(row.bulk_hi)
    expected = set(range(675)) - set(range(11, 33)) - set(range(37, 59))
    assert covered == expected


def test_only_effect_parameter_rows_are_unknown() -> None:
    for table in (VOICE, DRUM):
        for row in table:
            if row.unknown:
                assert "parameter" in row.name
            assert not (row.reserved and row.unknown)


def test_single_byte_rows_fit_their_documented_bit_span() -> None:
    for table in (VOICE, DRUM):
        for row in table:
            if row.bulk_hi is None and not row.reserved:
                assert row.shift + row.bits <= 8
    phase = _row(VOICE, 0, 145, "phase")
    assert phase.bits == 8 and phase.bulk_hi is None
    eight_bit_single = [
        row
        for row in VOICE
        if row.bulk_hi is None and not row.reserved and row.bits == 8
    ]
    assert eight_bit_single == [phase]


def test_tables_contain_voice_and_drum() -> None:
    assert params.TABLES[params.G_VOICE] is VOICE
    assert params.TABLES[params.G_DRUM] is DRUM
    assert params.TABLES[params.G_SETUP] is SETUP
    assert params.TABLES[params.G_PCTABLE] is PCTABLE
    assert params.TABLES[params.G_SWITCH] is SWITCH
    assert params.TABLES[params.G_MULTI] is MULTI
    assert params.TABLES[params.G_PERF] is PERF
    assert params.VOICE is VOICE
    assert params.DRUM is DRUM


def test_voice_and_drum_validate() -> None:
    VOICE.validate()
    DRUM.validate()


# --- Binding writes honour the documented data range -------------------------
# tests/test_model.py does not exist, so the Binding.set_user() and
# documented_range() tests live here next to the voice table they exercise.


def _synthetic_binding(
    encoding: params.Encoding,
    *,
    display_min: int | str | None = None,
    display_max: int | str | None = None,
) -> model.Binding:
    """A Binding for an invented row, used to reach the non-numeric case."""
    param = params.Param(
        name="invented",
        group=params.G_VOICE,
        subgroup=0,
        bulk=0,
        param=1,
        bits=7,
        shift=0,
        data_min=0,
        data_max=127,
        display_min=display_min,
        display_max=display_max,
        encoding=encoding,
    )
    return model.Binding(
        param=param,
        offset=0,
        offset_hi=None,
        width=7,
        shift=0,
        encoding=encoding,
    )


def test_documented_range_returns_the_manual_range() -> None:
    effect_mode = model.VOICE_BINDINGS.by_key["effect_mode"]
    assert effect_mode.encoding is params.RAW
    assert effect_mode.documented_range() == (0, 2)

    fine_tune = model.VOICE_BINDINGS.by_key["fine_tune"]
    assert fine_tune.encoding is params.OFFSET64
    assert fine_tune.documented_range() == (-63, 63)

    invented = _synthetic_binding(
        params.OFFSET64, display_min="low", display_max="high"
    )
    assert invented.documented_range() is None


def test_effect_mode_set_user_refuses_undefined_values() -> None:
    binding = model.VOICE_BINDINGS.by_key["effect_mode"]
    assert binding.param.bits == 7
    assert binding.documented_range() == (0, 2)

    data = bytearray(206)
    for value in (0, 1, 2):
        binding.set_user(data, value)
        assert binding.get(data) == value

    data[binding.offset] = 0x2A
    for value in (3, 127):
        with pytest.raises(ValueError, match="effect mode"):
            binding.set_user(data, value)
        assert data[binding.offset] == 0x2A


def test_set_still_accepts_values_outside_the_documented_range() -> None:
    # Low-level record construction is deliberately unrestricted.
    binding = model.VOICE_BINDINGS.by_key["effect_mode"]
    data = bytearray(206)
    for value in (3, 127):
        binding.set(data, value)
        assert binding.get(data) == value

    out = model.VOICE_BINDINGS.set(bytes(206), "effect_mode", 3)
    assert model.VOICE_BINDINGS.get(out, "effect_mode") == 3


@pytest.mark.parametrize(
    ("key", "top"),
    [
        ("wave_memory_bank", 3),
        ("fixed_mode_note_note_shift", 127),
    ],
)
def test_row_whose_data_range_fills_its_width_accepts_the_top(
    key: str, top: int
) -> None:
    binding = model.VOICE_BINDINGS.by_key[key]
    assert binding.documented_range() == (0, (1 << binding.width) - 1)

    data = bytearray(206)
    binding.set_user(data, top)
    assert binding.get(data) == top
