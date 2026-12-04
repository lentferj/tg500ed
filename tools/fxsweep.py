#!/usr/bin/env python3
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

"""Measure which physical effect slot holds each logical parameter.

E1 prints eight logical parameters per effect type.  E2 marks the effect
parameter block "Not in order" and gives only its first and last bulk
numbers: the 24 bytes from bulk 10 through 33 hold twelve two-byte slots, and
which slot a logical parameter uses depends on the effect type.  This tool
finds that mapping by changing one parameter number at a time and diffing an
edit-buffer dump.  It also probes the raw ends of each slot to record what the
unit actually accepts.

The result is ``tg500/data/effects.json``, which is gitignored because it is
measured from a real unit.  T16 loads it; nothing here guesses a missing row.

Hardware only.  ``make check`` never runs this tool, and the tool itself
refuses to start without an explicit ``--port`` and ``--arm-writes``.  It
changes only the edit buffer, never a stored voice, performance or multi.

Usage::

    python tools/fxsweep.py --list
    python tools/fxsweep.py --port "ESI M4U XT MIDI 4" --arm-writes
    python tools/fxsweep.py --port "ESI M4U XT MIDI 4" --arm-writes \\
        --format 0065MU --effect 2 --type 31 --type 63
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Running a tool directly puts tools/ on sys.path, not the repository root.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tg500 import banks, dumps, effects, messages  # noqa: E402
from tg500.bridge import Bridge, OpenGate, RtMidiTransport  # noqa: E402
from tg500.effects import EffectMap  # noqa: E402

#: A physical effect block is twelve two-byte slots (24 bytes).
SLOTS_PER_EFFECT = 12

#: Each physical slot is stored as two seven-bit bytes, MS7 first.
SLOT_BYTES = 2

#: First bulk byte of effect1's and effect2's slot block in E2.
FIRST_BULK = {1: 10, 2: 36}

#: First parameter-change number of effect1's and effect2's eight logical rows.
FIRST_PARAM = {1: 10, 2: 20}

#: Raw 14-bit values used to make a slot change during the mapping probe.
PROBES = (0, 1, 0x3FFF, 0x2000, 0x0FFF)

#: Raw values used for the accepted-range probe.
RANGE_PROBES = (0x3FFF, 0)

DEFAULT_OUTPUT = Path("tg500/data/effects.json")

#: Parameter group by record format, for the default ``--group``.
GROUP_BY_FORMAT = {
    dumps.FMT_MULTI: 0,
    dumps.FMT_PERF: 1,
    dumps.FMT_VOICE: 2,
}


@dataclass(frozen=True)
class Target:
    """The record and effect block a sweep writes into."""

    effect: int = 1
    fmt: str = dumps.FMT_VOICE
    mt: int = 127
    group: int = 2
    subgroup: int = 0
    mode: int = 1
    settle: float = 0.15

    @property
    def first_bulk(self) -> int:
        return FIRST_BULK[self.effect]

    @property
    def first_param(self) -> int:
        return FIRST_PARAM[self.effect]


def _words(data: bytes, first_bulk: int) -> tuple[int, ...]:
    """The twelve raw 14-bit words starting at ``first_bulk``."""
    needed = first_bulk + SLOTS_PER_EFFECT * SLOT_BYTES
    if len(data) < needed:
        raise ValueError(f"record has {len(data)} bytes, need {needed}")
    return tuple(
        messages.decode_14bit(
            data[first_bulk + index * SLOT_BYTES],
            data[first_bulk + index * SLOT_BYTES + 1],
        )
        for index in range(SLOTS_PER_EFFECT)
    )


def _changed_slots(before: bytes, after: bytes, first_bulk: int) -> tuple[int, ...]:
    """One-based indices of the slots whose raw word changed."""
    old = _words(before, first_bulk)
    new = _words(after, first_bulk)
    return tuple(
        index + 1
        for index, (left, right) in enumerate(zip(old, new, strict=True))
        if left != right
    )


def _read_edit_buffer(bridge: Bridge, fmt: str, mt: int) -> bytes:
    """Read the edit buffer, reopening the port when a reply is dropped.

    A dropped reply can leave the session out of phase with the unit's
    stream, so each retry goes through a fresh port instead of the one
    that missed the reply.
    """
    last: Exception | None = None
    for attempt in range(3):
        try:
            return bridge.read_edit_buffer(fmt, mt=mt).data
        except Exception as exc:
            last = exc
            if attempt + 1 < 3:
                bridge.transport.reopen(settle=0.1)
    if last is None:  # pragma: no cover - the loop always sets it
        raise RuntimeError("edit-buffer read failed without an exception")
    raise last


def _probe_slots(
    bridge: Bridge,
    target: Target,
    param: int,
) -> tuple[int, ...]:
    """Which physical slots respond to one logical parameter number.

    The buffer is read fresh before each parameter.  Using the measurement's
    initial baseline here would make every later parameter inherit the slots
    changed by earlier parameters.
    """
    changed: set[int] = set()
    before = _read_edit_buffer(bridge, target.fmt, target.mt)
    for value in PROBES:
        if bridge.gate:
            bridge.gate.check(f"probe parameter {param}")
        bridge.send_param(target.group, target.subgroup, param, value)
        time.sleep(target.settle)
        after = _read_edit_buffer(bridge, target.fmt, target.mt)
        changed.update(_changed_slots(before, after, target.first_bulk))
        before = after
    return tuple(sorted(changed))


def _probe_raw_range(
    bridge: Bridge,
    target: Target,
    param: int,
    slots: tuple[int, ...],
) -> tuple[int, int]:
    """What the unit accepts at the raw ends of one measured parameter.

    A two-slot parameter carries a 16-bit big-endian value split across the
    pair (H04 confirmed this for type 17); read both words together.
    """
    observed: list[int] = []
    for value in RANGE_PROBES:
        if bridge.gate:
            bridge.gate.check(f"probe range of parameter {param}")
        bridge.send_param(target.group, target.subgroup, param, value)
        time.sleep(target.settle)
        data = _read_edit_buffer(bridge, target.fmt, target.mt)
        words = _words(data, target.first_bulk)
        if len(slots) == 1:
            observed.append(words[slots[0] - 1])
        elif len(slots) == 2:
            observed.append((words[slots[0] - 1] << 8) | words[slots[1] - 1])
        else:
            raise ValueError(f"unsupported measured slot count: {len(slots)}")
    return min(observed), max(observed)


def _set_effect(bridge: Bridge, target: Target, type_number: int) -> None:
    """Select the effect block's mode and type in the edit buffer."""
    if bridge.gate:
        bridge.gate.check(f"select effect {target.effect} type {type_number}")
    bridge.send_param(target.group, target.subgroup, 1, target.mode)
    time.sleep(target.settle)
    bridge.send_param(target.group, target.subgroup, target.effect + 1, type_number)
    time.sleep(target.settle)


def measure_type(
    bridge: Bridge,
    type_number: int,
    target: Target,
) -> dict[str, Any]:
    """Measure one effect type's logical-to-physical slot map and raw range."""
    effect_type = effects.effect_type(type_number)
    _set_effect(bridge, target, type_number)
    first = next(
        (
            logical
            for logical in range(1, effects.SLOT_COUNT + 1)
            if not effect_type.parameter(logical).reserved
        ),
        None,
    )
    if first is not None:
        probe = _probe_slots(bridge, target, target.first_param + first - 1)
        if not probe:
            raise RuntimeError(
                "no edit-buffer response to a parameter change; put the TG500 in "
                "the play mode matching the format/group (VCE, PFM or MLT) and "
                "retry with --settle if needed"
            )
    parameters: dict[str, Any] = {}
    for logical in range(1, effects.SLOT_COUNT + 1):
        metadata = effect_type.parameter(logical)
        if metadata.reserved:
            continue
        param = target.first_param + logical - 1
        slots = _probe_slots(bridge, target, param)
        if not slots:
            parameters[str(logical)] = {
                "name": metadata.name,
                "range": metadata.range,
                "slots": [],
                "raw_min": None,
                "raw_max": None,
            }
            continue
        raw_min, raw_max = _probe_raw_range(bridge, target, param, slots)
        parameters[str(logical)] = {
            "name": metadata.name,
            "range": metadata.range,
            "slots": list(slots),
            "raw_min": raw_min,
            "raw_max": raw_max,
        }
    return {
        "number": type_number,
        "name": effect_type.name,
        "parameters": parameters,
    }


def measure(
    bridge: Bridge,
    type_numbers: list[int],
    target: Target,
    *,
    port: str = "",
) -> dict[str, Any]:
    """Measure every requested type and return the JSON-ready document."""
    measured: dict[str, Any] = {}
    for type_number in type_numbers:
        measured[str(type_number)] = measure_type(bridge, type_number, target)
    return {
        "version": 1,
        "measured_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "port": port,
        "profile": bridge.profile.name,
        "device_number": bridge.device_number,
        "tool": "tools/fxsweep.py",
        "note": (
            "Measured on one TG500; re-run H04 if another unit or firmware differs."
        ),
        "format": target.fmt,
        "group": target.group,
        "subgroup": target.subgroup,
        "effect": target.effect,
        "slots_per_effect": SLOTS_PER_EFFECT,
        "types": measured,
    }


def _empty_parameters(document: dict[str, Any]) -> list[tuple[str, str]]:
    """Logical parameters that were measured with no physical slot."""
    return [
        (type_number, logical)
        for type_number, entry in document["types"].items()
        for logical, row in entry["parameters"].items()
        if not row["slots"]
    ]


def _parse_type(value: str) -> int:
    try:
        number = int(value, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a number: {value}") from exc
    if not 0 <= number < effects.TYPE_COUNT:
        raise argparse.ArgumentTypeError(
            f"effect type must be 0..{effects.TYPE_COUNT - 1}, got {number}"
        )
    return number


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Measure the TG500 effect slot map (hardware required)."
    )
    parser.add_argument(
        "--list", action="store_true", help="list the effect types and exit"
    )
    parser.add_argument("--port", help="MIDI output port name or substring")
    parser.add_argument(
        "--arm-writes",
        action="store_true",
        help="open the write gate; without this the tool refuses to run",
    )
    parser.add_argument(
        "--format",
        default=dumps.FMT_VOICE,
        choices=sorted(GROUP_BY_FORMAT),
        help="edit-buffer format (default: %(default)s)",
    )
    parser.add_argument(
        "--effect",
        type=int,
        choices=(1, 2),
        default=1,
        help="effect block to sweep (default: %(default)s)",
    )
    parser.add_argument(
        "--type",
        dest="types",
        type=_parse_type,
        action="append",
        help="effect type to measure; repeatable (default: all types)",
    )
    parser.add_argument("--group", type=int, help="parameter-change group")
    parser.add_argument("--subgroup", type=int, default=0)
    parser.add_argument(
        "--settle",
        type=float,
        default=0.15,
        help="seconds to wait after a parameter change (default: %(default)s)",
    )
    parser.add_argument("--mt", type=int, default=127, help="edit-buffer memory type")
    parser.add_argument("--mode", type=int, choices=(0, 1, 2), help="effect mode")
    parser.add_argument("--timeout", type=float, default=2.0)
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="where to write the measured map (default: %(default)s)",
    )
    return parser


def _list_types() -> None:
    for effect_type in effects.EFFECT_TYPES:
        print(f"{effect_type.number:02d}  {effect_type.name}")


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.list:
        _list_types()
        return 0
    if not args.port:
        parser.error("--port is required for a hardware sweep")
    if not args.arm_writes:
        parser.error("refusing to write without --arm-writes")

    group = args.group
    if group is None:
        group = GROUP_BY_FORMAT[args.format]
    mode = args.mode
    if mode is None:
        mode = 1 if args.effect == 1 else 2
    type_numbers = args.types or list(range(effects.TYPE_COUNT))

    transport = RtMidiTransport(args.port, timeout=args.timeout)
    bridge = Bridge(
        banks.TG500,
        transport,
        timeout=args.timeout,
        gate=OpenGate(),
    )
    try:
        detected = bridge.detect()
        if detected is None:
            print(
                "warning: no setup dump identified the unit; continuing as TG500",
                file=sys.stderr,
            )
        target = Target(
            effect=args.effect,
            fmt=args.format,
            mt=args.mt,
            group=group,
            subgroup=args.subgroup,
            mode=mode,
            settle=args.settle,
        )
        document = measure(
            bridge,
            type_numbers,
            target,
            port=transport.name,
        )
    finally:
        transport.close()

    # The loader is the consumer; refuse to write a map it cannot read.
    EffectMap.from_document(document)
    empty = _empty_parameters(document)
    if empty:
        raise SystemExit(
            "refusing to write an incomplete effect map; "
            f"{len(empty)} logical parameter(s) have no slot, starting with "
            f"{empty[:5]}"
        )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {args.output} ({len(type_numbers)} effect types)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
