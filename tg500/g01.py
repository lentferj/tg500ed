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

This module only *reads* the container: it does not convert a record to a
TG500 bulk payload yet. Conversion needs the byte map in SYTG's voice and
performance routines (and a reference dump to verify it).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "BANK_STARTS",
    "COUNT",
    "DATA_SIZE",
    "NAME_OFFSET",
    "RECORD_SIZE",
    "G01Error",
    "G01Image",
    "G01Record",
    "read",
    "signature",
]

#: ASCII signature of the voices/performances container.
ALL_SIGNATURE = b"SY85ALL"
#: ASCII signature of the wave/sample container.
WAVE_SIGNATURE = b"SY85WVAL"

#: One bank: 64 records of 168 bytes.
COUNT = 64
RECORD_SIZE = 0xA8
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
        return self.signature == WAVE_SIGNATURE.decode("ascii")


def signature(data: bytes) -> str:
    """The container signature, or an empty string."""
    for sig in (ALL_SIGNATURE, WAVE_SIGNATURE):
        if data.startswith(sig):
            return sig.decode("ascii")
    return ""


def _decode_name(raw: bytes) -> str:
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        return "?"
    cleaned = text.rstrip()
    return cleaned if cleaned else "?"


def read(path: Path | str) -> G01Image:
    """Parse a `.G01` file's structure.

    Raises :class:`G01Error` when the signature is unknown, the voice banks are
    missing, or the file is too short for the declared records.
    """
    data = Path(path).read_bytes()
    sig = signature(data)
    if not sig:
        raise G01Error("not a SY85 .G01 container (expected SY85ALL or SY85WVAL)")
    if WAVE_SIGNATURE.decode("ascii") == sig:
        # Wave containers are recorded but not decoded yet.
        return G01Image(signature=sig, size=len(data), banks={})
    banks: dict[str, list[G01Record]] = {}
    for key, start in BANK_STARTS.items():
        end = start + COUNT * RECORD_SIZE
        if end > len(data):
            raise G01Error(
                f"{key} needs bytes {start}..{end}, file is only {len(data)}"
            )
        records: list[G01Record] = []
        for index in range(COUNT):
            base = start + index * RECORD_SIZE
            raw = bytes(data[base : base + RECORD_SIZE])
            name = _decode_name(raw[NAME_OFFSET : NAME_OFFSET + NAME_LENGTH])
            records.append(G01Record(index=index, name=name, raw=raw))
        banks[key] = records
    return G01Image(signature=sig, size=len(data), banks=banks)
