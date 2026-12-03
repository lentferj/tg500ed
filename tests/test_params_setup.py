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

"""Synthetic tests for the setup, program-change and switch-remote tables.

The expected rows below are a second, deliberately tedious transcription of
the TG500 MIDI Data Format (E2) sections (5), (6) and (7).  They contain no
voice, wave or preset names, and no hardware is involved.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from tg500 import messages, params
from tg500.params import PCTABLE, SETUP, SWITCH, Encoding, Param, ParamTable

#: One expected setup row: the second transcription of E2 section (5).
SetupCase = tuple[
    int,
    str,
    int,
    int | None,
    int,
    int,
    int | str | None,
    int | str | None,
    Encoding,
    bool,
]

#: (index, name, bulk, param, data_min, data_max, display_min, display_max,
#: encoding, reserved) for every setup row in E2 section (5).
SETUP_EXPECTED: list[SetupCase] = [
    (0, "master note shift", 0, 0, 1, 127, -63, 63, Encoding.OFFSET64, False),
    (1, "master fine tune", 1, 1, 1, 127, -63, 63, Encoding.OFFSET64, False),
    (2, "reserved", 2, None, 0, 0, None, None, Encoding.RESERVED, True),
    (3, "voice recieve ch", 3, 3, 0, 16, 1, "omni", Encoding.RAW, False),
    (4, "reserved", 4, None, 0, 0, None, None, Encoding.RESERVED, True),
    (5, "device number", 5, 5, 0, 17, "off", "all", Encoding.RAW, False),
    (6, "bulk protect switch", 6, 6, 0, 1, "off", "on", Encoding.RAW, False),
    (
        7,
        "program change switch",
        7,
        7,
        0,
        3,
        "off",
        "tbl",
        Encoding.RAW,
        False,
    ),
    (
        8,
        "volume control device number",
        8,
        8,
        0,
        119,
        0,
        119,
        Encoding.RAW,
        False,
    ),
    (9, "controller reset", 9, 9, 0, 1, "off", "on", Encoding.RAW, False),
    (10, "card 1 bank", 10, 10, 0, 1, "bank1", "bank2", Encoding.RAW, False),
    (11, "card 2 bank", 11, 11, 0, 1, "bank1", "bank2", Encoding.RAW, False),
    (12, "effect switch", 12, 12, 0, 1, "off", "on", Encoding.RAW, False),
    (13, "reserved", 13, None, 0, 0, None, None, Encoding.RESERVED, True),
    (
        14,
        "poly after touch switch",
        14,
        14,
        0,
        1,
        "off",
        "on",
        Encoding.RAW,
        False,
    ),
    (
        15,
        "control change switch",
        15,
        15,
        0,
        1,
        "off",
        "on",
        Encoding.RAW,
        False,
    ),
    (16, "output select", 16, 16, 0, 1, "norm", "indiv", Encoding.RAW, False),
    (
        17,
        "MC1 device number",
        17,
        17,
        0,
        121,
        0,
        "at",
        Encoding.RAW,
        False,
    ),
    (
        18,
        "MC2 device number",
        18,
        18,
        0,
        121,
        0,
        "at",
        Encoding.RAW,
        False,
    ),
    (
        19,
        "MC3 device number",
        19,
        19,
        0,
        121,
        0,
        "at",
        Encoding.RAW,
        False,
    ),
    (
        20,
        "MC4 device number",
        20,
        20,
        0,
        121,
        0,
        "at",
        Encoding.RAW,
        False,
    ),
    (21, "reserved", 21, None, 0, 0, None, None, Encoding.RESERVED, True),
    (22, "reserved", 22, None, 0, 0, None, None, Encoding.RESERVED, True),
    (23, "reserved", 23, None, 0, 0, None, None, Encoding.RESERVED, True),
    (24, "reserved", 24, None, 0, 0, None, None, Encoding.RESERVED, True),
    (25, "reserved", 25, None, 0, 0, None, None, Encoding.RESERVED, True),
    (26, "reserved", 26, None, 0, 0, None, None, Encoding.RESERVED, True),
    (27, "reserved", 27, None, 0, 0, None, None, Encoding.RESERVED, True),
    (28, "reserved", 28, None, 0, 0, None, None, Encoding.RESERVED, True),
    (29, "reserved", 29, None, 0, 0, None, None, Encoding.RESERVED, True),
    (30, "reserved", 30, None, 0, 0, None, None, Encoding.RESERVED, True),
    (31, "reserved", 31, None, 0, 0, None, None, Encoding.RESERVED, True),
]

#: The panel label printed in the NOTES column of E2 section (7).
SWITCH_LABELS = [
    "PLAY MODE",
    "EDIT COMPARE",
    "STORE/COPY",
    "UTILITY/SELECT",
    "<",
    ">",
    "PAGE",
    "MEMORY",
    "-1/NO",
    "+1/YES",
    "ENTER",
    "EXIT",
]

RESERVED_SETUP_ROWS = {2, 4, 13, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31}


def test_group_constants_match_the_parameter_group_table():
    assert (
        params.G_MULTI,
        params.G_PERF,
        params.G_VOICE,
        params.G_DRUM,
        params.G_SETUP,
        params.G_PCTABLE,
        params.G_SWITCH,
    ) == (0, 1, 2, 3, 4, 7, 8)
    # The setup tables are the ones this card owns; later cards add the
    # multi, performance, voice and drum tables to the same mapping.
    assert params.TABLES[params.G_SETUP] is SETUP
    assert params.TABLES[params.G_PCTABLE] is PCTABLE
    assert params.TABLES[params.G_SWITCH] is SWITCH


def test_encoding_constants_name_the_six_schemes():
    assert {
        params.OFFSET64,
        params.OFFSET128,
        params.OFFSET32,
        params.TWOS7,
        params.TWOS8X2,
        params.SIGNMAG,
    } == {
        Encoding.OFFSET64,
        Encoding.OFFSET128,
        Encoding.OFFSET32,
        Encoding.TWOS7,
        Encoding.TWOS8X2,
        Encoding.SIGNMAG,
    }
    assert params.RAW is Encoding.RAW
    assert params.ASCII is Encoding.ASCII
    assert params.RESERVED is Encoding.RESERVED
    assert params.UNKNOWN is Encoding.UNKNOWN


def test_table_sizes_are_the_manual_sizes():
    assert len(SETUP) == 32
    assert len(PCTABLE) == 2
    assert len(SWITCH) == 12
    assert len(tuple(SETUP)) == 32


def test_setup_rows_stay_in_bulk_order():
    assert [row.bulk for row in SETUP] == list(range(32))
    assert all(row.group == params.G_SETUP for row in SETUP)
    assert all(row.subgroup == 0 for row in SETUP)


@pytest.mark.parametrize(
    "case",
    SETUP_EXPECTED,
    ids=[f"{case[0]:02d}-{case[1]}" for case in SETUP_EXPECTED],
)
def test_each_setup_row_matches_e2(case: SetupCase) -> None:
    (
        index,
        name,
        bulk,
        param,
        data_min,
        data_max,
        display_min,
        display_max,
        encoding,
        reserved,
    ) = case
    row = SETUP.rows[index]
    assert row.name == name
    assert row.bulk == bulk
    assert row.param == param
    assert row.data_min == data_min
    assert row.data_max == data_max
    assert row.display_min == display_min
    assert row.display_max == display_max
    assert row.encoding is encoding
    assert row.reserved is reserved
    assert row.unknown is False
    assert row.bits == (0 if reserved else 7)
    assert row.shift == 0


def test_reserved_setup_rows_are_marked_explicitly():
    marked = {row.bulk for row in SETUP if row.reserved}
    assert marked == RESERVED_SETUP_ROWS
    for row in SETUP:
        if row.reserved:
            assert row.name == "reserved"
            assert row.param is None
            assert row.encoding is Encoding.RESERVED
            assert row.data_min == row.data_max == 0
            assert row.display_min is None
            assert row.display_max is None
            assert row.bits == row.shift == 0
        else:
            assert row.encoding is not Encoding.RESERVED


def test_pc_table_keeps_two_rows_for_sixty_four_subgroups():
    assert PCTABLE.subgroup_range == (0, 63)
    assert [row.name for row in PCTABLE] == ["bank(20)", "program number"]
    assert [row.bulk for row in PCTABLE] == [0, 1]
    assert [row.param for row in PCTABLE] == [0, 1]
    assert all(row.group == params.G_PCTABLE for row in PCTABLE)
    assert all(row.subgroup == 0 for row in PCTABLE)
    assert all(row.encoding is Encoding.RAW for row in PCTABLE)
    assert PCTABLE.rows[0].data_min == 0
    assert PCTABLE.rows[0].data_max == 127
    assert PCTABLE.rows[1].data_min == 0
    assert PCTABLE.rows[1].data_max == 63
    assert PCTABLE.rows[1].display_min == 0
    assert PCTABLE.rows[1].display_max == 63


def test_pc_table_indexes_expand_every_program_number():
    by_bulk = PCTABLE.by_bulk()
    by_param = PCTABLE.by_param()
    assert len(by_bulk) == 2 * 64
    assert len(by_param) == 2 * 64
    assert by_bulk[(7, 0, 0)].name == "bank(20)"
    assert by_bulk[(7, 63, 0)].name == "bank(20)"
    assert by_param[(7, 0, 1)].name == "program number"
    assert by_param[(7, 63, 1)].name == "program number"
    assert PCTABLE.get(7, 63, bulk=0).name == "bank(20)"
    assert PCTABLE.get(7, 40, param=1).name == "program number"


def test_switch_rows_carry_the_twelve_panel_labels():
    assert [row.note for row in SWITCH] == SWITCH_LABELS
    assert [row.name for row in SWITCH] == [f"SW{i + 1}" for i in range(12)]
    assert [row.param for row in SWITCH] == list(range(12))
    for row in SWITCH:
        assert row.group == params.G_SWITCH
        assert row.subgroup == 0
        assert row.bulk is None
        assert row.data_min == 0
        assert row.data_max == 0x7F
        assert row.display_min == "off"
        assert row.display_max == "on"
        assert row.encoding is Encoding.RAW
        assert row.reserved is False
        assert row.unknown is False


def test_switch_remote_table_is_the_parameter_change_group():
    assert SWITCH.rows[0].group == messages.SWITCH_REMOTE_GROUP
    assert SWITCH.rows[0].subgroup == messages.SWITCH_REMOTE_SUBGROUP
    assert messages.switch_remote(0, pressed=True) == messages.parameter_change(
        device=0,
        group=params.G_SWITCH,
        subgroup=0,
        param=0,
        value=0x7F,
    )


def test_shipped_tables_validate():
    assert SETUP.validate() is None
    assert PCTABLE.validate() is None
    assert SWITCH.validate() is None


def test_validate_rejects_a_duplicate_bulk_key():
    row = SETUP.rows[3]
    table = ParamTable("dup-bulk", (row, replace(row, name="duplicate")))
    with pytest.raises(ValueError, match="duplicate bulk key"):
        table.validate()


def test_validate_rejects_a_duplicate_parameter_key():
    row = SETUP.rows[3]
    table = ParamTable(
        "dup-param",
        (row, replace(row, name="duplicate", bulk=99)),
    )
    with pytest.raises(ValueError, match="duplicate param key"):
        table.validate()


def test_validate_expands_a_subgroup_range_before_checking_duplicates():
    row = SETUP.rows[3]
    table = ParamTable(
        "dup-range",
        (row, replace(row, name="duplicate")),
        subgroup_range=(0, 3),
    )
    with pytest.raises(ValueError, match="duplicate bulk key"):
        table.validate()


@pytest.mark.parametrize(
    "changes",
    [
        {"bits": -1},
        {"bits": 0},
        {"bits": 15},
        {"shift": -1},
        {"bits": 4, "shift": 4, "data_max": 15, "display_max": 15},
        {"bits": 8, "shift": 1},
        {"data_max": 128},
        {"data_min": 20, "data_max": 10},
    ],
)
def test_validate_rejects_bad_bit_and_data_ranges(changes: dict[str, Any]):
    row = replace(SETUP.rows[3], **changes)
    table = ParamTable("bad-range", (row,))
    with pytest.raises(ValueError):
        table.validate()


def test_validate_accepts_a_packed_bit_field():
    row = replace(
        SETUP.rows[3],
        bits=4,
        shift=2,
        data_max=15,
        display_max=15,
    )
    assert ParamTable("packed", (row,)).validate() is None


@pytest.mark.parametrize(
    "changes",
    [
        {"reserved": True},
        {"reserved": True, "encoding": Encoding.RESERVED},
        {"unknown": True},
    ],
)
def test_validate_rejects_inconsistent_known_rows(
    changes: dict[str, Any],
) -> None:
    row = replace(SETUP.rows[3], **changes)
    table = ParamTable("bad-flags", (row,))
    with pytest.raises(ValueError):
        table.validate()


@pytest.mark.parametrize(
    "changes",
    [
        {"encoding": Encoding.RAW},
        {"param": 3},
        {"bits": 1},
        {"data_max": 1},
        {"display_min": 0},
        {"unknown": True},
    ],
)
def test_validate_rejects_inconsistent_reserved_rows(
    changes: dict[str, Any],
) -> None:
    row = replace(SETUP.rows[2], **changes)
    table = ParamTable("bad-reserved", (row,))
    with pytest.raises(ValueError):
        table.validate()


def test_validate_accepts_an_explicitly_unknown_row():
    row = replace(
        SETUP.rows[3],
        name="???",
        encoding=Encoding.UNKNOWN,
        unknown=True,
        param=None,
        bits=0,
        data_min=0,
        data_max=0,
        display_min=None,
        display_max=None,
    )
    assert ParamTable("unknown-ok", (row,)).validate() is None


def test_validate_rejects_unknown_without_the_unknown_flag():
    row = replace(SETUP.rows[3], encoding=Encoding.UNKNOWN)
    with pytest.raises(ValueError, match="UNKNOWN needs unknown=True"):
        ParamTable("bad-unknown", (row,)).validate()


def test_validate_rejects_reversed_display_range():
    row = replace(SETUP.rows[3], display_min=16, display_max=1)
    with pytest.raises(ValueError, match="display range"):
        ParamTable("bad-display", (row,)).validate()


def test_by_bulk_and_by_param_lookups():
    by_bulk = SETUP.by_bulk()
    by_param = SETUP.by_param()
    assert len(by_bulk) == 32
    assert len(by_param) == 18
    assert by_bulk[(4, 0, 3)].name == "voice recieve ch"
    assert by_bulk[(4, 0, 16)].name == "output select"
    assert (4, 0, 2) in by_bulk
    assert (4, 0, 2) not in by_param
    assert by_param[(4, 0, 5)].name == "device number"
    assert SETUP.get(4, 0, bulk=5) is SETUP.rows[5]
    assert SETUP.get(4, 0, param=5) is SETUP.rows[5]


def test_get_rejects_a_missing_row_and_an_ambiguous_call():
    with pytest.raises(KeyError):
        SETUP.get(4, 0, bulk=99)
    with pytest.raises(ValueError):
        SETUP.get(4, 0)
    with pytest.raises(ValueError):
        SETUP.get(4, 0, bulk=0, param=0)


def test_switch_rows_are_keyed_only_by_parameter_number():
    assert len(SWITCH.by_bulk()) == 0
    assert len(SWITCH.by_param()) == 12
    assert SWITCH.by_param()[(8, 0, 11)].note == "EXIT"


def test_param_is_frozen():
    row = SETUP.rows[0]
    assert isinstance(row, Param)
    with pytest.raises(AttributeError):
        row.name = "changed"  # type: ignore[misc]
