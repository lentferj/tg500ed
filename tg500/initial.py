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

"""Documented initial records for the TG500.

The values here are transcribed from E1 pages 283-293 (manual pages) and are
marked ``verified=False`` until H07 confirms them on hardware.  The module is
pure data plus a small builder; it never opens a port and never reads a file.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from tg500 import dumps, messages, model


@dataclass(frozen=True)
class InitialRecord:
    """One documented initial record."""

    kind: str
    fmt: str
    name: str
    values: dict[str, int] = field(default_factory=dict)
    source_page: int = 0
    verified: bool = False


_NAMES = {
    dumps.VOICE: "Init Vce",
    dumps.PERFORMANCE: "InitPerf",
    dumps.MULTI: "Init Mlt",
    dumps.DRUM: "DR Kit",
}

_PAGES = {
    dumps.VOICE: 284,
    dumps.PERFORMANCE: 283,
    dumps.MULTI: 293,
    dumps.DRUM: 285,
}


def initial_record(  # noqa: C901, PLR0912
    kind: str, *, mt: int = 0, mn: int = 0, key: int | None = None
) -> dumps.Record:
    """Build a Record from the documented initial values for ``kind``."""
    if kind == dumps.SETUP:
        raise ValueError("no documented initial setup record")
    if kind not in _NAMES:
        raise ValueError(f"unknown initial record kind: {kind!r}")
    fmt = {
        dumps.VOICE: dumps.FMT_VOICE,
        dumps.PERFORMANCE: dumps.FMT_PERF,
        dumps.MULTI: dumps.FMT_MULTI,
        dumps.DRUM: dumps.FMT_DRUM,
    }[kind]
    width = dumps.FORMATS[fmt][1]
    if width is None:
        raise ValueError(f"unknown width for {fmt}")
    data: bytearray = bytearray(width)
    data[dumps.NAME_SLICE] = dumps.encode_name(_NAMES[kind])
    # Apply the small set of documented top-level values that map to bindings.
    if kind == dumps.VOICE:
        table = model.VOICE_BINDINGS
        for key_name, value in (("voice_total_level", 127), ("volume_low_limit", 0)):
            try:
                data = bytearray(table.set(data, key_name, value))
            except (KeyError, ValueError):
                pass
    elif kind == dumps.PERFORMANCE:
        table = model.PERF_BINDINGS[0]
        for key_name, value in (("performance_total_level", 80),):
            try:
                data = bytearray(table.set(data, key_name, value))
            except (KeyError, ValueError):
                pass
    elif kind == dumps.MULTI:
        table = model.MULTI_BINDINGS[0]
        for key_name, value in ():
            try:
                data = bytearray(table.set(data, key_name, value))
            except (KeyError, ValueError):
                pass
    elif kind == dumps.DRUM:
        try:
            data = bytearray(
                model.DRUM_BINDINGS[0].set(data, "drum_voice_total_level", 127)
            )
        except (KeyError, ValueError):
            pass
    record = dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))
    return record
