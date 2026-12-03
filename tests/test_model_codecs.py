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

"""Synthetic tests for the numeric value codecs.

The expected wire values below are a second transcription of the examples and
ranges in Yamaha's *TG500 MIDI Data Format* (E2) sections (1)..(5).  Every
record row is looked up from the parameter tables; no record bytes are built
and no MIDI port is opened.  No voice, performance, multi, drum or wave name
is used.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from tg500 import model, params

#: (label, table, sub-group, row name, bulk, value, wire) for a table row.
RowCase = tuple[
    str,
    params.ParamTable,
    int,
    str,
    int | None,
    int,
    int,
]


def _row(
    table: params.ParamTable,
    subgroup: int,
    name: str,
    *,
    bulk: int | None = None,
) -> params.Param:
    """Return the one table row matching every supplied field."""
    for row in table.rows:
        if row.subgroup != subgroup or row.name != name:
            continue
        if bulk is not None and row.bulk != bulk:
            continue
        return row
    raise AssertionError(f"no row {name!r} at sub-group {subgroup} bulk {bulk}")


#: The six numerical schemes at their documented boundaries and examples.
SCHEME_EXAMPLES: list[tuple[params.Encoding, int, list[tuple[int, int]]]] = [
    (
        params.OFFSET64,
        7,
        [(-63, 1), (-1, 63), (0, 64), (1, 65), (63, 127)],
    ),
    (
        params.OFFSET128,
        8,
        [(-127, 1), (-1, 127), (0, 128), (1, 129), (127, 255)],
    ),
    (
        params.OFFSET32,
        6,
        [(-31, 1), (-1, 31), (0, 32), (1, 33), (31, 63)],
    ),
    (
        params.TWOS7,
        7,
        [(-63, 0x41), (-1, 0x7F), (0, 0x00), (1, 0x01), (63, 0x3F)],
    ),
    (
        params.TWOS8X2,
        8,
        [
            (-128, 0x80),
            (-2, 0xFE),
            (-1, 0xFF),
            (0, 0x00),
            (1, 0x01),
            (127, 0x7F),
        ],
    ),
    (
        params.SIGNMAG,
        4,
        [
            (-7, 0x0F),
            (-5, 0x0D),
            (-1, 0x09),
            (0, 0x00),
            (1, 0x01),
            (5, 0x05),
            (7, 0x07),
        ],
    ),
    (
        params.SIGNMAG,
        5,
        [
            (-15, 0x1F),
            (-12, 0x1C),
            (-1, 0x11),
            (0, 0x00),
            (1, 0x01),
            (12, 0x0C),
            (15, 0x0F),
        ],
    ),
]

#: Representative rows from every table family, including packed fields.
ROW_CASES: list[RowCase] = [
    ("setup offset64 min", params.SETUP, 0, "master note shift", 0, -63, 1),
    ("setup offset64 zero", params.SETUP, 0, "master note shift", 0, 0, 64),
    ("setup offset64 max", params.SETUP, 0, "master note shift", 0, 63, 127),
    ("setup raw device number", params.SETUP, 0, "device number", 5, 17, 17),
    ("setup raw bulk protect", params.SETUP, 0, "bulk protect switch", 6, 1, 1),
    ("multi offset64 tune", params.MULTI, 1, "inst tune", 99, -5, 59),
    ("multi packed pan min", params.MULTI, 1, "inst pan", 101, -31, 1),
    ("multi packed pan max", params.MULTI, 1, "inst pan", 101, 31, 63),
    ("multi packed bank", params.MULTI, 1, "inst memory bank", 94, 3, 3),
    ("perf packed detune", params.PERF, 1, "layer detune", 89, -5, 13),
    ("perf packed detune max", params.PERF, 1, "layer detune", 89, 7, 7),
    ("perf twos8x2 aeg -1", params.PERF, 1, "layer AEG R1", 100, -1, 255),
    ("perf twos8x2 aeg min", params.PERF, 1, "layer AEG R1", 100, -63, 193),
    ("perf twos8x2 aeg max", params.PERF, 1, "layer AEG R1", 100, 63, 63),
    (
        "perf twos8x2 cutoff min",
        params.PERF,
        1,
        "layer filter cutoff",
        110,
        -127,
        129,
    ),
    (
        "perf twos8x2 cutoff max",
        params.PERF,
        1,
        "layer filter cutoff",
        110,
        127,
        127,
    ),
    (
        "perf packed signmag pair",
        params.PERF,
        1,
        "layer effect send velocity sensitivity",
        94,
        -7,
        0x0F,
    ),
    (
        "voice offset128 cutoff min",
        params.VOICE,
        0,
        "after touch cutoff range",
        101,
        -127,
        1,
    ),
    (
        "voice offset128 cutoff -1",
        params.VOICE,
        0,
        "after touch cutoff range",
        101,
        -1,
        127,
    ),
    (
        "voice offset128 cutoff max",
        params.VOICE,
        0,
        "after touch cutoff range",
        101,
        127,
        255,
    ),
    (
        "voice signmag5 pitch bend -12",
        params.VOICE,
        0,
        "after touch pitch bend range",
        105,
        -12,
        0x1C,
    ),
    (
        "voice signmag5 pitch bend +12",
        params.VOICE,
        0,
        "after touch pitch bend range",
        105,
        12,
        0x0C,
    ),
    (
        "voice packed signmag",
        params.VOICE,
        0,
        "velocity sensitivity",
        136,
        -7,
        0x0F,
    ),
    (
        "voice fixed note pair",
        params.VOICE,
        0,
        "fixed mode note#/note shift",
        122,
        63,
        63,
    ),
    (
        "voice frequency fix pair",
        params.VOICE,
        0,
        "frequency fix switch",
        122,
        1,
        1,
    ),
    ("drum packed pan min", params.DRUM, 36, "pan", 93, -31, 1),
    ("drum packed pan zero", params.DRUM, 36, "pan", 93, 0, 32),
    ("drum offset64 fine tune", params.DRUM, 36, "fine tune", 91, -5, 59),
    ("drum offset64 note shift min", params.DRUM, 36, "note shift", 92, -48, 16),
    ("drum offset64 note shift max", params.DRUM, 36, "note shift", 92, 36, 100),
    (
        "drum packed signmag",
        params.DRUM,
        36,
        "effect send velocity sensitivity",
        96,
        -7,
        0x0F,
    ),
    ("drum raw two-byte wave", params.DRUM, 36, "wave number", 87, 244, 244),
]


@pytest.mark.parametrize(
    ("encoding", "bits", "pairs"),
    SCHEME_EXAMPLES,
    ids=[
        "offset64",
        "offset128",
        "offset32",
        "twos7",
        "twos8x2",
        "signmag4",
        "signmag5",
    ],
)
def test_scheme_examples_have_the_documented_wire_values(
    encoding: params.Encoding,
    bits: int,
    pairs: list[tuple[int, int]],
) -> None:
    for value, wire in pairs:
        assert model.encode(encoding, value, bits) == wire
        assert model.decode(encoding, wire, bits) == value


@pytest.mark.parametrize(
    ("encoding", "bits", "values"),
    [
        (params.OFFSET32, 6, list(range(-31, 32))),
        (params.SIGNMAG, 4, list(range(-7, 8))),
        (params.SIGNMAG, 5, list(range(-15, 16))),
        (params.TWOS7, 7, list(range(-63, 64))),
    ],
    ids=["offset32", "signmag4", "signmag5", "twos7"],
)
def test_every_value_in_a_small_range_round_trips(
    encoding: params.Encoding,
    bits: int,
    values: Sequence[int],
) -> None:
    for value in values:
        wire = model.encode(encoding, value, bits)
        assert 0 <= wire <= (1 << bits) - 1
        assert model.decode(encoding, wire, bits) == value


@pytest.mark.parametrize(
    ("encoding", "bits", "values"),
    [
        (params.OFFSET64, 7, (-63, -62, -1, 0, 1, 62, 63)),
        (params.OFFSET128, 8, (-127, -126, -64, -1, 0, 1, 63, 126, 127)),
        (params.TWOS8X2, 8, (-128, -127, -65, -2, -1, 0, 1, 64, 126, 127)),
    ],
    ids=["offset64", "offset128", "twos8x2"],
)
def test_sampled_wide_ranges_round_trip(
    encoding: params.Encoding,
    bits: int,
    values: Sequence[int],
) -> None:
    for value in values:
        wire = model.encode(encoding, value, bits)
        assert model.decode(encoding, wire, bits) == value


@pytest.mark.parametrize(
    ("encoding", "bits", "low", "high"),
    [
        (params.OFFSET64, 7, -63, 63),
        (params.OFFSET128, 8, -127, 127),
        (params.OFFSET32, 6, -31, 31),
        (params.TWOS7, 7, -63, 63),
        (params.TWOS8X2, 8, -128, 127),
        (params.SIGNMAG, 4, -7, 7),
        (params.SIGNMAG, 5, -15, 15),
        (params.RAW, 4, 0, 127),
    ],
    ids=[
        "offset64",
        "offset128",
        "offset32",
        "twos7",
        "twos8x2",
        "signmag4",
        "signmag5",
        "raw",
    ],
)
def test_encode_refuses_values_outside_the_scheme_range(
    encoding: params.Encoding,
    bits: int,
    low: int,
    high: int,
) -> None:
    with pytest.raises(ValueError, match="value must be"):
        model.encode(encoding, low - 1, bits)
    with pytest.raises(ValueError, match="value must be"):
        model.encode(encoding, high + 1, bits)


@pytest.mark.parametrize(
    ("encoding", "bits", "wire"),
    [
        (params.OFFSET64, 7, 0),
        (params.OFFSET64, 7, 128),
        (params.OFFSET32, 6, 0),
        (params.OFFSET32, 6, 64),
        (params.OFFSET128, 8, 0),
        (params.OFFSET128, 8, 256),
        (params.TWOS7, 7, 64),
        (params.TWOS7, 7, 128),
        (params.TWOS8X2, 8, 256),
        (params.SIGNMAG, 4, 16),
        (params.RAW, 4, 16),
    ],
    ids=[
        "offset64-zero",
        "offset64-high",
        "offset32-zero",
        "offset32-high",
        "offset128-zero",
        "offset128-high",
        "twos7-minus64",
        "twos7-high",
        "twos8x2-high",
        "signmag4-high",
        "raw4-high",
    ],
)
def test_decode_refuses_wire_values_outside_the_field_or_range(
    encoding: params.Encoding,
    bits: int,
    wire: int,
) -> None:
    with pytest.raises(ValueError, match="wire"):
        model.decode(encoding, wire, bits)


@pytest.mark.parametrize("bits", [0, -1, 15])
def test_an_impossible_field_width_is_refused(bits: int) -> None:
    with pytest.raises(ValueError, match="bit width"):
        model.encode(params.OFFSET64, 0, bits)
    with pytest.raises(ValueError, match="bit width"):
        model.decode(params.OFFSET64, 0, bits)


@pytest.mark.parametrize(
    "encoding",
    [params.ASCII, params.RESERVED, params.UNKNOWN],
    ids=["ascii", "reserved", "unknown"],
)
def test_non_numeric_schemes_refuse_everywhere(
    encoding: params.Encoding,
) -> None:
    assert model.is_signed(encoding) is False
    with pytest.raises(ValueError, match="cannot"):
        model.encode(encoding, 0, 7)
    with pytest.raises(ValueError, match="cannot"):
        model.decode(encoding, 0, 7)
    with pytest.raises(ValueError, match="cannot"):
        model.scheme_range(encoding, 7)


def test_table_rows_with_non_numeric_schemes_refuse() -> None:
    name_row = _row(params.MULTI, 0, "multi name top", bulk=73)
    reserved_row = _row(params.MULTI, 0, "reserved", bulk=0)
    unknown_row = _row(params.MULTI, 0, "effect1 parameter2", bulk=None)
    for row in (name_row, reserved_row, unknown_row):
        with pytest.raises(ValueError, match="cannot"):
            model.encode_param(row, 0)
        with pytest.raises(ValueError, match="cannot"):
            model.decode_param(row, 0)
        with pytest.raises(ValueError, match="cannot"):
            model.encode_bytes(row, 0)


def test_scheme_range_is_the_single_range_table() -> None:
    assert model.scheme_range(params.OFFSET64, 7) == (-63, 63)
    assert model.scheme_range(params.OFFSET128, 8) == (-127, 127)
    assert model.scheme_range(params.OFFSET32, 6) == (-31, 31)
    assert model.scheme_range(params.TWOS7, 7) == (-63, 63)
    assert model.scheme_range(params.TWOS8X2, 8) == (-128, 127)
    assert model.scheme_range(params.SIGNMAG, 4) == (-7, 7)
    assert model.scheme_range(params.SIGNMAG, 5) == (-15, 15)
    assert model.scheme_range(params.RAW, 4) == (0, 0x7F)
    assert model.scheme_range(params.RAW, 8) == (0, 0xFF)


def test_is_signed_names_the_six_signed_schemes() -> None:
    signed = [
        params.OFFSET64,
        params.OFFSET128,
        params.OFFSET32,
        params.TWOS7,
        params.TWOS8X2,
        params.SIGNMAG,
    ]
    unsigned = [params.RAW, params.ASCII, params.RESERVED, params.UNKNOWN]
    assert all(model.is_signed(encoding) for encoding in signed)
    assert not any(model.is_signed(encoding) for encoding in unsigned)


def test_raw_values_are_masked_to_the_field_width() -> None:
    assert model.encode(params.RAW, 0x7F, 4) == 0x0F
    assert model.encode(params.RAW, 0x7F, 7) == 0x7F
    assert model.encode(params.RAW, 0x05, 3) == 0x05
    assert model.decode(params.RAW, 0x0F, 4) == 0x0F


@pytest.mark.parametrize(
    "case",
    ROW_CASES,
    ids=[case[0] for case in ROW_CASES],
)
def test_table_rows_encode_and_decode(case: RowCase) -> None:
    _, table, subgroup, name, bulk, value, wire = case
    row = _row(table, subgroup, name, bulk=bulk)
    assert model.encode_param(row, value) == wire
    assert model.decode_param(row, wire) == value
    assert model.encode(row.encoding, value, row.bits) == wire
    assert model.decode(row.encoding, wire, row.bits) == value


def test_two_byte_fields_split_most_significant_seven_bits_first() -> None:
    cutoff = _row(params.VOICE, 0, "after touch cutoff range", bulk=101)
    assert model.encode_param(cutoff, -1) == 127
    assert model.encode_bytes(cutoff, -1) == (0x00, 0x7F)

    aeg = _row(params.PERF, 1, "layer AEG R1", bulk=100)
    assert model.encode_param(aeg, -2) == 254
    assert model.encode_bytes(aeg, -2) == (0x01, 0x7E)
    assert model.decode_bytes(aeg, (0x01, 0x7E)) == -2
    # An eight-bit -1 is the wire integer 255, which splits as 0x01 0x7F.
    assert model.encode_param(aeg, -1) == 255
    assert model.encode_bytes(aeg, -1) == (0x01, 0x7F)
    assert model.decode_bytes(aeg, (0x01, 0x7F)) == -1

    pitch = _row(params.VOICE, 0, "after touch pitch bend range", bulk=105)
    assert model.encode_bytes(pitch, -12) == (0x00, 0x1C)
    assert model.decode_bytes(pitch, (0x00, 0x1C)) == -12


def test_packed_and_paired_rows_choose_the_right_byte_count() -> None:
    detune = _row(params.PERF, 1, "layer detune", bulk=89)
    assert model.encode_bytes(detune, -5) == (0x0D,)
    assert model.decode_bytes(detune, (0x0D,)) == -5

    fixed = _row(params.VOICE, 0, "fixed mode note#/note shift", bulk=122)
    assert model.encode_bytes(fixed, 63) == (0x00, 0x3F)
    assert model.decode_bytes(fixed, (0x00, 0x3F)) == 63

    fix_switch = _row(params.VOICE, 0, "frequency fix switch", bulk=122)
    assert model.encode_bytes(fix_switch, 1) == (0x00, 0x01)
    assert model.decode_bytes(fix_switch, (0x00, 0x01)) == 1

    wave = _row(params.DRUM, 36, "wave number", bulk=87)
    assert model.encode_bytes(wave, 244) == (0x01, 0x74)
    assert model.decode_bytes(wave, (0x01, 0x74)) == 244


def test_decode_bytes_refuses_the_wrong_number_of_bytes() -> None:
    single = _row(params.SETUP, 0, "master note shift", bulk=0)
    double = _row(params.VOICE, 0, "after touch cutoff range", bulk=101)
    with pytest.raises(ValueError, match="expects 1 byte"):
        model.decode_bytes(single, (0x00, 0x00))
    with pytest.raises(ValueError, match="expects 2 byte"):
        model.decode_bytes(double, (0x00,))
    with pytest.raises(ValueError, match="expects 2 byte"):
        model.decode_bytes(double, (0x00, 0x00, 0x00))
