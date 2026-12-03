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

"""Synthetic tests for the SysEx frame builders, checksums and parsers."""

from __future__ import annotations

import pytest

from tg500 import messages
from tg500.messages import Message


def _segment(fmt: str, mt: int, mn: int, data: bytes = b"") -> bytes:
    """Build the checksum-covered segment independently of the module."""
    return b"LM  " + fmt.encode("ascii") + bytes(14) + bytes([mt, mn]) + data


def _expected_checksum(segment: bytes) -> int:
    """Compute the seventh-bit two's complement without calling the module."""
    return (128 - sum(segment) % 128) % 128


def test_parameter_change_exact_layout():
    frame = messages.parameter_change(
        device=0x05, group=2, subgroup=0x00, param=0x0123, value=0x0456
    )
    assert frame == bytes(
        [0xF0, 0x43, 0x15, 0x29, 0x02, 0x00, 0x02, 0x23, 0x08, 0x56, 0xF7]
    )


def test_master_tune_exact_layout():
    frame = messages.master_tune(device=0x0F, value=0x40)
    assert frame == bytes([0xF0, 0x43, 0x1F, 0x04, 0x40, 0x40, 0xF7])


def test_bulk_dump_exact_layout():
    data = bytes([0x00, 0x01, 0x7F])
    body = _segment("0065VC", 0x00, 0x2A, data)
    assert len(body) == 29
    frame = messages.bulk_dump(device=3, fmt="0065VC", mt=0, mn=0x2A, data=data)
    expected = bytes([0xF0, 0x43, 0x03, 0x7A, 0x00, 0x1D]) + body + bytes([0x19, 0xF7])
    assert frame == expected
    assert frame[-2] == _expected_checksum(body)


def test_bulk_request_exact_layout():
    body = _segment("0066SY", 0x00, 0x00)
    frame = messages.bulk_request(device=0x0F, fmt="0066SY", mt=0, mn=0)
    expected = bytes([0xF0, 0x43, 0x2F, 0x7A]) + body + bytes([0xF7])
    assert frame == expected
    assert len(frame) == 31
    assert 0xF7 not in frame[:-1]


def test_dump_request_is_the_bulk_request():
    assert messages.dump_request is messages.bulk_request


def test_setup_dump_has_the_documented_322_byte_shape():
    frame = messages.bulk_dump(
        device=0, fmt="0066SY", mt=0x00, mn=0x00, data=bytes(288)
    )
    assert len(frame) == 322
    assert frame[0:6] == bytes([0xF0, 0x43, 0x00, 0x7A, 0x02, 0x3A])
    assert frame[6:10] == b"LM  "
    assert frame[10:16] == b"0066SY"
    assert frame[16:30] == bytes(14)
    assert frame[30:32] == b"\x00\x00"
    assert frame[32:-2] == bytes(288)
    assert (frame[4] << 7 | frame[5]) == len(frame) - 8 == 314
    assert frame[-2] == 0x2F
    assert frame[-2] == _expected_checksum(frame[6:-2])
    assert frame[-1] == 0xF7


def test_empty_bulk_dump_is_the_minimum_shape():
    frame = messages.bulk_dump(device=0, fmt="0065VC", mt=0, mn=0, data=b"")
    assert len(frame) == 34
    assert (frame[4] << 7 | frame[5]) == 26
    parsed = messages.parse(frame)
    assert parsed.data == b""
    assert parsed.checksum_ok is True


def test_bulk_dump_at_the_14_bit_count_limit():
    data = bytes(0x3FFF - 26)
    frame = messages.bulk_dump(device=15, fmt="0065VC", mt=0, mn=0, data=data)
    assert len(frame) == 0x3FFF + 8
    assert frame[4:6] == bytes([0x7F, 0x7F])
    parsed = messages.parse(frame)
    assert parsed.data == data
    assert parsed.checksum_ok is True


def test_voice_dump_has_the_documented_240_byte_shape():
    frame = messages.bulk_dump(
        device=0, fmt="0065VC", mt=0x00, mn=0x00, data=bytes(206)
    )
    assert len(frame) == 240
    assert frame[0:6] == bytes([0xF0, 0x43, 0x00, 0x7A, 0x01, 0x68])
    assert frame[10:16] == b"0065VC"
    assert frame[32:-2] == bytes(206)
    assert (frame[4] << 7 | frame[5]) == len(frame) - 8 == 232
    assert frame[-2] == 0x43
    assert frame[-2] == _expected_checksum(frame[6:-2])


def test_checksum_known_vectors():
    assert messages.checksum(b"LM  ") == 0x27
    assert messages.checksum(_segment("0065VC", 0, 0)) == 0x43
    assert messages.checksum(_segment("0066SY", 0, 0)) == 0x2F
    assert messages.checksum(_segment("0065VC", 0, 0x2A, b"\x00\x01\x7f")) == 0x19


@pytest.mark.parametrize(
    "segment",
    [
        b"",
        b"\x00",
        b"\x7f",
        bytes([0, 1, 2, 3, 0x7F]),
        bytes(range(0x20, 0x30)),
        bytes(range(0x70, 0x80)),
    ],
)
def test_checksum_completes_a_multiple_of_128(segment: bytes):
    value = messages.checksum(segment)
    assert 0 <= value <= 0x7F
    assert (sum(segment) + value) % 128 == 0
    assert value == _expected_checksum(segment)


def test_checksum_rejects_non_seven_bit_input():
    with pytest.raises(ValueError):
        messages.checksum(b"LM  \x80")
    with pytest.raises(ValueError):
        messages.checksum(bytes([0xFF]))


@pytest.mark.parametrize(
    "value,expected",
    [
        (0, (0x00, 0x00)),
        (1, (0x00, 0x01)),
        (0x7F, (0x00, 0x7F)),
        (0x80, (0x01, 0x00)),
        (0x123, (0x02, 0x23)),
        (0x3FFE, (0x7F, 0x7E)),
        (0x3FFF, (0x7F, 0x7F)),
    ],
)
def test_encode_14bit(value: int, expected: tuple[int, int]):
    assert messages.encode_14bit(value) == expected


def test_fourteen_bit_round_trip_exhaustively():
    for value in range(0x4000):
        ms7, ls7 = messages.encode_14bit(value)
        assert 0 <= ms7 <= 0x7F
        assert 0 <= ls7 <= 0x7F
        assert messages.decode_14bit(ms7, ls7) == value


@pytest.mark.parametrize("value", [-1, 0x4000, 0x10000])
def test_encode_14bit_refuses_out_of_range(value: int):
    with pytest.raises(ValueError):
        messages.encode_14bit(value)


@pytest.mark.parametrize(
    "ms7,ls7",
    [(-1, 0), (0x80, 0), (0, -1), (0, 0x80), (0x100, 0)],
)
def test_decode_14bit_refuses_non_seven_bit(ms7: int, ls7: int):
    with pytest.raises(ValueError):
        messages.decode_14bit(ms7, ls7)


def test_builders_refuse_bad_header_values():
    with pytest.raises(ValueError):
        messages.bulk_dump(device=-1, fmt="0065VC", mt=0, mn=0, data=b"")
    with pytest.raises(ValueError):
        messages.bulk_dump(device=16, fmt="0065VC", mt=0, mn=0, data=b"")
    with pytest.raises(ValueError):
        messages.bulk_dump(device=0, fmt="0065V", mt=0, mn=0, data=b"")
    with pytest.raises(ValueError):
        messages.bulk_dump(device=0, fmt="0065VCX", mt=0, mn=0, data=b"")
    with pytest.raises(ValueError):
        messages.bulk_dump(device=0, fmt="0065V\u00e9", mt=0, mn=0, data=b"")
    with pytest.raises(ValueError):
        messages.bulk_dump(device=0, fmt="0065V\x01", mt=0, mn=0, data=b"")
    with pytest.raises(ValueError):
        messages.bulk_dump(device=0, fmt="0065VC", mt=128, mn=0, data=b"")
    with pytest.raises(ValueError):
        messages.bulk_dump(device=0, fmt="0065VC", mt=0, mn=-1, data=b"")
    with pytest.raises(ValueError):
        messages.bulk_dump(device=0, fmt="0065VC", mt=0, mn=0, data=b"\x80")
    with pytest.raises(ValueError):
        messages.bulk_dump(
            device=0, fmt="0065VC", mt=0, mn=0, data=bytes(0x3FFF - 26 + 1)
        )


def test_bulk_request_refuses_bad_values():
    with pytest.raises(ValueError):
        messages.bulk_request(device=16, fmt="0066SY", mt=0, mn=0)
    with pytest.raises(ValueError):
        messages.bulk_request(device=0, fmt="0066S", mt=0, mn=0)
    with pytest.raises(ValueError):
        messages.bulk_request(device=0, fmt="0066SY", mt=0, mn=128)


def test_parameter_change_refuses_bad_values():
    with pytest.raises(ValueError):
        messages.parameter_change(device=16, group=0, subgroup=0, param=0, value=0)
    with pytest.raises(ValueError):
        messages.parameter_change(device=0, group=16, subgroup=0, param=0, value=0)
    with pytest.raises(ValueError):
        messages.parameter_change(device=0, group=0, subgroup=128, param=0, value=0)
    with pytest.raises(ValueError):
        messages.parameter_change(device=0, group=0, subgroup=0, param=0x4000, value=0)
    with pytest.raises(ValueError):
        messages.parameter_change(device=0, group=0, subgroup=0, param=0, value=-1)


def test_master_tune_refuses_bad_values():
    with pytest.raises(ValueError):
        messages.master_tune(device=16, value=0x40)
    with pytest.raises(ValueError):
        messages.master_tune(device=0, value=-1)
    with pytest.raises(ValueError):
        messages.master_tune(device=0, value=128)


def test_switch_remote_pressed_and_released():
    pressed = messages.switch_remote(switch=7, pressed=True)
    released = messages.switch_remote(switch=7, pressed=False)
    assert pressed == bytes(
        [0xF0, 0x43, 0x10, 0x29, 0x08, 0x00, 0x00, 0x07, 0x00, 0x7F, 0xF7]
    )
    assert released == bytes(
        [0xF0, 0x43, 0x10, 0x29, 0x08, 0x00, 0x00, 0x07, 0x00, 0x00, 0xF7]
    )
    assert pressed == messages.parameter_change(
        device=0, group=8, subgroup=0, param=7, value=0x7F
    )


def test_switch_remote_refuses_bad_values():
    with pytest.raises(ValueError):
        messages.switch_remote(switch=128, pressed=True)
    with pytest.raises(ValueError):
        messages.switch_remote(switch=-1, pressed=True)
    with pytest.raises(ValueError):
        messages.switch_remote(switch=0, pressed=True, device=0x00)
    with pytest.raises(ValueError):
        messages.switch_remote(switch=0, pressed=True, device=0x20)


def test_is_sysex_checks_both_ends():
    frame = messages.master_tune(device=0, value=0x40)
    assert messages.is_sysex(frame)
    assert not messages.is_sysex(b"")
    assert not messages.is_sysex(b"\xf0")
    assert not messages.is_sysex(frame[:-1])
    assert not messages.is_sysex(b"\x90\x40\x7f")


def test_parse_parameter_change_round_trip():
    frame = messages.parameter_change(
        device=5, group=2, subgroup=0, param=0x0123, value=0x0456
    )
    assert messages.parse(frame) == Message(
        kind=messages.KIND_PARAMETER_CHANGE,
        device=5,
        group=2,
        subgroup=0,
        param=0x0123,
        value=0x0456,
    )


def test_parse_master_tune_round_trip():
    frame = messages.master_tune(device=15, value=0x40)
    assert messages.parse(frame) == Message(
        kind=messages.KIND_MASTER_TUNE,
        device=15,
        value=0x40,
    )


def test_parse_bulk_dump_round_trip():
    data = bytes([0x00, 0x7F, 0x55, 0x01])
    frame = messages.bulk_dump(device=15, fmt="0065VC", mt=3, mn=127, data=data)
    parsed = messages.parse(frame)
    assert parsed == Message(
        kind=messages.KIND_BULK_DUMP,
        device=15,
        fmt="0065VC",
        mt=3,
        mn=127,
        data=data,
        checksum=messages.checksum(_segment("0065VC", 3, 127, data)),
        checksum_ok=True,
    )
    assert parsed.data == data
    assert parsed.checksum_ok is True


def test_parse_setup_dump_round_trip():
    frame = messages.bulk_dump(device=0, fmt="0066SY", mt=0, mn=0, data=bytes(288))
    parsed = messages.parse(frame)
    assert parsed.kind == messages.KIND_BULK_DUMP
    assert parsed.fmt == "0066SY"
    assert parsed.mt == 0
    assert parsed.mn == 0
    assert parsed.data == bytes(288)
    assert parsed.checksum == 0x2F
    assert parsed.checksum_ok is True


def test_parse_bulk_request_round_trip():
    frame = messages.bulk_request(device=15, fmt="0066SY", mt=0, mn=0)
    assert messages.parse(frame) == Message(
        kind=messages.KIND_BULK_REQUEST,
        device=15,
        fmt="0066SY",
        mt=0,
        mn=0,
    )


def test_parse_switch_remote_round_trip():
    frame = messages.switch_remote(switch=11, pressed=True)
    parsed = messages.parse(frame)
    assert parsed == Message(
        kind=messages.KIND_SWITCH_REMOTE,
        device=0,
        switch=11,
        value=0x7F,
    )
    assert parsed.checksum is None
    assert parsed.checksum_ok is None


def test_parse_switch_remote_value_boundary():
    for value in (0x00, 0x3F, 0x40, 0x7F):
        frame = messages.parameter_change(
            device=0, group=8, subgroup=0, param=3, value=value
        )
        parsed = messages.parse(frame)
        assert parsed.kind == messages.KIND_SWITCH_REMOTE
        assert parsed.switch == 3
        assert parsed.value == value


def test_parse_reports_a_bad_checksum_without_raising():
    frame = bytearray(
        messages.bulk_dump(device=0, fmt="0065VC", mt=0, mn=0, data=bytes(8))
    )
    frame[-2] = (frame[-2] + 1) & 0x7F
    parsed = messages.parse(bytes(frame))
    assert parsed.kind == messages.KIND_BULK_DUMP
    assert parsed.checksum == frame[-2]
    assert parsed.checksum_ok is False
    assert parsed.data == bytes(8)


def test_parse_rejects_truncated_and_unterminated_frames():
    frame = messages.parameter_change(device=0, group=2, subgroup=0, param=1, value=2)
    with pytest.raises(ValueError):
        messages.parse(b"")
    with pytest.raises(ValueError):
        messages.parse(b"\xf0\x43")
    with pytest.raises(ValueError):
        messages.parse(frame[:-1])
    with pytest.raises(ValueError):
        messages.parse(frame[:-2])


def test_parse_rejects_wrong_manufacturer():
    frame = bytearray(messages.master_tune(device=0, value=0x40))
    frame[1] = 0x44
    with pytest.raises(ValueError):
        messages.parse(bytes(frame))


def test_parse_rejects_wrong_model():
    frame = bytearray(
        messages.parameter_change(device=0, group=2, subgroup=0, param=1, value=2)
    )
    frame[3] = 0x28
    with pytest.raises(ValueError):
        messages.parse(bytes(frame))


def test_parse_rejects_a_missing_start_byte():
    frame = bytearray(messages.master_tune(device=0, value=0x40))
    frame[0] = 0x90
    with pytest.raises(ValueError):
        messages.parse(bytes(frame))


def test_parse_rejects_a_bad_parameter_group():
    frame = bytes([0xF0, 0x43, 0x10, 0x29, 0x10, 0x00, 0x00, 0x00, 0x00, 0x00, 0xF7])
    with pytest.raises(ValueError):
        messages.parse(frame)


def test_parse_rejects_a_master_tune_with_bad_shape():
    frame = bytearray(messages.master_tune(device=0, value=0x40))
    frame[4] = 0x41
    with pytest.raises(ValueError):
        messages.parse(bytes(frame))

    frame = messages.master_tune(device=0, value=0x40)
    with pytest.raises(ValueError):
        messages.parse(frame[:-1] + b"\x00\xf7")


def test_parse_rejects_a_short_bulk_dump():
    request = bytearray(messages.bulk_request(device=0, fmt="0066SY", mt=0, mn=0))
    request[2] = 0x00
    with pytest.raises(ValueError):
        messages.parse(bytes(request))


def test_parse_rejects_a_non_printable_format_name():
    frame = bytearray(
        messages.bulk_dump(device=0, fmt="0065VC", mt=0, mn=0, data=bytes(4))
    )
    frame[10] = 0x1F
    with pytest.raises(ValueError):
        messages.parse(bytes(frame))


def test_parse_rejects_a_long_switch_remote():
    frame = messages.switch_remote(switch=3, pressed=True)
    with pytest.raises(ValueError):
        messages.parse(frame[:-1] + b"\x00\xf7")


def test_parse_rejects_unknown_function():
    frame = bytes([0xF0, 0x43, 0x30, 0x29, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xF7])
    with pytest.raises(ValueError):
        messages.parse(frame)

    frame = bytes([0xF0, 0x43, 0x10, 0x7A, 0x00, 0x00, 0xF7])
    with pytest.raises(ValueError):
        messages.parse(frame)


def test_parse_rejects_non_seven_bit_data():
    frame = bytearray(
        messages.bulk_dump(device=0, fmt="0065VC", mt=0, mn=0, data=bytes(4))
    )
    frame[33] = 0x80
    with pytest.raises(ValueError):
        messages.parse(bytes(frame))
    frame = bytearray(messages.master_tune(device=0, value=0x40))
    frame[5] = 0x80
    with pytest.raises(ValueError):
        messages.parse(bytes(frame))


def test_parse_rejects_bad_lengths():
    frame = bytearray(
        messages.parameter_change(device=0, group=2, subgroup=0, param=1, value=2)
    )
    with pytest.raises(ValueError):
        messages.parse(bytes(frame[:-1] + b"\x00\xf7"))

    dump = messages.bulk_dump(device=0, fmt="0065VC", mt=0, mn=0, data=bytes(8))
    with pytest.raises(ValueError):
        messages.parse(dump[:35] + dump[36:])

    request = messages.bulk_request(device=0, fmt="0066SY", mt=0, mn=0)
    with pytest.raises(ValueError):
        messages.parse(request[:-1] + b"\x00\xf7")


def test_parse_rejects_bad_bulk_magic_and_count():
    frame = bytearray(
        messages.bulk_dump(device=0, fmt="0065VC", mt=0, mn=0, data=bytes(8))
    )
    frame[6] = ord("X")
    with pytest.raises(ValueError):
        messages.parse(bytes(frame))

    frame = bytearray(
        messages.bulk_dump(device=0, fmt="0065VC", mt=0, mn=0, data=bytes(8))
    )
    frame[5] = (frame[5] + 1) & 0x7F
    with pytest.raises(ValueError):
        messages.parse(bytes(frame))

    request = bytearray(messages.bulk_request(device=0, fmt="0066SY", mt=0, mn=0))
    request[4] = ord("X")
    with pytest.raises(ValueError):
        messages.parse(bytes(request))


def test_parse_rejects_bad_switch_remote_widths():
    frame = bytearray(messages.switch_remote(switch=3, pressed=True))
    frame[6] = 0x01
    with pytest.raises(ValueError):
        messages.parse(bytes(frame))
    frame = bytearray(messages.switch_remote(switch=3, pressed=True))
    frame[8] = 0x01
    with pytest.raises(ValueError):
        messages.parse(bytes(frame))


def test_split_sysex_ignores_interleaved_active_sensing():
    first = messages.parameter_change(device=0, group=2, subgroup=0, param=1, value=2)
    second = messages.bulk_request(device=0, fmt="0066SY", mt=0, mn=0)
    stream = b"\x90\x40\x7f" + first + b"\xfe" + second + b"\xfe"
    assert messages.split_sysex(stream) == [first, second]


def test_split_sysex_ignores_realtime_inside_a_frame():
    frame = messages.master_tune(device=0, value=0x40)
    stream = frame[:4] + b"\xfe" + frame[4:]
    assert messages.split_sysex(stream) == [frame]


def test_split_sysex_drops_unterminated_and_restarts():
    first = messages.parameter_change(device=0, group=2, subgroup=0, param=1, value=2)
    second = messages.master_tune(device=0, value=0x40)
    assert messages.split_sysex(first[:-2] + second) == [second]
    assert messages.split_sysex(b"") == []
    assert messages.split_sysex(b"\xfe\xf8\xff") == []


def test_split_sysex_round_trips_through_parse():
    frame = messages.bulk_dump(device=0, fmt="0066SY", mt=0, mn=0, data=bytes(288))
    stream = b"\xfe" + frame[:50] + b"\xfe" + frame[50:] + b"\xfe"
    parsed = [messages.parse(item) for item in messages.split_sysex(stream)]
    assert len(parsed) == 1
    assert parsed[0].kind == messages.KIND_BULK_DUMP
    assert parsed[0].data == bytes(288)
    assert parsed[0].checksum_ok is True
