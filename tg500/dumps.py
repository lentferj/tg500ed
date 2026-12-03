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

"""Bulk-dump records and their eight-character name fields.

The wire frames themselves are built and checked in :mod:`tg500.messages`.
This module adds the record layer on top: it recognises the five bulk formats
that Yamaha's *TG500 MIDI Data Format* (E2) section 4 lists, pins their data
lengths, and exposes the name field that E2's appended Table 1 repeats for
every named group.

E2 section 4(2) gives the formats and their payload sizes:

===============  ==========  =========
Kind             Format      Data bytes
===============  ==========  =========
Normal Voice     ``0065VC``  206
Drum Voice       ``0065DR``  675
Performance      ``0065PF``  256
Multi (Song)     ``0065MU``  254
Synth Setup      ``0066SY``  288
===============  ==========  =========

The lengths describe the data between the memory number and the checksum;
the complete frames are 240, 709, 290, 288 and 322 bytes respectively.  The
TG500's setup parameter table in E2 section (5) lists only bulk numbers 0..31,
but the setup bulk dump carries 288 data bytes; the size above is the dump
size, not the parameter-change size.

E2's appended Table 1 prints the name rows at bulk numbers 73..80, each with
data range 32..127 and the label ``ASCII``, in:

* (1) Multi, *multi name top* at bulk 73 through *multi name bottom* at 80;
* (2) Performance, the same eight rows;
* (3) Normal Voice, the same eight rows;
* (4) Drum Voice, the same eight rows.

The record layer therefore uses one name offset for every group, as required
by the card.  Setup has no name row in E2; :func:`name_field` still returns
the uniform slice for a setup record, but those bytes are not a documented
user-visible setup name, and an unreadable value becomes ``"?"`` rather than
raising.

The SY85 *MIDI Data Format* (E3) names its system bulk format ``0065SY``.
It is listed here as a recognised but **unverified** format: its data length
and its record semantics are not guessed, and no SY85 bulk row is invented.
:func:`is_verified` exposes that status.

Nothing here opens a MIDI port; parsing and rebuilding are pure byte
operations.
"""

from __future__ import annotations

from dataclasses import dataclass

from tg500 import messages

__all__ = [
    "DRUM",
    "FMT_DRUM",
    "FMT_MULTI",
    "FMT_PERF",
    "FMT_SETUP",
    "FMT_SY85_SETUP",
    "FMT_VOICE",
    "FORMATS",
    "MULTI",
    "NAME_LENGTH",
    "NAME_MAX",
    "NAME_MIN",
    "NAME_OFFSET",
    "NAME_SLICE",
    "PERFORMANCE",
    "SETUP",
    "UNKNOWN_NAME",
    "UNVERIFIED_FORMATS",
    "VOICE",
    "Record",
    "build_dump",
    "decode_name",
    "encode_name",
    "format_spec",
    "is_verified",
    "name_field",
    "parse_dump",
    "parse_frames",
    "records_from_bytes",
]

# --- data formats (E2 section 4(2)) ------------------------------------------

#: Normal Voice bulk format, 206 data bytes.
FMT_VOICE = "0065VC"
#: Drum Voice bulk format, 675 data bytes.
FMT_DRUM = "0065DR"
#: Performance bulk format, 256 data bytes.
FMT_PERF = "0065PF"
#: Multi (Song) bulk format, 254 data bytes.
FMT_MULTI = "0065MU"
#: TG500 Synthesizer Setup bulk format, 288 data bytes.
FMT_SETUP = "0066SY"
#: SY85 Synthesizer Setup bulk format; recognised but unverified.
FMT_SY85_SETUP = "0065SY"

# --- record kinds -----------------------------------------------------------

#: A normal voice record.
VOICE = "voice"
#: A drum voice record.
DRUM = "drum"
#: A performance record.
PERFORMANCE = "performance"
#: A multi (song) record.
MULTI = "multi"
#: A synthesizer setup record.
SETUP = "setup"

#: Format -> ``(kind, expected data length)``.
#:
#: A length of ``None`` means the length is not transcribed, so the parser
#: does not enforce one.  Only the unverified SY85 setup format is in that
#: state; every TG500 format above has a known length.
FORMATS: dict[str, tuple[str, int | None]] = {
    FMT_VOICE: (VOICE, 206),
    FMT_DRUM: (DRUM, 675),
    FMT_PERF: (PERFORMANCE, 256),
    FMT_MULTI: (MULTI, 254),
    FMT_SETUP: (SETUP, 288),
    FMT_SY85_SETUP: (SETUP, None),
}

#: Formats understood only as wire names, without verified record semantics.
UNVERIFIED_FORMATS = frozenset({FMT_SY85_SETUP})

_KINDS = frozenset({VOICE, DRUM, PERFORMANCE, MULTI, SETUP})

# --- the name field (E2 appended Table 1, bulk 73..80) ----------------------

#: First data byte of the name field: bulk number 73.
NAME_OFFSET = 73
#: Number of name bytes: bulk numbers 73..80 inclusive.
NAME_LENGTH = 8
#: The same field as a slice; the single source of truth for its extent.
NAME_SLICE = slice(NAME_OFFSET, NAME_OFFSET + NAME_LENGTH)
#: First legal name byte, E2's data range 32 (space).
NAME_MIN = 0x20
#: Last legal name byte, E2's data range 127.
NAME_MAX = 0x7F
#: Name reported when the eight bytes are not readable 7-bit ASCII.
UNKNOWN_NAME = "?"


@dataclass(frozen=True)
class Record:
    """One parsed bulk-dump record.

    ``data`` is the payload between the memory number and the checksum,
    ``raw`` the complete ``F0``..``F7`` frame it came from.  ``name`` is
    decoded from ``data[73:81]``; when that field is not readable ASCII it is
    ``"?"`` rather than an error.  ``checksum_ok`` is the frame's stored
    checksum verdict: a bad checksum is reported, never raised.
    """

    kind: str
    fmt: str
    mt: int
    mn: int
    data: bytes
    name: str
    raw: bytes
    checksum_ok: bool


def encode_name(name: str) -> bytes:
    """Encode a name as eight bytes, space-padded, in the range 0x20..0x7F.

    E2's name rows allow data values 32..127, so the field is seven-bit
    ASCII with space padding.  Case is preserved.  A name longer than eight
    characters, or one containing a non-ASCII or out-of-range character, is
    refused: the wire field cannot carry it.
    """
    try:
        raw = name.encode("ascii")
    except UnicodeEncodeError:
        raise ValueError("name must be ASCII") from None
    if len(raw) > NAME_LENGTH:
        raise ValueError(
            f"name must be at most {NAME_LENGTH} characters, got {len(raw)}"
        )
    for byte in raw:
        if not NAME_MIN <= byte <= NAME_MAX:
            raise ValueError(
                f"name byte 0x{byte:02X} is outside 0x{NAME_MIN:02X}..0x{NAME_MAX:02X}"
            )
    return raw.ljust(NAME_LENGTH, b" ")


def decode_name(raw: bytes) -> str:
    """Decode eight name bytes, stripping trailing spaces.

    The field must be exactly eight bytes and every byte must lie in
    0x20..0x7F.  A field of eight spaces decodes to the empty string; spaces
    inside the name are significant and preserved.
    """
    value = bytes(raw)
    if len(value) != NAME_LENGTH:
        raise ValueError(f"name must be {NAME_LENGTH} bytes, got {len(value)}")
    for byte in value:
        if not NAME_MIN <= byte <= NAME_MAX:
            raise ValueError(
                f"name byte 0x{byte:02X} is outside 0x{NAME_MIN:02X}..0x{NAME_MAX:02X}"
            )
    return value.decode("ascii").rstrip(" ")


def _decode_name_or_unknown(raw: bytes) -> str:
    """Decode a name field, reporting an unreadable one as ``"?"``."""
    try:
        return decode_name(raw)
    except ValueError:
        return UNKNOWN_NAME


def _data_name(data: bytes) -> str:
    """Read the uniform name field from a record payload."""
    if len(data) < NAME_OFFSET + NAME_LENGTH:
        return UNKNOWN_NAME
    return _decode_name_or_unknown(data[NAME_SLICE])


def name_field(kind: str) -> slice:
    """Return the name slice for ``kind``.

    E2's appended Table 1 places the name at bulk 73..80 in each named group,
    so every record kind uses :data:`NAME_SLICE`.  The function exists so the
    offset has one home and an unknown kind is refused rather than guessed.
    """
    if kind not in _KINDS:
        raise ValueError(f"unknown record kind: {kind!r}")
    return NAME_SLICE


def format_spec(fmt: str) -> tuple[str, int | None]:
    """Return ``(kind, expected data length)`` for a bulk format name.

    ``None`` as the length means no length was transcribed for that format.
    An unknown format raises :class:`ValueError`.
    """
    try:
        return FORMATS[fmt]
    except KeyError:
        raise ValueError(f"unknown bulk format: {fmt!r}") from None


def is_verified(fmt: str) -> bool:
    """True when ``fmt`` is a known, verified record format.

    The SY85 ``0065SY`` setup format is known but returns ``False``.  An
    unknown format also returns ``False``.
    """
    return fmt in FORMATS and fmt not in UNVERIFIED_FORMATS


def _check_data_length(fmt: str, length: int) -> str:
    """Validate a payload length for ``fmt`` and return its record kind."""
    kind, expected = format_spec(fmt)
    if expected is not None and length != expected:
        raise ValueError(f"{fmt} data must be {expected} bytes, got {length}")
    return kind


def parse_dump(message: bytes) -> Record:
    """Parse one complete bulk-dump frame into a :class:`Record`.

    The frame is first validated by :func:`tg500.messages.parse`, then this
    layer requires a bulk dump, a known format and the documented data
    length.  An unknown format or a wrong length raises :class:`ValueError`
    with the format and the expected/actual size.  A bad checksum is *not*
    raised: the record carries it as ``checksum_ok = False`` so the caller can
    still inspect the payload and report the problem.
    """
    parsed = messages.parse(message)
    if parsed.kind != messages.KIND_BULK_DUMP:
        raise ValueError(f"not a bulk dump: {parsed.kind}")
    fmt = parsed.fmt
    data = parsed.data
    mt = parsed.mt
    mn = parsed.mn
    checksum_ok = parsed.checksum_ok
    if fmt is None or data is None or mt is None or mn is None or checksum_ok is None:
        raise ValueError("bulk dump is missing its format, address or checksum")
    kind = _check_data_length(fmt, len(data))
    return Record(
        kind=kind,
        fmt=fmt,
        mt=mt,
        mn=mn,
        data=data,
        name=_data_name(data),
        raw=bytes(message),
        checksum_ok=checksum_ok,
    )


def _device_from_raw(raw: bytes) -> int:
    """Recover the device nibble from a record's original frame.

    A record built from scratch has no frame, so device 0 is used.  A frame
    that is present must itself be a bulk dump; refusing anything else keeps
    :func:`build_dump` from silently changing the address.
    """
    if not raw:
        return 0
    parsed = messages.parse(raw)
    if parsed.kind != messages.KIND_BULK_DUMP:
        raise ValueError(f"record raw frame is not a bulk dump: {parsed.kind}")
    return parsed.device


def build_dump(record: Record) -> bytes:
    """Rebuild a complete bulk-dump frame from ``record``.

    ``mt``, ``mn`` and ``data`` are preserved, the byte count is recomputed
    and the checksum is recomputed from the rebuilt body.  If ``record.name``
    differs from the name currently in the data, it is encoded into
    ``data[73:81]`` first; that write preserves case and space-pads to eight
    bytes.  A name longer than eight characters or containing a non-ASCII
    character is refused.  The device number comes from ``record.raw`` when
    it is present, so a parsed record rebuilds byte-for-byte.
    """
    kind = _check_data_length(record.fmt, len(record.data))
    if kind != record.kind:
        raise ValueError(
            f"record kind {record.kind!r} does not match format {record.fmt!r} ({kind})"
        )
    data = bytearray(record.data)
    if record.name != _data_name(bytes(data)):
        if len(data) < NAME_OFFSET + NAME_LENGTH:
            raise ValueError("record data is too short to hold the name field")
        data[NAME_SLICE] = encode_name(record.name)
    return messages.bulk_dump(
        _device_from_raw(record.raw),
        record.fmt,
        record.mt,
        record.mn,
        bytes(data),
    )


def records_from_bytes(stream: bytes) -> list[Record]:
    """Extract every bulk-dump record from a byte stream.

    This API returns dumps only.  Non-dump frames that :func:`parse_frames`
    would expose -- parameter changes, master tunings, switch remotes and
    bulk requests -- are ignored here.  Active Sensing (``FE``) and other
    real-time bytes are skipped by :func:`tg500.messages.split_sysex`, and an
    unterminated frame is dropped there.  A complete frame that
    :func:`tg500.messages.parse` rejects still raises :class:`ValueError`; it
    is not silently skipped.
    """
    records: list[Record] = []
    for frame in messages.split_sysex(stream):
        parsed = messages.parse(frame)
        if parsed.kind == messages.KIND_BULK_DUMP:
            records.append(parse_dump(frame))
    return records


def parse_frames(stream: bytes) -> list[messages.Message]:
    """Parse every complete SysEx frame in ``stream``, dumps and non-dumps.

    Use :func:`records_from_bytes` when only bulk records are wanted.
    """
    return [messages.parse(frame) for frame in messages.split_sysex(stream)]
