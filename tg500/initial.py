# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Documented initial records for the TG500.

The values here are transcribed from E1 pages 283-293 (manual pages) and are
marked ``verified=False`` until H07 confirms them on hardware.  The module is
pure data plus a small builder; it never opens a port and never reads a file.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from tg500 import dumps, messages, model

_DRUM_KITS: dict[str, tuple[str, int, int, int, int]] = {
    # kit key -> (name, source page, effect1_type, wave_number, volume)
    "kit": ("DR Kit", 285, 6, 156, 120),
    "zones": ("DR Zones", 287, 47, 151, 127),
    "gmidi": ("DR GMIDI", 289, 47, 151, 127),
    "efect": ("DR Efect", 291, 6, 145, 127),
}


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
}

_PAGES = {
    dumps.VOICE: 284,
    dumps.PERFORMANCE: 283,
    dumps.MULTI: 293,
}


def initial_record(  # noqa: C901, PLR0912, PLR0915
    kind: str,
    *,
    mt: int = 0,
    mn: int = 0,
    key: int | None = None,
    kit: str | None = None,
) -> dumps.Record:
    """Build a Record from the documented initial values for ``kind``."""
    if kind == dumps.SETUP:
        raise ValueError("no documented initial setup record")
    if kind not in (dumps.VOICE, dumps.PERFORMANCE, dumps.MULTI, dumps.DRUM):
        raise ValueError(f"unknown initial record kind: {kind!r}")

    if kind == dumps.DRUM:
        if kit is None:
            kit = "kit"
        normalised = kit.strip().lower() if isinstance(kit, str) else kit
        if normalised not in _DRUM_KITS:
            raise ValueError(f"unknown drum kit: {kit!r}")
        kit_name, _page, effect1_type, wave_number, volume = _DRUM_KITS[normalised]
        name = kit_name
        if key is None:
            key = 36
        if not isinstance(key, int) or key not in model.DRUM_BINDINGS:
            raise ValueError(f"unknown drum key: {key!r}")
        drum_key: int = key
    else:
        name = _NAMES[kind]
        effect1_type = 6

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
    data[dumps.NAME_SLICE] = dumps.encode_name(name)

    if kind == dumps.VOICE:
        table = model.VOICE_BINDINGS
        for key_name, value in (
            ("voice_total_level", 127),
            ("volume_low_limit", 0),
            ("effect_mode", 2),
            ("effect1_type", 6),
            ("effect2_type", 57),
            ("effect_send_level", 127),
            ("effect1_level_a", 100),
            ("effect2_level_b", 100),
        ):
            try:
                data = bytearray(table.set(data, key_name, value))
            except (KeyError, ValueError):
                pass
    elif kind == dumps.PERFORMANCE:
        table = model.PERF_BINDINGS[0]
        for key_name, value in (
            ("performance_total_level", 80),
            ("effect_mode", 2),
            ("effect1_type", 6),
            ("effect2_type", 57),
            ("effect1_level_a", 100),
            ("effect2_level_b", 100),
        ):
            try:
                data = bytearray(table.set(data, key_name, value))
            except (KeyError, ValueError):
                pass
        for layer in (1, 2, 3, 4):
            table_l = model.PERF_BINDINGS[layer]
            try:
                data = bytearray(table_l.set(data, "layer_volume", 127))
            except (KeyError, ValueError):
                pass
    elif kind == dumps.MULTI:
        table0 = model.MULTI_BINDINGS[0]
        for key_name, value in (
            ("effect_mode", 2),
            ("effect1_type", 6),
            ("effect2_type", 57),
            ("effect1_level_a", 100),
            ("effect2_level_b", 100),
        ):
            try:
                data = bytearray(table0.set(data, key_name, value))
            except (KeyError, ValueError):
                pass
        try:
            data = bytearray(model.MULTI_BINDINGS[1].set(data, "inst_volume", 127))
        except (KeyError, ValueError):
            pass
        try:
            data = bytearray(
                model.MULTI_BINDINGS[16].set(data, "inst_voice_number", 63)
            )
        except (KeyError, ValueError):
            pass
    elif kind == dumps.DRUM:
        try:
            data = bytearray(
                model.DRUM_BINDINGS[0].set(data, "effect1_type", effect1_type)
            )
        except (KeyError, ValueError):
            pass
        key_table = model.DRUM_BINDINGS[drum_key]
        for key_name, value in (
            ("wave_number", wave_number),
            ("volume", volume),
        ):
            try:
                data = bytearray(key_table.set(data, key_name, value))
            except (KeyError, ValueError):
                pass

    record = dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))
    return record
