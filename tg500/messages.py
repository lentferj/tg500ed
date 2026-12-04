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

"""The TG500 SysEx message layer: frames, checksums and 14-bit values.

Everything here is transcribed from Yamaha's *TG500 MIDI Data Format* (E2):
the parameter-change format in section 3.1, master tuning in 3.1.2, the bulk
dump format in section 4 and the switch-remote table in Table 1(7).  The SY85
*MIDI Data Format* (E3) shares the manufacturer byte, the model ID ``0x29``
and the parameter-change layout, so the same frames are understood by both
profiles; only the setup format name (``0066SY`` vs ``0065SY``) and the
switch-remote group differ, and neither is hardcoded here.

A bulk dump frame is laid out as::

    F0 43 0n 7A cH cL "LM  " fmt 00*14 mt mn data... cs F7

where ``cH cL`` is the 14-bit count of bytes from the ASCII ``L`` of
``"LM  "`` through the last data byte, ``fmt`` is the six-character ASCII
data-format name, and ``mt``/``mn`` are the memory type and memory number.
A bulk request has no count, data or checksum::

    F0 43 2n 7A "LM  " fmt 00*14 mt mn F7

The checksum is the seventh-bit two's complement of the sum of every byte it
covers, so that the covered bytes plus the checksum are a multiple of 128.

No MIDI port is touched here; these are pure frame builders and parsers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, overload

__all__ = [
    "BULK_DUMP_FUNCTION",
    "BULK_ID",
    "BULK_MAGIC",
    "BULK_REQUEST_FUNCTION",
    "EOX",
    "FUNCTION_PARAMETER_CHANGE",
    "KIND_BULK_DUMP",
    "KIND_BULK_REQUEST",
    "KIND_MASTER_TUNE",
    "KIND_PARAMETER_CHANGE",
    "KIND_SWITCH_REMOTE",
    "MASTER_TUNE_GROUP",
    "MASTER_TUNE_SUBGROUP",
    "MAX_7BIT",
    "MAX_14BIT",
    "MODEL",
    "PANEL_SWITCHES",
    "PANEL_SWITCH_LABELS",
    "SWITCH_EXIT",
    "SWITCH_REMOTE_DEVICE",
    "SWITCH_REMOTE_GROUP",
    "SWITCH_REMOTE_SUBGROUP",
    "SYSEX_START",
    "YAMAHA",
    "Message",
    "bulk_dump",
    "bulk_request",
    "checksum",
    "decode_14bit",
    "dump_request",
    "encode_14bit",
    "is_sysex",
    "master_tune",
    "panel_switch_frames",
    "parameter_change",
    "parse",
    "split_sysex",
    "switch_remote",
]

#: SysEx start-of-message status byte.
SYSEX_START = 0xF0
#: Yamaha manufacturer ID, the second byte of every message here.
YAMAHA = 0x43
#: TG500/SY85 model ID used by parameter changes.
MODEL = 0x29
#: End-of-exclusive status byte.
EOX = 0xF7

#: The bulk-dump sub-ID (``7A``) that follows the function/device byte.
BULK_ID = 0x7A
#: ASCII marker at the start of the bulk header, including its two spaces.
BULK_MAGIC = b"LM  "
#: Number of reserved zero bytes between the format name and the memory type.
BULK_RESERVED = 14
#: Length of the fixed bulk header from ``LM  `` through the memory number.
BULK_HEADER_LEN = 26

#: Function nibble of a bulk dump: byte 2 is ``0n``.
BULK_DUMP_FUNCTION = 0x00
#: Function nibble of a bulk request: byte 2 is ``2n``.
BULK_REQUEST_FUNCTION = 0x20
#: Function nibble of a parameter change: byte 2 is ``1n``.
FUNCTION_PARAMETER_CHANGE = 0x10

#: Group number of the master-tuning parameter change (E2 3.1.2).
MASTER_TUNE_GROUP = 0x04
#: Sub-group number of the master-tuning parameter change.
MASTER_TUNE_SUBGROUP = 0x40

#: The third byte of a switch-remote frame is fixed at ``10`` in E2 Table 1(7).
SWITCH_REMOTE_DEVICE = 0x10
#: Group number of the switch-remote parameter change.
SWITCH_REMOTE_GROUP = 0x08
#: Sub-group number of the switch-remote parameter change.
SWITCH_REMOTE_SUBGROUP = 0x00

#: The twelve panel switches, in E2 section (7) order.
PANEL_SWITCHES: tuple[str, ...] = (
    "SW1",
    "SW2",
    "SW3",
    "SW4",
    "SW5",
    "SW6",
    "SW7",
    "SW8",
    "SW9",
    "SW10",
    "SW11",
    "SW12",
)
#: The label printed on each panel switch, in :data:`PANEL_SWITCHES` order.
PANEL_SWITCH_LABELS: tuple[str, ...] = (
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
)
#: Panel-switch number of EXIT (SW12); sent after each switch to cancel.
SWITCH_EXIT = len(PANEL_SWITCHES) - 1

#: Largest value a single wire byte can carry.
MAX_7BIT = 0x7F
#: Largest value a two-byte seven-bit field can carry.
MAX_14BIT = 0x3FFF

#: A parameter change in the E2 section 3.1 form.
KIND_PARAMETER_CHANGE = "parameter_change"
#: A one-byte master-tuning parameter change (E2 3.1.2).
KIND_MASTER_TUNE = "master_tune"
#: A bulk dump with data and a checksum (E2 section 4).
KIND_BULK_DUMP = "bulk_dump"
#: A bulk dump request: header only, no data or checksum (E2 section 4).
KIND_BULK_REQUEST = "bulk_request"
#: A parameter change to group 8, sub-group 0 (E2 Table 1(7)).
KIND_SWITCH_REMOTE = "switch_remote"


@dataclass(frozen=True)
class Message:
    """One parsed SysEx message.

    ``device`` is the device number nibble from byte 2.  Only the fields that
    belong to ``kind`` are populated; the rest stay ``None``.  Parameter
    changes and master tunings carry no checksum, so ``checksum`` and
    ``checksum_ok`` are ``None`` there.  A bulk dump always exposes
    ``checksum_ok``: a bad checksum is reported, not raised, so a caller can
    still inspect and report the record.
    """

    kind: str
    device: int
    group: int | None = None
    subgroup: int | None = None
    param: int | None = None
    value: int | None = None
    fmt: str | None = None
    mt: int | None = None
    mn: int | None = None
    data: bytes | None = None
    checksum: int | None = None
    checksum_ok: bool | None = None
    switch: int | None = None


def _require_range(value: int, low: int, high: int, name: str) -> int:
    """Return ``value`` when it lies in ``low..high``, else raise ValueError."""
    if not low <= value <= high:
        raise ValueError(f"{name} must be {low}..{high}, got {value}")
    return value


def _require_7bit(value: int, name: str) -> int:
    """Return ``value`` when it fits in one seven-bit wire byte."""
    return _require_range(value, 0, MAX_7BIT, name)


def _format_bytes(fmt: str) -> bytes:
    """Encode a six-character printable-ASCII data-format name."""
    if len(fmt) != 6:
        raise ValueError(f"format name must be 6 characters, got {len(fmt)}")
    try:
        raw = fmt.encode("ascii")
    except UnicodeEncodeError:
        raise ValueError("format name must be ASCII") from None
    if any(byte < 0x20 or byte > 0x7E for byte in raw):
        raise ValueError("format name must be printable ASCII")
    return raw


def _decode_format_name(raw: bytes) -> str:
    """Decode a six-byte data-format name, rejecting non-printable bytes."""
    if any(byte < 0x20 or byte > 0x7E for byte in raw):
        raise ValueError("format name must be printable ASCII")
    return raw.decode("ascii")


def _bulk_body(fmt: str, mt: int, mn: int) -> bytes:
    """The 26-byte dump/request header from ``LM  `` through the number."""
    return (
        BULK_MAGIC
        + _format_bytes(fmt)
        + bytes(BULK_RESERVED)
        + bytes([_require_7bit(mt, "memory type"), _require_7bit(mn, "memory number")])
    )


def encode_14bit(value: int) -> tuple[int, int]:
    """Split a 14-bit value into its MS7 and LS7 wire bytes, MS7 first."""
    _require_range(value, 0, MAX_14BIT, "value")
    return value >> 7, value & MAX_7BIT


def decode_14bit(ms7: int, ls7: int) -> int:
    """Combine an MS7-first pair of seven-bit bytes into a 14-bit value."""
    return (_require_7bit(ms7, "MS7") << 7) | _require_7bit(ls7, "LS7")


def checksum(segment: bytes) -> int:
    """The seven-bit two's-complement checksum of a SysEx segment.

    ``segment`` is the run of bytes from the ASCII ``L`` of ``LM  `` (frame
    offset 6) through the last data byte.  For a bulk dump that is
    ``frame[6:-2]``: the two count bytes, the earlier frame header, the
    checksum itself and EOX are *not* covered.  A bulk request has no
    checksum at all.

    Every byte is summed, the total is reduced modulo 128, and the result is
    ``128 - remainder`` modulo 128.  Consequently
    ``sum(segment) + checksum(segment)`` is a multiple of 128.  A byte
    outside ``0..127`` is a structural error, not a checksum mismatch, and
    raises :class:`ValueError`.
    """
    total = 0
    for byte in segment:
        if not 0 <= byte <= MAX_7BIT:
            raise ValueError(f"checksum input must be 7-bit, got {byte}")
        total += byte
    return (-total) % 128


def bulk_dump(
    device: int,
    fmt: str,
    mt: int,
    mn: int,
    data: bytes,
) -> bytes:
    """Build a bulk dump: ``F0 43 0n 7A cH cL "LM  " fmt 00*14 mt mn data cs F7``.

    ``device`` is the device-number nibble (0..15), ``fmt`` the six-character
    ASCII data-format name, ``mt``/``mn`` the memory type and number
    (0..127), and ``data`` the record payload (seven-bit bytes only).  The
    byte count covers ``LM  `` through the last data byte, so it is
    ``26 + len(data)``.
    """
    raw_data = bytes(data)
    body = _bulk_body(fmt, mt, mn) + raw_data
    for byte in raw_data:
        if not 0 <= byte <= MAX_7BIT:
            raise ValueError(f"data must be 7-bit, got {byte}")
    count = len(body)
    if count > MAX_14BIT:
        raise ValueError(f"bulk payload is too long: {count} bytes")
    count_ms7, count_ls7 = encode_14bit(count)
    frame = bytes(
        [
            SYSEX_START,
            YAMAHA,
            BULK_DUMP_FUNCTION | _require_range(device, 0, 15, "device"),
            BULK_ID,
            count_ms7,
            count_ls7,
        ]
    )
    return frame + body + bytes([checksum(body), EOX])


def bulk_request(device: int, fmt: str, mt: int, mn: int) -> bytes:
    """Build a bulk request: ``F0 43 2n 7A "LM  " fmt 00*14 mt mn F7``.

    A request carries no byte count, no data and no checksum.
    """
    body = _bulk_body(fmt, mt, mn)
    return (
        bytes(
            [
                SYSEX_START,
                YAMAHA,
                BULK_REQUEST_FUNCTION | _require_range(device, 0, 15, "device"),
                BULK_ID,
            ]
        )
        + body
        + bytes([EOX])
    )


#: The acceptance text also calls the bulk request a dump request.
dump_request = bulk_request


def parameter_change(
    device: int,
    group: int,
    subgroup: int,
    param: int,
    value: int,
) -> bytes:
    """Build a parameter change: ``F0 43 1n 29 g s pH pL vH vL F7``.

    ``group`` is the four-bit parameter group (0..15), ``subgroup`` the
    seven-bit sub-group, and ``param``/``value`` are 14-bit fields sent MS7
    first.
    """
    param_ms7, param_ls7 = encode_14bit(param)
    value_ms7, value_ls7 = encode_14bit(value)
    return bytes(
        [
            SYSEX_START,
            YAMAHA,
            FUNCTION_PARAMETER_CHANGE | _require_range(device, 0, 15, "device"),
            MODEL,
            _require_range(group, 0, 15, "group"),
            _require_7bit(subgroup, "subgroup"),
            param_ms7,
            param_ls7,
            value_ms7,
            value_ls7,
            EOX,
        ]
    )


def master_tune(device: int, value: int) -> bytes:
    """Build a master tuning: ``F0 43 1n 04 40 vv F7``.

    ``value`` is the single seven-bit wire value (0..127).  The panel range
    is -63..+63 (E1), but E2 gives only the wire byte; no signed mapping is
    assumed here.
    """
    return bytes(
        [
            SYSEX_START,
            YAMAHA,
            FUNCTION_PARAMETER_CHANGE | _require_range(device, 0, 15, "device"),
            MASTER_TUNE_GROUP,
            MASTER_TUNE_SUBGROUP,
            _require_7bit(value, "value"),
            EOX,
        ]
    )


def switch_remote(
    switch: int, pressed: bool, device: int = SWITCH_REMOTE_DEVICE
) -> bytes:
    """Build a switch remote: ``F0 43 10 29 08 00 00 switch 00 value F7``.

    The message is a parameter change to group 8, sub-group 0, with the
    switch number in the parameter field and the state in the value field.
    E2 defines 0x00..0x3F as off and 0x40..0x7F as on, so this builder sends
    0x7F when ``pressed`` is true and 0x00 otherwise.  ``device`` is the whole
    third byte (the manual fixes it at 0x10); only the parameter-change range
    0x10..0x1F is accepted so the result stays a parameter change.
    """
    _require_7bit(switch, "switch")
    _require_range(
        device, FUNCTION_PARAMETER_CHANGE, FUNCTION_PARAMETER_CHANGE | 0x0F, "device"
    )
    return bytes(
        [
            SYSEX_START,
            YAMAHA,
            device,
            MODEL,
            SWITCH_REMOTE_GROUP,
            SWITCH_REMOTE_SUBGROUP,
            0x00,
            switch,
            0x00,
            0x7F if pressed else 0x00,
            EOX,
        ]
    )


def panel_switch_frames(switch: int) -> tuple[bytes, bytes, bytes, bytes]:
    """The safe remote-panel sequence for one panel switch.

    A real key tap is a press then a release; afterwards EXIT (SW12,
    :data:`SWITCH_EXIT`) is pressed and released to cancel any dialog the
    switch opened, leaving the panel in a safe state.  ``switch`` is the
    0-based panel number 0..len(PANEL_SWITCHES)-1; the frames are built by
    :func:`switch_remote`, not duplicated.
    """
    _require_range(switch, 0, len(PANEL_SWITCHES) - 1, "switch")
    return (
        switch_remote(switch, True),
        switch_remote(switch, False),
        switch_remote(SWITCH_EXIT, True),
        switch_remote(SWITCH_EXIT, False),
    )


def is_sysex(message: bytes) -> bool:
    """True when ``message`` begins with F0 and ends with EOX."""
    return len(message) >= 2 and message[0] == SYSEX_START and message[-1] == EOX


def _validate_envelope(message: bytes) -> bytes:
    """Check the common SysEx envelope and return the frame as bytes."""
    frame = bytes(message)
    if len(frame) < 6:
        raise ValueError(f"SysEx frame is too short: {len(frame)} bytes")
    if frame[0] != SYSEX_START:
        raise ValueError("SysEx frame must start with F0")
    if frame[-1] != EOX:
        raise ValueError("SysEx frame is missing its F7 end byte")
    if frame[1] != YAMAHA:
        raise ValueError(f"wrong manufacturer ID: 0x{frame[1]:02X}")
    for byte in frame[1:-1]:
        if byte > MAX_7BIT:
            raise ValueError(f"non-7-bit byte in SysEx payload: 0x{byte:02X}")
    return frame


def _parse_parameter_change(frame: bytes) -> Message:
    """Parse the eleven-byte E2 section 3.1 parameter-change frame."""
    if len(frame) != 11:
        raise ValueError(f"parameter change must be 11 bytes, got {len(frame)}")
    group = frame[4]
    if group > 0x0F:
        raise ValueError(f"parameter group must be 0..15, got {group}")
    return Message(
        kind=KIND_PARAMETER_CHANGE,
        device=frame[2] & 0x0F,
        group=group,
        subgroup=frame[5],
        param=decode_14bit(frame[6], frame[7]),
        value=decode_14bit(frame[8], frame[9]),
    )


def _parse_master_tune(frame: bytes) -> Message:
    """Parse the seven-byte E2 section 3.1.2 master-tuning frame."""
    if len(frame) != 7:
        raise ValueError(f"master tune must be 7 bytes, got {len(frame)}")
    if frame[4] != MASTER_TUNE_SUBGROUP:
        raise ValueError(f"master tune sub-group must be 0x40, got 0x{frame[4]:02X}")
    return Message(
        kind=KIND_MASTER_TUNE,
        device=frame[2] & 0x0F,
        value=frame[5],
    )


def _parse_switch_remote(frame: bytes) -> Message:
    """Parse the group 8 / sub-group 0 switch-remote frame."""
    if len(frame) != 11:
        raise ValueError(f"switch remote must be 11 bytes, got {len(frame)}")
    if frame[6] != 0x00 or frame[8] != 0x00:
        raise ValueError("switch remote parameter and value must be seven-bit")
    return Message(
        kind=KIND_SWITCH_REMOTE,
        device=frame[2] & 0x0F,
        switch=frame[7],
        value=frame[9],
    )


def _parse_bulk_dump(frame: bytes) -> Message:
    """Parse a bulk dump, including its count and checksum."""
    if len(frame) < BULK_HEADER_LEN + 8:
        raise ValueError(f"bulk dump is truncated: {len(frame)} bytes")
    if frame[6:10] != BULK_MAGIC:
        raise ValueError("bulk dump is missing its LM marker")
    count = decode_14bit(frame[4], frame[5])
    if count != len(frame) - 8:
        raise ValueError(
            f"bulk dump count {count} does not match frame length {len(frame)}"
        )
    fmt = _decode_format_name(frame[10:16])
    stored = frame[-2]
    return Message(
        kind=KIND_BULK_DUMP,
        device=frame[2] & 0x0F,
        fmt=fmt,
        mt=frame[30],
        mn=frame[31],
        data=frame[32:-2],
        checksum=stored,
        checksum_ok=stored == checksum(frame[6:-2]),
    )


def _parse_bulk_request(frame: bytes) -> Message:
    """Parse a bulk request, which has neither data nor checksum."""
    if len(frame) != 31:
        raise ValueError(f"bulk request must be 31 bytes, got {len(frame)}")
    if frame[4:8] != BULK_MAGIC:
        raise ValueError("bulk request is missing its LM marker")
    return Message(
        kind=KIND_BULK_REQUEST,
        device=frame[2] & 0x0F,
        fmt=_decode_format_name(frame[8:14]),
        mt=frame[28],
        mn=frame[29],
    )


def parse(message: bytes) -> Message:
    """Parse one complete TG500 SysEx frame.

    The envelope is validated strictly: F0 first, F7 last, Yamaha as the
    manufacturer, every payload byte seven-bit, and the function/model bytes
    must name a known message.  Frame lengths and the bulk byte count are
    checked as well.  A bad bulk checksum is *not* an error: the returned
    :class:`Message` carries it with ``checksum_ok = False``.  Anything
    structurally invalid raises :class:`ValueError`.
    """
    frame = _validate_envelope(message)
    function = frame[2] & 0xF0
    if function == FUNCTION_PARAMETER_CHANGE:
        if frame[3] == MODEL:
            if frame[4] == SWITCH_REMOTE_GROUP and frame[5] == SWITCH_REMOTE_SUBGROUP:
                return _parse_switch_remote(frame)
            return _parse_parameter_change(frame)
        if frame[3] == MASTER_TUNE_GROUP:
            return _parse_master_tune(frame)
    if frame[3] == BULK_ID:
        if function == BULK_DUMP_FUNCTION:
            return _parse_bulk_dump(frame)
        if function == BULK_REQUEST_FUNCTION:
            return _parse_bulk_request(frame)
    raise ValueError(
        f"unsupported SysEx function/model: 0x{frame[2]:02X} 0x{frame[3]:02X}"
    )


@overload
def split_sysex(
    stream: bytes, *, with_positions: Literal[False] = False
) -> list[bytes]: ...


@overload
def split_sysex(
    stream: bytes, *, with_positions: Literal[True]
) -> list[tuple[bytes, int]]: ...


def split_sysex(
    stream: bytes, *, with_positions: bool = False
) -> list[bytes] | list[tuple[bytes, int]]:
    """Extract complete F0..F7 messages from a byte stream.

    Interleaved real-time bytes (F8..FF, including the TG500's FE Active
    Sensing) are ignored wherever they appear.  Bytes outside a message are
    ignored, an unterminated message is dropped, and a fresh F0 restarts
    reassembly so a truncated frame cannot swallow the next one.

    If ``with_positions`` is true, returns a list of ``(frame, end_index)``
    tuples where ``end_index`` is the position in ``stream`` immediately after
    the frame (including any intercepted real-time bytes).  This allows the
    caller to advance a buffer by the exact number of raw bytes consumed.
    """
    frames: list[bytes] = []
    positions: list[int] = []
    current: bytearray | None = None
    for i, byte in enumerate(bytes(stream)):
        if byte >= 0xF8:
            continue
        if byte == SYSEX_START:
            current = bytearray([byte])
        elif current is not None:
            current.append(byte)
            if byte == EOX:
                frames.append(bytes(current))
                positions.append(i + 1)  # end is exclusive
                current = None
    if with_positions:
        return list(zip(frames, positions, strict=True))
    return frames
