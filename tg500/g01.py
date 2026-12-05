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

"""Reader for SY85 `.G01` disk-image data (the `SY85ALL` container).

A `.G01` file is not a floppy filesystem. It starts with an ASCII signature
and holds fixed-stride records at fixed offsets:

* ``SY85ALL`` — performances and voices
* ``SY85WVAL`` — wave/sample data (not decoded here)

The offsets and the record layout come from SYTG's converter
(`GetG01Data`, `ProcessDiskImageVoices`, `ProcessDiskImagePerformances`):
performance banks at ``0x014a`` and ``0x814a``; voice banks at ``0x2bea``,
``0x55f0``, ``0xabea`` and ``0xd5f0``. Each bank is 64 records of 168 bytes;
the name is eight bytes at record offset 49 and the converter copies the
first 162 bytes as the record payload.

The module also converts voice and performance records to the TG500 bulk
payloads using the byte maps from SYTG's ``ProcessDiskImageVoices`` and
``ProcessDiskImagePerformances``. The maps match SYTG's own Factory output;
performance output additionally clears the four per-part bytes where the
TG500 ignores bit 4, so a whole-bank read-back compares equal.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "BANK_STARTS",
    "COUNT",
    "DATA_SIZE",
    "NAME_OFFSET",
    "PERF_DATA_SIZE",
    "PERF_MAP",
    "PERF_MASKED_BITS",
    "RECORD_SIZE",
    "VOICE_DATA_SIZE",
    "VOICE_MAP",
    "G01Error",
    "G01Image",
    "G01Record",
    "performance_payload",
    "read",
    "record_size",
    "signature",
    "voice_payload",
]

#: ASCII signatures of the voices/performances containers.
ALL_SIGNATURES: tuple[bytes, ...] = (b"SY85ALL", b"SY85SYNALL")
#: ASCII signatures of the wave/sample containers.
WAVE_SIGNATURES: tuple[bytes, ...] = (b"SY85WVAL", b"SY85WVALL")
#: ASCII signature of a song/sequence container (not decoded).
SEQUENCE_SIGNATURE = b"SY85SEQ"

#: Backwards-compatible aliases for the first signature of each kind.
ALL_SIGNATURE = ALL_SIGNATURES[0]
WAVE_SIGNATURE = WAVE_SIGNATURES[0]

#: One bank: 64 records. Performance records are 168 bytes; voice records
#: are 162 (the converter copies 162 bytes from either).
COUNT = 64
PERF_RECORD_SIZE = 0xA8
VOICE_RECORD_SIZE = 0xA2
RECORD_SIZE = PERF_RECORD_SIZE
NAME_OFFSET = 0x31
NAME_LENGTH = 8
DATA_SIZE = 0xA2

#: Bank key -> byte offset in the image (SYTG `GetG01Data`).
BANK_STARTS: dict[str, int] = {
    "perf1": 0x014A,
    "perf2": 0x814A,
    "voice1": 0x2BEA,
    "voice2": 0x55F0,
    "voice3": 0xABEA,
    "voice4": 0xD5F0,
}

BANK_KINDS: dict[str, str] = {
    "perf1": "performance",
    "perf2": "performance",
    "voice1": "voice",
    "voice2": "voice",
    "voice3": "voice",
    "voice4": "voice",
}


class G01Error(ValueError):
    """The file is not a readable .G01 image."""


#: Source byte -> destination byte (frame offsets) -> length, from SYTG's
#: ``ProcessDiskImageVoices`` common mapping plus its non-ROM110 tail. The
#: destination frame offsets are converted to payload offsets by subtracting
#: 32 (the bulk-dump data start).
VOICE_MAP: tuple[tuple[int, int, int], ...] = (
    (1, 33, 9),
    (10, 43, 1),
    (11, 45, 1),
    (12, 47, 1),
    (13, 49, 1),
    (14, 51, 1),
    (15, 53, 1),
    (16, 55, 1),
    (17, 57, 1),
    (18, 59, 1),
    (19, 61, 1),
    (20, 63, 1),
    (21, 65, 3),
    (24, 69, 1),
    (25, 71, 1),
    (26, 73, 1),
    (27, 75, 1),
    (28, 77, 1),
    (29, 79, 1),
    (30, 81, 1),
    (31, 83, 1),
    (32, 85, 1),
    (33, 87, 1),
    (34, 89, 1),
    (35, 91, 23),
    (59, 115, 1),
    (60, 116, 1),
    (61, 117, 1),
    (62, 118, 1),
    (63, 120, 1),
    (64, 122, 1),
    (65, 123, 1),
    (66, 124, 1),
    (68, 127, 1),
    (70, 130, 3),
    (73, 134, 1),
    (74, 136, 1),
    (75, 138, 1),
    (77, 141, 9),
    (86, 150, 1),
    (87, 151, 1),
    (88, 153, 1),
    (89, 155, 13),
    (102, 169, 1),
    (104, 171, 22),
    (126, 194, 1),
    (127, 196, 1),
    (128, 198, 1),
    (129, 200, 1),
    (130, 202, 28),
    (158, 231, 1),
    (159, 233, 1),
    (160, 235, 1),
    (161, 237, 1),
)

#: Source byte -> destination byte (frame offsets) -> length, from SYTG's
#: ``ProcessDiskImagePerformances``. Destination frame offsets are converted
#: to payload offsets by subtracting 32.
PERF_MAP: tuple[tuple[int, int, int], ...] = (
    (1, 33, 9),
    (10, 43, 1),
    (11, 45, 1),
    (12, 47, 1),
    (13, 49, 1),
    (14, 51, 1),
    (15, 53, 1),
    (16, 55, 1),
    (17, 57, 1),
    (18, 59, 1),
    (19, 61, 1),
    (20, 63, 1),
    (21, 65, 3),
    (24, 69, 1),
    (25, 71, 1),
    (26, 73, 1),
    (27, 75, 1),
    (28, 77, 1),
    (29, 79, 1),
    (30, 81, 1),
    (31, 83, 1),
    (32, 85, 1),
    (33, 87, 1),
    (34, 89, 1),
    (35, 91, 23),
    (59, 115, 1),
    (60, 117, 1),
    (61, 119, 1),
    (62, 120, 1),
    (63, 121, 1),
    (64, 122, 1),
    (65, 123, 1),
    (66, 124, 1),
    (67, 125, 1),
    (68, 127, 1),
    (69, 128, 1),
    (70, 129, 1),
    (71, 130, 1),
    (72, 131, 1),
    (73, 133, 1),
    (74, 135, 1),
    (75, 137, 1),
    (76, 139, 1),
    (77, 141, 1),
    (78, 143, 1),
    (79, 145, 1),
    (80, 147, 1),
    (81, 149, 1),
    (82, 151, 1),
    (83, 153, 1),
    (84, 155, 1),
    (85, 157, 1),
    (87, 160, 1),
    (88, 162, 7),
    (95, 170, 1),
    (96, 171, 1),
    (97, 172, 3),
    (100, 176, 1),
    (101, 178, 1),
    (102, 180, 1),
    (103, 182, 1),
    (104, 184, 1),
    (105, 186, 1),
    (106, 188, 1),
    (107, 190, 1),
    (108, 192, 1),
    (109, 194, 1),
    (110, 196, 1),
    (111, 198, 1),
    (112, 200, 1),
    (114, 203, 1),
    (115, 205, 1),
    (116, 206, 6),
    (122, 213, 1),
    (123, 214, 1),
    (124, 215, 3),
    (127, 219, 1),
    (128, 221, 1),
    (129, 223, 1),
    (130, 225, 1),
    (131, 227, 1),
    (132, 229, 1),
    (133, 231, 1),
    (134, 233, 1),
    (135, 235, 1),
    (136, 237, 1),
    (137, 239, 1),
    (138, 241, 1),
    (139, 243, 1),
    (141, 246, 1),
    (142, 248, 1),
    (143, 249, 1),
    (144, 250, 1),
    (145, 251, 4),
    (149, 256, 1),
    (150, 257, 4),
    (154, 262, 1),
    (155, 264, 1),
    (156, 266, 1),
    (157, 268, 1),
    (158, 270, 1),
    (159, 272, 1),
    (160, 274, 1),
    (161, 276, 1),
    (162, 278, 1),
    (163, 280, 1),
    (164, 282, 1),
    (165, 284, 1),
    (166, 286, 1),
)

#: The TG500/SY85 voice payload size.
VOICE_DATA_SIZE = 206
#: The TG500/SY85 performance payload size.
PERF_DATA_SIZE = 256

#: Performance payload bytes where the TG500 clears bit 4 on store.  They
#: correspond to source bytes 60, 87, 114 and 141, one per part; the source
#: values there are 0..3 or 16..19 and the unit ignores the 0x10 flag.
PERF_MASKED_BITS: tuple[int, ...] = (85, 128, 171, 214)

#: Frame offset where the payload starts in a bulk dump (after ``mn``).
_FRAME_DATA_START = 32
#: Bytes to scan for non-7-bit values: everything from ``0x14`` to the byte
#: before the frame's ``F7``.
_FOLD_START = 0x14


def voice_payload(record: G01Record | bytes) -> bytes:
    """Convert one 162-byte disk voice record to a 206-byte bulk payload.

    This is SYTG's mapping (verified byte-for-byte against its output for
    records 0-62 of the Factory set). Record 63 is the drum kit, which uses a
    different mapping and is not converted here.

    Bytes above 0x7F are folded into 7-bit data the way SYTG does: the byte
    loses its high bit and the preceding byte is set to 1.
    """
    raw = record.raw if isinstance(record, G01Record) else bytes(record)
    if len(raw) < DATA_SIZE:
        raise G01Error(f"voice record is {len(raw)} bytes, need {DATA_SIZE}")
    frame = bytearray(240)
    for source, destination, length in VOICE_MAP:
        start = destination - _FRAME_DATA_START
        for offset in range(length):
            index = start + offset
            if 0 <= index < VOICE_DATA_SIZE:
                frame[_FRAME_DATA_START + index] = raw[source + offset]
    # SYTG folds every non-7-bit byte and flags it in the preceding byte.
    for index in range(20, 239):
        if frame[index] > 0x7F:
            frame[index - 1] = 1
            frame[index] = (frame[index] - 0x80) & 0x7F
    return bytes(frame[_FRAME_DATA_START : _FRAME_DATA_START + VOICE_DATA_SIZE])


def performance_payload(record: G01Record | bytes) -> bytes:
    """Convert one 168-byte disk performance record to a 256-byte payload.

    This is SYTG's ``ProcessDiskImagePerformances`` mapping, verified against
    its output for all 64 records of both Factory performance banks. The source
    record is 168 bytes but only 166 are used. Non-7-bit bytes are folded
    exactly as in :func:`voice_payload`.

    The TG500 clears bit 4 in four per-part payload bytes on store (see
    :data:`PERF_MASKED_BITS`); those bits are cleared here so a read-back
    compares equal.
    """
    raw = record.raw if isinstance(record, G01Record) else bytes(record)
    if len(raw) < PERF_RECORD_SIZE:
        raise G01Error(
            f"performance record is {len(raw)} bytes, need {PERF_RECORD_SIZE}"
        )
    frame = bytearray(_FRAME_DATA_START + PERF_DATA_SIZE + 2)
    for source, destination, length in PERF_MAP:
        start = destination - _FRAME_DATA_START
        for offset in range(length):
            index = start + offset
            if 0 <= index < PERF_DATA_SIZE:
                frame[_FRAME_DATA_START + index] = raw[source + offset]
    for index in range(_FOLD_START, len(frame) - 1):
        if frame[index] > 0x7F:
            frame[index - 1] = 1
            frame[index] = (frame[index] - 0x80) & 0x7F
    payload = bytearray(frame[_FRAME_DATA_START : _FRAME_DATA_START + PERF_DATA_SIZE])
    # The TG500 drops the per-part 0x10 flag; send what it will store so a
    # read-back compares equal.
    for offset in PERF_MASKED_BITS:
        payload[offset] &= ~0x10
    return bytes(payload)


def record_size(bank: str) -> int:
    """The fixed stride of one record in ``bank``."""
    return PERF_RECORD_SIZE if bank.startswith("perf") else VOICE_RECORD_SIZE


@dataclass(frozen=True)
class G01Record:
    """One fixed-stride record: its declared name and raw 168 bytes."""

    index: int
    name: str
    raw: bytes

    @property
    def data(self) -> bytes:
        """The 162 bytes SYTG uses as the source payload."""
        return self.raw[:DATA_SIZE]


@dataclass(frozen=True)
class G01Image:
    """A parsed `.G01` container."""

    signature: str
    size: int
    banks: dict[str, list[G01Record]]

    @property
    def is_wave_container(self) -> bool:
        return self.signature in {sig.decode("ascii") for sig in WAVE_SIGNATURES}

    @property
    def is_sequence_container(self) -> bool:
        return self.signature == SEQUENCE_SIGNATURE.decode("ascii")


def signature(data: bytes) -> str:
    """The container signature, or an empty string."""
    for sig in sorted(
        (*ALL_SIGNATURES, *WAVE_SIGNATURES, SEQUENCE_SIGNATURE),
        key=len,
        reverse=True,
    ):
        if data.startswith(sig):
            return sig.decode("ascii")
    return ""


def _decode_name(raw: bytes) -> str:
    """The eight name bytes, or an empty string for an unused/blank record.

    Unused slots carry parameters at the name offset, so anything outside the
    printable 0x20..0x7F range means "no name", not a garbage name.
    """
    if not all(0x20 <= byte <= 0x7F for byte in raw):
        return ""
    return raw.decode("ascii").rstrip()


def read(path: Path | str) -> G01Image:
    """Parse a `.G01` file's structure.

    Raises :class:`G01Error` when the signature is unknown, the voice banks are
    missing, or the file is too short for the declared records.
    """
    data = Path(path).read_bytes()
    sig = signature(data)
    if not sig:
        raise G01Error("not a SY85 .G01 container (expected SY85ALL or SY85WVAL)")
    if sig in {item.decode("ascii") for item in WAVE_SIGNATURES}:
        # Wave containers are recorded but not decoded yet.
        return G01Image(signature=sig, size=len(data), banks={})
    if sig == SEQUENCE_SIGNATURE.decode("ascii"):
        # Song/sequence containers are out of scope.
        return G01Image(signature=sig, size=len(data), banks={})
    banks: dict[str, list[G01Record]] = {}
    for key, start in BANK_STARTS.items():
        stride = record_size(key)
        end = start + COUNT * stride
        if end > len(data):
            raise G01Error(
                f"{key} needs bytes {start}..{end}, file is only {len(data)}"
            )
        records: list[G01Record] = []
        for index in range(COUNT):
            base = start + index * stride
            raw = bytes(data[base : base + stride])
            name = _decode_name(raw[NAME_OFFSET : NAME_OFFSET + NAME_LENGTH])
            records.append(G01Record(index=index, name=name, raw=raw))
        banks[key] = records
    return G01Image(signature=sig, size=len(data), banks=banks)
