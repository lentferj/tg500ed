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

"""Synthetic tests for bulk-dump records and their name fields.

Every record here is built in memory from invented, generic names.  No
Yamaha voice, performance, multi, drum, wave or preset name is used, and no
MIDI port is opened.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from tg500 import dumps, messages

#: (format, kind, data length, invented name) for the five TG500 formats.
RECORD_CASES = [
    (dumps.FMT_VOICE, dumps.VOICE, 206, "TEST PAD"),
    (dumps.FMT_DRUM, dumps.DRUM, 675, "DEMO KIT"),
    (dumps.FMT_PERF, dumps.PERFORMANCE, 256, "BASS MX1"),
    (dumps.FMT_MULTI, dumps.MULTI, 254, "MULTI"),
    (dumps.FMT_SETUP, dumps.SETUP, 288, "SETUP 01"),
]


def _payload(length: int, name: str, fill: int = 0x11) -> bytes:
    """Build synthetic record data with ``name`` at the documented field."""
    raw = name.encode("ascii")
    assert len(raw) <= dumps.NAME_LENGTH
    data = bytearray([fill]) * length
    data[dumps.NAME_SLICE] = raw.ljust(dumps.NAME_LENGTH, b" ")
    return bytes(data)


def _frame(fmt: str, mt: int, mn: int, data: bytes, device: int = 0x0E) -> bytes:
    """Build a complete bulk-dump frame around ``data``."""
    return messages.bulk_dump(device=device, fmt=fmt, mt=mt, mn=mn, data=data)


@pytest.mark.parametrize(("fmt", "kind", "length", "name"), RECORD_CASES)
def test_every_tg500_format_parses_and_rebuilds(
    fmt: str, kind: str, length: int, name: str
) -> None:
    data = _payload(length, name)
    frame = _frame(fmt, 0x03, 0x2A, data)

    record = dumps.parse_dump(frame)

    assert record.kind == kind
    assert record.fmt == fmt
    assert record.mt == 0x03
    assert record.mn == 0x2A
    assert record.data == data
    assert len(record.data) == length
    assert len(record.raw) == length + 34
    assert record.raw == frame
    assert record.checksum_ok is True
    assert record.name == name
    assert record.name == dumps.decode_name(record.data[dumps.NAME_SLICE])
    assert dumps.build_dump(record) == frame


def test_setup_and_voice_frames_have_the_documented_shapes() -> None:
    setup_data = bytes(288)
    setup_frame = _frame(dumps.FMT_SETUP, 0x00, 0x00, setup_data)
    assert len(setup_frame) == 322
    setup = dumps.parse_dump(setup_frame)
    assert setup.mt == 0
    assert setup.mn == 0
    assert setup.checksum_ok is True
    # Setup has no documented name row; zero bytes are not readable ASCII.
    assert setup.name == dumps.UNKNOWN_NAME
    assert dumps.build_dump(setup) == setup_frame

    voice_frame = _frame(dumps.FMT_VOICE, 0x03, 0x2A, _payload(206, "VOICE 01"))
    assert len(voice_frame) == 240
    voice = dumps.parse_dump(voice_frame)
    assert voice.mt == 0x03
    assert voice.mn == 0x2A
    assert voice.checksum_ok is True
    assert voice.name == "VOICE 01"


def test_name_is_eight_bytes_space_padded_and_strips_only_trailing_spaces() -> None:
    assert dumps.encode_name("ABCDEFGH") == b"ABCDEFGH"
    assert dumps.encode_name("ABC") == b"ABC     "
    assert dumps.decode_name(b"ABC     ") == "ABC"
    assert dumps.decode_name(b"AB C    ") == "AB C"
    assert dumps.encode_name("AB C") == b"AB C    "


def test_empty_name_is_eight_spaces_and_decodes_to_empty() -> None:
    assert dumps.encode_name("") == b"        "
    assert dumps.decode_name(b"        ") == ""


def test_name_accepts_the_0x20_and_0x7f_boundaries() -> None:
    raw = b"ABC\x7fXYZ!"
    assert len(raw) == dumps.NAME_LENGTH
    assert dumps.decode_name(raw) == "ABC\x7fXYZ!"
    assert dumps.encode_name("ABC\x7fXYZ!") == raw
    assert dumps.decode_name(b"\x20" * 8) == ""


def test_name_refuses_non_ascii() -> None:
    with pytest.raises(ValueError, match="ASCII"):
        dumps.encode_name("CAFÉ PAD")


def test_name_refuses_more_than_eight_characters() -> None:
    with pytest.raises(ValueError, match="at most 8"):
        dumps.encode_name("NINECHARS")


def test_name_refuses_a_control_character() -> None:
    with pytest.raises(ValueError, match="0x1F"):
        dumps.encode_name("ABC\x1fDEFG")


def test_decode_name_refuses_a_bad_byte_or_wrong_length() -> None:
    with pytest.raises(ValueError, match="0x1F"):
        dumps.decode_name(b"ABC\x1f    ")
    with pytest.raises(ValueError, match="8 bytes"):
        dumps.decode_name(b"SEVEN77")


def test_name_field_is_the_same_slice_for_every_group() -> None:
    for kind in (
        dumps.VOICE,
        dumps.DRUM,
        dumps.PERFORMANCE,
        dumps.MULTI,
        dumps.SETUP,
    ):
        assert dumps.name_field(kind) == slice(73, 81)
    assert dumps.NAME_OFFSET == 73
    assert dumps.NAME_LENGTH == 8
    with pytest.raises(ValueError, match="unknown record kind"):
        dumps.name_field("wave")


def test_build_dump_writes_a_changed_name_and_recomputes_the_checksum() -> None:
    original = _frame(dumps.FMT_VOICE, 0x03, 0x2A, _payload(206, "OLD NAME"))
    record = dumps.parse_dump(original)

    rebuilt = dumps.build_dump(replace(record, name="NewCase"))

    assert rebuilt != original
    parsed = dumps.parse_dump(rebuilt)
    assert parsed.name == "NewCase"
    assert parsed.data[dumps.NAME_SLICE] == b"NewCase "
    assert parsed.checksum_ok is True
    assert parsed.data[: dumps.NAME_OFFSET] == record.data[: dumps.NAME_OFFSET]
    assert (
        parsed.data[dumps.NAME_OFFSET + dumps.NAME_LENGTH :]
        == (record.data[dumps.NAME_OFFSET + dumps.NAME_LENGTH :])
    )
    # The parsed record is frozen and its payload is unchanged by the rebuild.
    assert record.name == "OLD NAME"
    assert record.data[dumps.NAME_SLICE] == b"OLD NAME"


def test_build_dump_refuses_bad_names_and_bad_payloads() -> None:
    record = dumps.parse_dump(
        _frame(dumps.FMT_VOICE, 0x03, 0x2A, _payload(206, "TEST PAD"))
    )
    with pytest.raises(ValueError, match="at most 8"):
        dumps.build_dump(replace(record, name="NINECHARS"))
    with pytest.raises(ValueError, match="ASCII"):
        dumps.build_dump(replace(record, name="CAFÉ PAD"))
    with pytest.raises(ValueError, match="206 bytes, got 205"):
        dumps.build_dump(replace(record, data=bytes(205)))
    with pytest.raises(ValueError, match="does not match"):
        dumps.build_dump(replace(record, kind=dumps.MULTI))


def test_build_dump_keeps_the_device_from_raw_and_defaults_to_zero() -> None:
    parsed = dumps.parse_dump(
        _frame(dumps.FMT_VOICE, 0x03, 0x2A, _payload(206, "TEST PAD"), device=0x0E)
    )
    assert messages.parse(dumps.build_dump(parsed)).device == 0x0E

    handmade = dumps.Record(
        kind=dumps.VOICE,
        fmt=dumps.FMT_VOICE,
        mt=0,
        mn=1,
        data=_payload(206, "HANDMADE"),
        name="HANDMADE",
        raw=b"",
        checksum_ok=True,
    )
    assert messages.parse(dumps.build_dump(handmade)).device == 0


def test_build_dump_refuses_a_non_dump_raw_frame() -> None:
    record = dumps.parse_dump(
        _frame(dumps.FMT_VOICE, 0x03, 0x2A, _payload(206, "TEST PAD"))
    )
    raw = messages.parameter_change(device=0, group=2, subgroup=0, param=1, value=2)
    with pytest.raises(ValueError, match="raw frame is not a bulk dump"):
        dumps.build_dump(replace(record, raw=raw))


def test_build_dump_refuses_to_write_a_name_past_a_short_payload() -> None:
    record = dumps.Record(
        kind=dumps.SETUP,
        fmt=dumps.FMT_SY85_SETUP,
        mt=0,
        mn=0,
        data=bytes(50),
        name="SHORT",
        raw=b"",
        checksum_ok=True,
    )
    with pytest.raises(ValueError, match="too short"):
        dumps.build_dump(record)


def test_unreadable_name_becomes_question_mark_and_still_round_trips() -> None:
    data = bytearray(_payload(206, "TEST PAD"))
    data[dumps.NAME_OFFSET] = 0x01
    frame = _frame(dumps.FMT_VOICE, 0x03, 0x2A, bytes(data))

    record = dumps.parse_dump(frame)

    assert record.name == dumps.UNKNOWN_NAME
    assert dumps.build_dump(record) == frame


def test_an_all_space_name_in_a_record_round_trips() -> None:
    data = bytearray(_payload(206, "TEST PAD"))
    data[dumps.NAME_SLICE] = b"        "
    frame = _frame(dumps.FMT_VOICE, 0x03, 0x2A, bytes(data))

    record = dumps.parse_dump(frame)

    assert record.name == ""
    assert dumps.build_dump(record) == frame


def test_unknown_format_is_refused() -> None:
    frame = _frame("9999ZZ", 0, 0, bytes(206))
    with pytest.raises(ValueError, match="unknown bulk format"):
        dumps.parse_dump(frame)
    with pytest.raises(ValueError, match="unknown bulk format"):
        dumps.format_spec("9999ZZ")


def test_wrong_data_length_is_refused() -> None:
    frame = _frame(dumps.FMT_VOICE, 0x03, 0x2A, bytes(205))
    with pytest.raises(ValueError, match="206 bytes, got 205"):
        dumps.parse_dump(frame)


def test_truncated_frame_is_refused() -> None:
    frame = _frame(dumps.FMT_VOICE, 0x03, 0x2A, bytes(206))
    with pytest.raises(ValueError, match="F7"):
        dumps.parse_dump(frame[:-1])


def test_bad_checksum_is_reported_not_raised() -> None:
    frame = bytearray(_frame(dumps.FMT_VOICE, 0x03, 0x2A, _payload(206, "TEST PAD")))
    frame[-2] = (frame[-2] + 1) % 128

    record = dumps.parse_dump(bytes(frame))

    assert record.checksum_ok is False
    assert record.name == "TEST PAD"
    rebuilt = dumps.build_dump(record)
    assert dumps.parse_dump(rebuilt).checksum_ok is True


def test_non_dump_frames_are_refused_by_parse_dump() -> None:
    change = messages.parameter_change(device=0, group=2, subgroup=0, param=1, value=2)
    request = messages.bulk_request(device=0, fmt=dumps.FMT_VOICE, mt=0, mn=0)
    with pytest.raises(ValueError, match="not a bulk dump"):
        dumps.parse_dump(change)
    with pytest.raises(ValueError, match="not a bulk dump"):
        dumps.parse_dump(request)


def test_records_from_bytes_finds_dumps_among_other_frames_and_active_sensing() -> None:
    voice = _frame(dumps.FMT_VOICE, 0x03, 0x2A, _payload(206, "TEST PAD"))
    multi = _frame(dumps.FMT_MULTI, 0x00, 0x02, _payload(254, "MULTI"))
    change = messages.parameter_change(device=0, group=2, subgroup=0, param=1, value=2)
    stream = voice + b"\xfe" + change + multi[:20] + b"\xfe" + multi[20:]

    records = dumps.records_from_bytes(stream)

    assert [record.fmt for record in records] == [dumps.FMT_VOICE, dumps.FMT_MULTI]
    assert [record.name for record in records] == ["TEST PAD", "MULTI"]
    frames = dumps.parse_frames(stream)
    assert [frame.kind for frame in frames] == [
        messages.KIND_BULK_DUMP,
        messages.KIND_PARAMETER_CHANGE,
        messages.KIND_BULK_DUMP,
    ]


def test_sy85_setup_format_is_recognised_but_unverified() -> None:
    assert dumps.FMT_SY85_SETUP in dumps.FORMATS
    assert dumps.format_spec(dumps.FMT_SY85_SETUP) == (dumps.SETUP, None)
    assert dumps.is_verified(dumps.FMT_SY85_SETUP) is False
    assert dumps.is_verified(dumps.FMT_SETUP) is True
    assert dumps.is_verified("9999ZZ") is False

    frame = _frame(dumps.FMT_SY85_SETUP, 0x00, 0x00, _payload(200, "SY85 01"))
    record = dumps.parse_dump(frame)

    assert record.kind == dumps.SETUP
    assert record.fmt == dumps.FMT_SY85_SETUP
    assert record.name == "SY85 01"
    assert record.checksum_ok is True
    assert dumps.build_dump(record) == frame
