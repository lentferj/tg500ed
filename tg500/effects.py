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

"""The TG500's effect types and their printed parameters.

Yamaha's *TG500 Owner's Manual* (E1), "The Effects & Their Parameters"
(pp. 271-281), prints 91 effect types numbered 00 through 90.  The section
calls them "90 effect types", but the table itself runs to 90 inclusive; the
numbers here are the manual's, not a reinterpretation of that sentence.

Each type has eight numbered parameter slots.  A dash in the manual means the
slot is unused for that type and is recorded as reserved rather than filled
with a guess.  ``range`` is the manual's printed range verbatim; it describes
the *display*, not the wire encoding.  ``qe`` is the manual's QE column: those
parameters are editable in the Quick Edit modes.

The physical two-byte slots inside a record are a separate question.  E2 marks
the effect parameter block "Not in order" and gives it only first and last
bulk numbers, so :mod:`tg500.effects` does not guess the mapping.  T16's
measured map supplies it, and :func:`param_slot` refuses when that map is
absent or silent.  This module is metadata only: it opens no port and touches
no record.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

__all__ = [
    "DEFAULT_MAP_PATH",
    "EFFECT_TYPES",
    "MAP_VERSION",
    "ONE_SLOT_MAX",
    "SLOTS_PER_EFFECT",
    "SLOT_COUNT",
    "TWO_SLOT_MAX",
    "TYPE_COUNT",
    "EffectMap",
    "EffectMapError",
    "EffectMapMissing",
    "EffectParameter",
    "EffectParameterNotMeasured",
    "EffectType",
    "EffectTypeNotMeasured",
    "MeasuredType",
    "SlotMeasurement",
    "effect_parameter",
    "effect_type",
    "encode_slots",
    "load_map",
    "param_slot",
]

#: Parameters printed for every effect type, numbered 1 through 8.
SLOT_COUNT = 8

#: E1 prints 00 through 90 inclusive.
TYPE_COUNT = 91

#: A one-slot parameter's raw value is one 14-bit word.
ONE_SLOT_MAX = 0x3FFF

#: A two-slot parameter's raw value is 16 bits, high byte in the first slot.
TWO_SLOT_MAX = 0xFFFF


@dataclass(frozen=True)
class EffectParameter:
    """One printed parameter slot of one effect type."""

    number: int
    name: str
    range: str
    qe: bool
    reserved: bool = False


@dataclass(frozen=True)
class EffectType:
    """One effect type and its eight printed slots."""

    number: int
    name: str
    parameters: tuple[EffectParameter, ...]

    def parameter(self, number: int) -> EffectParameter:
        """The printed slot ``number`` (1..8)."""
        if not 1 <= number <= SLOT_COUNT:
            raise KeyError(f"effect parameter must be 1..{SLOT_COUNT}, got {number}")
        return self.parameters[number - 1]

    @property
    def parameter_names(self) -> tuple[str, ...]:
        return tuple(parameter.name for parameter in self.parameters)

    @property
    def editable(self) -> bool:
        """True when at least one slot is not a dash."""
        return any(not parameter.reserved for parameter in self.parameters)


def _effect(
    number: int,
    name: str,
    *rows: tuple[str, str, bool] | None,
) -> EffectType:
    """Build one type, treating an omitted or ``None`` slot as reserved."""
    if len(rows) > SLOT_COUNT:
        raise ValueError(f"effect {number}: at most {SLOT_COUNT} parameter slots")
    parameters: list[EffectParameter] = []
    for slot in range(1, SLOT_COUNT + 1):
        row = rows[slot - 1] if slot <= len(rows) else None
        if row is None:
            parameters.append(EffectParameter(slot, "—", "—", False, reserved=True))
        else:
            parameter_name, parameter_range, qe = row
            parameters.append(
                EffectParameter(slot, parameter_name, parameter_range, qe)
            )
    return EffectType(number, name, tuple(parameters))


EFFECT_TYPES: tuple[EffectType, ...] = (
    _effect(
        0,
        "Through",
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ),
    _effect(
        1,
        "Rev. Hall1",
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", True),
        ("Dffusion", "0 ~ 10", False),
        ("Density", "0 ~ 4", False),
        ("ER/Rev [%]", "0 ~ 100%", False),
        ("Low Gain [dB]", "-12 ~ +12dB", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        2,
        "Rev. Hall2",
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", True),
        ("Dffusion", "0 ~ 10", False),
        ("Init Dly [ms]", "0 ~ 150ms", False),
        ("Rev. Dly [ms]", "0 ~ 100ms", False),
        ("Density", "0 ~ 4", False),
        ("ER/Rev [%]", "0 ~ 100%", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        3,
        "Rev. Room1",
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", True),
        ("Dffusion", "0 ~ 10", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("Rev. Dly [ms]", "0 ~ 130ms", False),
        ("Density", "0 ~ 4", False),
        ("ER/Rev [%]", "0 ~ 100%", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        4,
        "Rev. Room2",
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", True),
        ("Dffusion", "0 ~ 10", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("Rev. Dly [ms]", "0 ~ 130ms", False),
        ("Density", "0 ~ 4", False),
        ("ER/Rev [%]", "0 ~ 100%", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        5,
        "Rev. Room3",
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", True),
        ("Dffusion", "0 ~ 10", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("Rev. Dly [ms]", "0 ~ 130ms", False),
        ("Density", "0 ~ 4", False),
        ("ER/Rev [%]", "0 ~ 100%", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        6,
        "Rev. Stage1",
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", True),
        ("Dffusion", "0 ~ 10", False),
        ("Init Dly [ms]", "0 ~ 60ms", False),
        ("Rev. Dly [ms]", "0 ~ 30ms", False),
        ("Density", "0 ~ 4", False),
        ("ER/Rev [%]", "0 ~ 100%", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        7,
        "Rev. Stage2",
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", True),
        ("Dffusion", "0 ~ 10", False),
        ("Init Dly [ms]", "0 ~ 60ms", False),
        ("Rev. Dly [ms]", "0 ~ 30ms", False),
        ("Density", "0 ~ 4", False),
        ("ER/Rev [%]", "0 ~ 100%", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        8,
        "Rev. Plate",
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", True),
        ("Dffusion", "0 ~ 10", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("Rev. Dly [ms]", "0 ~ 200ms", False),
        ("Density", "0 ~ 4", False),
        ("ER/Rev [%]", "0 ~ 100%", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        9,
        "Rev. WhRoom",
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", True),
        ("Dffusion", "0 ~ 10", False),
        ("Width [m]", "0.5 ~ 23.6m", False),
        ("Height [m]", "0.5 ~ 23.6m", False),
        ("Depth [m]", "0.5 ~ 23.6m", False),
        ("WallVary", "0 ~ 30", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        10,
        "Rev. Tunnel",
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", True),
        ("Dffusion", "0 ~ 10", False),
        ("Width [m]", "0.5 ~ 23.6m", False),
        ("Height [m]", "0.5 ~ 23.6m", False),
        ("Depth [m]", "0.5 ~ 23.6m", False),
        ("WallVary", "0 ~ 30", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        11,
        "Rev. Canyon",
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", True),
        ("Dffusion", "0 ~ 10", False),
        ("Width [m]", "0.5 ~ 23.6m", False),
        ("Height [m]", "0.5 ~ 23.6m", False),
        ("Depth [m]", "0.5 ~ 23.6m", False),
        ("WallVary", "0 ~ 30", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        12,
        "Rev. Basmnt",
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", True),
        ("Dffusion", "0 ~ 10", False),
        ("Width [m]", "0.5 ~ 23.6m", False),
        ("Height [m]", "0.5 ~ 23.6m", False),
        ("Depth [m]", "0.5 ~ 23.6m", False),
        ("WallVary", "0 ~ 30", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        13,
        "Early Ref1",
        ("Type", "Smll, Lrge, Rnd, Rvrs, Plte, Sprg", True),
        ("RoomSize", "0.1 ~ 20.0", True),
        ("Liveness", "0 ~ 10", False),
        ("Dffusion", "0 ~ 10", False),
        ("Init Dly [ms]", "0 ~ 150ms", False),
        ("FB Dly [ms]", "0 ~ 400ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        14,
        "Early Ref2",
        ("Type", "Smll, Lrge, Rnd, Rvrs, Plte, Sprg", True),
        ("RoomSize", "0.1 ~ 20.0", True),
        ("Liveness", "0 ~ 10", False),
        ("Dffusion", "0 ~ 10", False),
        ("Init Dly [ms]", "0 ~ 150ms", False),
        ("FB Dly [ms]", "0 ~ 400ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        15,
        "Gate Rev.",
        ("Type", "A, B", True),
        ("RoomSize", "0.1 ~ 20.0", True),
        ("Liveness", "0 ~ 10", False),
        ("Dffusion", "0 ~ 10", False),
        ("Init Dly [ms]", "0 ~ 150ms", False),
        ("FB Dly [ms]", "0 ~ 400ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        16,
        "Revrs Gate",
        ("Type", "A, B", True),
        ("RoomSize", "0.1 ~ 20.0", True),
        ("Liveness", "0 ~ 10", False),
        ("Dffusion", "0 ~ 10", False),
        ("Init Dly [ms]", "0 ~ 150ms", False),
        ("FB Dly [ms]", "0 ~ 400ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        17,
        "Dly L, R",
        ("L Dly [ms]", "0 ~ 680ms", True),
        ("R Dly [ms]", "0 ~ 680ms", True),
        ("FB1 Dly [ms]", "0 ~ 680ms", False),
        ("FB1 Gain [%]", "-99 ~ +99%", True),
        ("FB2 Dly [ms]", "0 ~ 680ms", False),
        ("FB2 Gain [%]", "-99 ~ +99%", False),
        ("FB High", "0.1 ~ 1.0", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
    ),
    _effect(
        18,
        "Dly L, C, R",
        ("L Dly [ms]", "0 ~ 680ms", True),
        ("R Dly [ms]", "0 ~ 680ms", True),
        ("Cntr Dly [ms]", "0 ~ 680ms", True),
        ("FB Sync", "Lch, Rch, Cntr, L, R", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("FB High", "0.1 ~ 1.0", False),
        ("HPF [Hz]", "thru, 32 ~ 1000Hz", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
    ),
    _effect(
        19,
        "St. Echo",
        ("L IntDly [ms]", "0 ~ 340ms", True),
        ("L FB Dly [ms]", "0 ~ 340ms", False),
        ("L FBGain [%]", "-99 ~ +99%", False),
        ("R IntDly [ms]", "0 ~ 340ms", True),
        ("R FB Dly [ms]", "0 ~ 340ms", False),
        ("R FBGain [%]", "-99 ~ +99%", False),
        ("FB High", "0.1 ~ 1.0", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", True),
    ),
    _effect(
        20,
        "Pit Chnge1",
        ("1 Pitch", "-24 ~ +24", True),
        ("1 Fine", "-100 ~ +100", False),
        ("1 Dly [ms]", "0 ~ 300ms", False),
        ("2 Pitch", "-24 ~ +24", True),
        ("2 Fine", "-100 ~ +100", False),
        ("2 Dly [ms]", "0 ~ 300ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("1/2 Bal. [%]", "0 ~ 100%", True),
    ),
    _effect(
        21,
        "Pit Chnge2",
        ("L Pitch", "-24 ~ +24", False),
        ("L Fine", "-100 ~ +100", True),
        ("L Dly [ms]", "0 ~ 300ms", False),
        ("L FBGain [%]", "-99 ~ +99%", False),
        ("R Pitch", "-24 ~ +24", False),
        ("R Fine", "-100 ~ +100", True),
        ("R Dly [ms]", "0 ~ 300ms", False),
        ("R FBGain [%]", "-99 ~ +99%", False),
    ),
    _effect(
        22,
        "Pit Chnge3",
        ("1 Pitch", "-24 ~ +24", True),
        ("1 Fine", "-100 ~ +100", False),
        ("2 Pitch", "-24 ~ +24", True),
        ("2 Fine", "-100 ~ +100", False),
        ("3 Pitch", "-24 ~ +24", True),
        ("3 Fine", "-100 ~ +100", False),
        ("Dly Time [ms]", "0 ~ 600ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
    ),
    _effect(
        23,
        "Aural Exc.",
        ("HPF [kHz]", "500Hz ~ 16.0kHz", True),
        ("Enhance [%]", "0 ~ 100%", True),
        ("Exc. Lvl [%]", "0 ~ 100%", True),
        ("Init Dly [ms]", "0.0 ~ 99.9ms", False),
        None,
        None,
        None,
        None,
    ),
    _effect(
        24,
        "EG Flanger",
        ("Atk Time [ms]", "2.0ms ~ 22.0s", False),
        ("Atk Lvl [%]", "0 ~ 100%", False),
        ("Rls Time [ms]", "2.0ms ~ 22.0s", False),
        ("EG Targt", "Freq, Dpth", True),
        ("Mod. Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("Mod. Dpth [%]", "0 ~ 100%", True),
        ("Mod. Dly [ms]", "0.1 ~ 99.9ms", False),
        ("Mod. FBG [%]", "0 ~ 99%", False),
    ),
    _effect(
        25,
        "EG Chorus",
        ("Atk Time [ms]", "2.0ms ~ 22.0s", False),
        ("Atk Lvl [%]", "0 ~ 100%", False),
        ("Rls Time [ms]", "2.0ms ~ 22.0s", False),
        ("EG Targt", "Freq, Dpth", True),
        ("Mod. Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("PM Depth [%]", "0 ~ 100%", True),
        ("AM Depth [%]", "0 ~ 100%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        26,
        "EG Sympho",
        ("Atk Time [ms]", "2.0ms ~ 22.0s", False),
        ("Atk Lvl [%]", "0 ~ 100%", False),
        ("Rls Time [ms]", "2.0ms ~ 22.0s", False),
        ("EG Targt", "Freq, Dpth", True),
        ("Mod. Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("Mod. Dpth [%]", "0 ~ 100%", True),
        ("Init Dly [ms]", "0 ~ 300ms", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        27,
        "EG Phaser",
        ("Atk Time [ms]", "2.0ms ~ 22.0s", False),
        ("Atk Lvl [%]", "0 ~ 100%", False),
        ("Rls Time [ms]", "2.0ms ~ 22.0s", False),
        ("EG Targt", "Freq, Dpth", True),
        ("Mod. Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("Mod. Dpth [%]", "0 ~ 100%", True),
        ("Mod. Dly [ms]", "0.1 ~ 5.0ms", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        28,
        "Rotary SP.",
        ("Mid. Spd [Hz]", "0.1 ~ 40.0Hz", False),
        ("Depth [%]", "0 ~ 100%", True),
        ("TrnsTime [ms]", "2.0ms ~ 22.0s", True),
        ("Spd Diff [Hz]", "0.05 ~ 5.80Hz", False),
        ("L/M/H Sw", "Low, Mid, High", True),
        ("Low Gain [dB]", "-12 ~ +12dB", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        None,
    ),
    _effect(
        29,
        "Ring Mod.",
        ("WaveType", "tri, dwn, up, squ, sin", True),
        ("WaveFreq [Hz]", "1 ~ 180Hz", False),
        ("PM Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("PM Depth [%]", "0 ~ 100%", True),
        ("AM Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("AM Depth [%]", "0 ~ 100%", True),
        ("Low Gain [dB]", "-12 ~ +12dB", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        30,
        "D.Flt (Wah)",
        ("Flt Freq [kHz]", "315Hz ~ 14.0kHz", True),
        ("Flt1 Q", "1.0 ~ 5.0", True),
        ("Flt1Gain [dB]", "0 ~ +12dB", True),
        ("Flt2 Q", "0.1 ~ 0.7", False),
        ("Wah Dly [ms]", "0 ~ 680ms", False),
        ("FB Dly [ms]", "0 ~ 680ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Dly Lvl [%]", "0 ~ 100%", False),
    ),
    _effect(
        31,
        "Dly → Rev",
        ("L Dly [ms]", "0 ~ 400ms", True),
        ("R Dly [ms]", "0 ~ 400ms", True),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", False),
        ("High", "0.1 ~ 1.5", False),
        ("ER/Rev [%]", "0 ~ 100%", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
        ("Rev Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        32,
        "Echo → Rev",
        ("L Dly [ms]", "0 ~ 200ms", True),
        ("L FB Gain [%]", "-99 ~ +99%", False),
        ("R Dly [ms]", "0 ~ 200ms", True),
        ("R FB Gain [%]", "-99 ~ +99%", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", False),
        ("High", "0.1 ~ 1.5", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
        ("Rev Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        33,
        "Flg → Rev",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 30.0ms", False),
        ("Mod.FBG [%]", "0 ~ 99%", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", False),
        ("High", "0.1 ~ 1.5", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
        ("Rev Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        34,
        "Cho → Rev",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("PM Depth [%]", "0 ~ 100%", True),
        ("AM Depth [%]", "0 ~ 100%", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", False),
        ("High", "0.1 ~ 1.5", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
        ("Rev Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        35,
        "Sym → Rev",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", False),
        ("High", "0.1 ~ 1.5", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
        ("Rev Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        36,
        "Pha → Rev",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 5.0ms", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", False),
        ("High", "0.1 ~ 1.5", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
        ("Rev Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        37,
        "Pit → Rev",
        ("L Pitch", "-24 ~ +24", False),
        ("L Fine", "-100 ~ +100", True),
        ("R Pitch", "-24 ~ +24", False),
        ("R Fine", "-100 ~ +100", True),
        ("Rev.Time [s]", "0.3 ~ 30.0s", False),
        ("High", "0.1 ~ 1.5", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
        ("Rev Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        38,
        "Exc → Rev",
        ("HPF [kHz]", "500Hz ~ 16.0kHz", True),
        ("Enhance [%]", "0 ~ 100%", True),
        ("Exc.Lvl [%]", "0 ~ 100%", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", False),
        ("High", "0.1 ~ 1.5", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
        ("Rev Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        39,
        "Dist → Rev",
        ("Dist.Level [%]", "0 ~ 100%", True),
        ("Mid.Freq [kHz]", "315Hz ~ 6.3kHz", False),
        ("Mid.Gain [dB]", "-12 ~ +12dB", False),
        ("Tre.Gain [dB]", "-12 ~ +12dB", True),
        ("Rev.Time [s]", "0.3 ~ 30.0s", False),
        ("High", "0.1 ~ 1.5", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
        ("Rev Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        40,
        "Pan → Rev",
        ("Type", "L→R, R→L, L<>R", True),
        ("Speed", "1 ~ 52", True),
        ("Fade In [%]", "-100 ~ +100%", False),
        ("L/R Dpth [%]", "0 ~ 100%", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", False),
        ("High", "0.1 ~ 1.5", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
        ("Rev Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        41,
        "Flg → Dly",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 30.0ms", False),
        ("Mod.FBG [%]", "0 ~ 99%", False),
        ("L Dly [ms]", "0 ~ 600ms", False),
        ("R Dly [ms]", "0 ~ 600ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Dly Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        42,
        "Cho → Dly",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("PM Depth [%]", "0 ~ 100%", True),
        ("AM Depth [%]", "0 ~ 100%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("L Dly [ms]", "0 ~ 600ms", False),
        ("R Dly [ms]", "0 ~ 600ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Dly Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        43,
        "Sym → Dly",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        None,
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("L Dly [ms]", "0 ~ 600ms", False),
        ("R Dly [ms]", "0 ~ 600ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Dly Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        44,
        "Pha → Dly",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("Mod.Depth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 5.0ms", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("L Dly [ms]", "0 ~ 600ms", False),
        ("R Dly [ms]", "0 ~ 600ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Dly Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        45,
        "Pit → Dly",
        ("L Pitch", "-24 ~ +24", False),
        ("L Fine", "-100 ~ +100", True),
        ("R Pitch", "-24 ~ +24", False),
        ("R Fine", "-100 ~ +100", True),
        ("L Dly [ms]", "0 ~ 600ms", False),
        ("R Dly [ms]", "0 ~ 600ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Dly Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        46,
        "Exc → Dly",
        ("HPF [kHz]", "500Hz ~ 16.0kHz", True),
        ("Enhance [%]", "0 ~ 100%", True),
        ("Exc.Lvl [%]", "0 ~ 100%", False),
        ("Init Dly [ms]", "0.0 ~ 80.0ms", False),
        ("L Dly [ms]", "0 ~ 600ms", False),
        ("R Dly [ms]", "0 ~ 600ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Dly Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        47,
        "Dist → Dly",
        ("Dist.Lvl [%]", "0 ~ 100%", True),
        ("Mid.Freq [kHz]", "315Hz ~ 6.3kHz", False),
        ("Mid.Gain [dB]", "-12 ~ +12dB", False),
        ("Tre.Gain [dB]", "-12 ~ +12dB", False),
        ("L Dly [ms]", "0 ~ 680ms", True),
        ("R Dly [ms]", "0 ~ 680ms", True),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Dly Lvl [%]", "0 ~ 100%", False),
    ),
    _effect(
        48,
        "Pan → Dly",
        ("Type", "L→R, R→L, L<>R", True),
        ("Speed", "1 ~ 52", True),
        ("Fade In [%]", "-100 ~ +100%", False),
        ("L/R Dpth [%]", "0 ~ 100%", False),
        ("L Dly [ms]", "0 ~ 680ms", False),
        ("R Dly [ms]", "0 ~ 680ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Dly Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        49,
        "Dist → Echo",
        ("Dist.Lvl [%]", "0 ~ 100%", True),
        ("Mid.Freq [kHz]", "315Hz ~ 6.3kHz", False),
        ("Mid.Gain [dB]", "-12 ~ +12dB", False),
        ("Tre.Gain [dB]", "-12 ~ +12dB", False),
        ("L Dly [ms]", "0 ~ 340ms", True),
        ("R Dly [ms]", "0 ~ 340ms", True),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Echo Lvl [%]", "0 ~ 100%", False),
    ),
    _effect(
        50,
        "EQ → Rev1",
        ("Low Freq [kHz]", "32Hz ~ 2.0kHz", False),
        ("Low Gain [dB]", "-12 ~ +12dB", True),
        ("Hi Freq [kHz]", "500Hz ~ 16.0kHz", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", True),
        ("Rev.Time [s]", "0.3 ~ 30.0s", False),
        ("High", "0.1 ~ 1.5", False),
        ("ER/Rev [%]", "0 ~ 100%", False),
        ("Rev Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        51,
        "EQ → Rev2",
        ("Low Freq [kHz]", "32Hz ~ 2.0kHz", False),
        ("Low Gain [dB]", "-12 ~ +12dB", True),
        ("Hi Freq [kHz]", "500Hz ~ 16.0kHz", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", True),
        ("Rev.Time [s]", "0.3 ~ 30.0s", False),
        ("High", "0.1 ~ 1.5", False),
        ("Init Dly [ms]", "0 ~ 250ms", False),
        ("Rev Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        52,
        "EQ → ER",
        ("Low Freq [kHz]", "32Hz ~ 2.0kHz", False),
        ("Low Gain [dB]", "-12 ~ +12dB", True),
        ("Hi Freq [kHz]", "500Hz ~ 16.0kHz", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", True),
        ("Type", "Smll, Lrge, Rnd, Rvrs, Plte, Sprg", False),
        ("Dffusion", "0 ~ 10", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("ER Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        53,
        "EQ → Dly",
        ("Low Freq [kHz]", "32Hz ~ 2.0kHz", False),
        ("Low Gain [dB]", "-12 ~ +12dB", True),
        ("Hi Freq [kHz]", "500Hz ~ 16.0kHz", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", True),
        ("L Dly [ms]", "0 ~ 680ms", False),
        ("R Dly [ms]", "0 ~ 680ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Dly Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        54,
        "EQ → Echo",
        ("Low Freq [kHz]", "32Hz ~ 2.0kHz", False),
        ("Low Gain [dB]", "-12 ~ +12dB", True),
        ("Hi Freq [kHz]", "500Hz ~ 16.0kHz", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", True),
        ("L Dly [ms]", "0 ~ 340ms", False),
        ("R Dly [ms]", "0 ~ 340ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Echo Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        55,
        "EQ → Flg",
        ("Low Freq [kHz]", "32Hz ~ 2.0kHz", False),
        ("Low Gain [dB]", "-12 ~ +12dB", True),
        ("Hi Freq [kHz]", "500Hz ~ 16.0kHz", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", True),
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod. Dpth [%]", "0 ~ 100%", False),
        ("Mod.FBG [%]", "0 ~ 99%", False),
        ("Flg Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        56,
        "EQ → Cho",
        ("Low Freq [kHz]", "32Hz ~ 2.0kHz", False),
        ("Low Gain [dB]", "-12 ~ +12dB", True),
        ("Hi Freq [kHz]", "500Hz ~ 16.0kHz", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", True),
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("PM Depth [%]", "0 ~ 100%", False),
        ("AM Depth [%]", "0 ~ 100%", False),
        ("Cho Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        57,
        "EQ → Sym",
        ("Low Freq [kHz]", "32Hz ~ 2.0kHz", False),
        ("Low Gain [dB]", "-12 ~ +12dB", True),
        ("Hi Freq [kHz]", "500Hz ~ 16.0kHz", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", True),
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", False),
        ("Init Dly [ms]", "0 ~ 300ms", False),
        ("Sym Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        58,
        "EQ → Pha",
        ("Low Freq [kHz]", "32Hz ~ 2.0kHz", False),
        ("Low Gain [dB]", "-12 ~ +12dB", True),
        ("Hi Freq [kHz]", "500Hz ~ 16.0kHz", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", True),
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", False),
        ("Mod.Dly [ms]", "0.1 ~ 5.0ms", False),
        ("Pha Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        59,
        "EQ → Pit",
        ("Low Freq [kHz]", "32Hz ~ 2.0kHz", False),
        ("Low Gain [dB]", "-12 ~ +12dB", True),
        ("Hi Freq [kHz]", "500Hz ~ 16.0kHz", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", True),
        ("L Fine", "-999 ~ +999", False),
        ("R Fine", "-999 ~ +999", False),
        ("Init Dly [ms]", "0 ~ 300ms", False),
        ("Pit Lvl [%]", "0 ~ 100%", True),
    ),
    _effect(
        60,
        "EQ → Pan",
        ("Low Freq [kHz]", "32Hz ~ 2.0kHz", False),
        ("Low Gain [dB]", "-12 ~ +12dB", True),
        ("Hi Freq [kHz]", "500Hz ~ 16.0kHz", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", True),
        ("Type", "L→R, R→L, L<>R", True),
        ("Speed", "1 ~ 52", False),
        ("Fade In [%]", "-100 ~ +100%", False),
        ("L/R Dpth [%]", "0 ~ 100%", False),
    ),
    _effect(
        61,
        "Hall & Plate",
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", False),
        ("Dffusion", "0 ~ 10", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", False),
        ("Dffusion", "0 ~ 10", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
    ),
    _effect(
        62,
        "Echo & Rev",
        ("L Dly [ms]", "0 ~ 200ms", True),
        ("L FB Gain [%]", "-99 ~ +99%", False),
        ("R Dly [ms]", "0 ~ 200ms", True),
        ("R FB Gain [%]", "-99 ~ +99%", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", False),
        ("ER/Rev [%]", "0 ~ 100%", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
    ),
    _effect(
        63,
        "Flg & Rev",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 30.0ms", False),
        ("Mod.FBG [%]", "0 ~ 99%", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
    ),
    _effect(
        64,
        "Cho & Rev",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("PM Depth [%]", "0 ~ 100%", True),
        ("AM Depth [%]", "0 ~ 100%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
    ),
    _effect(
        65,
        "Sym & Rev",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        None,
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
    ),
    _effect(
        66,
        "Pha & Rev",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", True),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 5.0ms", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
    ),
    _effect(
        67,
        "Pit & Rev",
        ("L Pitch", "-24 ~ +24", False),
        ("L Fine", "-100 ~ +100", True),
        ("R Pitch", "-24 ~ +24", False),
        ("R Fine", "-100 ~ +100", True),
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
    ),
    _effect(
        68,
        "Exc & Rev",
        ("HPF [kHz]", "500Hz ~ 16.0kHz", True),
        ("Enhance [%]", "0 ~ 100%", True),
        ("Exc Lvl [%]", "0 ~ 100%", False),
        ("Init Dly [ms]", "0.0 ~ 50.0ms", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
    ),
    _effect(
        69,
        "Dist & Rev",
        ("Dist.Lvl [%]", "0 ~ 100%", True),
        ("Mid.Freq [kHz]", "315Hz ~ 6.3kHz", False),
        ("Mid.Gain [dB]", "-12 ~ +12dB", False),
        ("Tre.Gain [dB]", "-12 ~ +12dB", True),
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", False),
        ("Init Dly [ms]", "0 ~ 200ms", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
    ),
    _effect(
        70,
        "Pan & Rev",
        ("Type", "L→R, R→L, L<>R", True),
        ("Speed", "1 ~ 52", True),
        ("Fade In [%]", "-100 ~ +100%", False),
        ("L/R Dpth [%]", "0 ~ 100%", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", False),
        ("Init Dly [ms]", "0 ~ 150ms", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
    ),
    _effect(
        71,
        "Dly & Rev",
        ("L Dly [ms]", "0 ~ 400ms", True),
        ("R Dly [ms]", "0 ~ 400ms", True),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Rev.Time [s]", "0.3 ~ 30.0s", True),
        ("High", "0.1 ~ 1.5", False),
        ("Dffusion", "0 ~ 10", False),
        ("ER/Rev [%]", "0 ~ 100%", False),
        ("LPF [kHz]", "1.0 ~ 16.0kHz, thru", False),
    ),
    _effect(
        72,
        "Dly & Dly",
        ("L Dly [ms]", "0 ~ 340ms", True),
        ("R Dly [ms]", "0 ~ 340ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Hi Gain [%]", "-12 ~ +12dB", False),
        ("L Dly [ms]", "0 ~ 340ms", True),
        ("R Dly [ms]", "0 ~ 340ms", False),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        73,
        "Flg & Dly",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [ms]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 30.0ms", False),
        ("Mod.FBG [%]", "0 ~ 99%", False),
        ("L Dly [ms]", "0 ~ 600ms", True),
        ("R Dly [ms]", "0 ~ 600ms", True),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        74,
        "Cho & Dly",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("PM Depth [%]", "0 ~ 100%", True),
        ("AM Depth [%]", "0 ~ 100%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("L Dly [ms]", "0 ~ 600ms", True),
        ("R Dly [ms]", "0 ~ 600ms", True),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        75,
        "Sym & Dly",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        None,
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("L Dly [ms]", "0 ~ 600ms", True),
        ("R Dly [ms]", "0 ~ 600ms", True),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        76,
        "Pha & Dly",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 5.0ms", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("L Dly [ms]", "0 ~ 600ms", True),
        ("R Dly [ms]", "0 ~ 600ms", True),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        77,
        "Pit & Dly",
        ("L Pitch", "-24 ~ +24", False),
        ("L Fine", "-100 ~ +100", True),
        ("R Pitch", "-24 ~ +24", False),
        ("R Fine", "-100 ~ +100", True),
        ("L Dly [ms]", "0 ~ 600ms", False),
        ("R Dly [ms]", "0 ~ 600ms", False),
        ("FB Gain [%]", "-99 ~ +99%", True),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        78,
        "Exc & Dly",
        ("HPF [kHz]", "500Hz ~ 16.0kHz", False),
        ("Enhance [%]", "0 ~ 100%", True),
        ("Exc.Lvl [%]", "0 ~ 100%", False),
        ("Init Dly [ms]", "0.0 ~ 80.0ms", False),
        ("L Dly [ms]", "0 ~ 600ms", True),
        ("R Dly [ms]", "0 ~ 600ms", True),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        79,
        "Dist & Dly",
        ("Dist.Lvl [%]", "0 ~ 100%", True),
        ("Mid.Freq [kHz]", "315Hz ~ 6.3kHz", False),
        ("Mid.Gain [dB]", "-12 ~ +12dB", False),
        ("Tre.Gain [dB]", "-12 ~ +12dB", False),
        ("L Dly [ms]", "0 ~ 680ms", True),
        ("R Dly [ms]", "0 ~ 680ms", True),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        80,
        "Pan & Dly",
        ("Type", "L→R, R→L, L<>R", True),
        ("Speed", "1 ~ 52", False),
        ("Fade In [%]", "-100 ~ +100%", False),
        ("L/R Dpth [%]", "0 ~ 100%", False),
        ("L Dly [ms]", "0 ~ 680ms", True),
        ("R Dly [ms]", "0 ~ 680ms", True),
        ("FB Gain [%]", "-99 ~ +99%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        81,
        "Flg & Flg",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 99.9ms", False),
        ("Mod.FBG [%]", "0 ~ 99%", False),
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 99.9ms", False),
        ("Mod.FBG [%]", "0 ~ 99%", False),
    ),
    _effect(
        82,
        "Flg & Cho",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 99.9ms", False),
        ("Mod.FBG [%]", "0 ~ 99%", True),
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("PM Depth [%]", "0 ~ 100%", True),
        ("AM Depth [%]", "0 ~ 100%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        83,
        "Flg & Sym",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 99.9ms", False),
        ("Mod.FBG [%]", "0 ~ 99%", True),
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Init Dly [ms]", "0 ~ 300ms", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        84,
        "Flg & Pha",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 99.9ms", False),
        ("Mod.FBG [%]", "0 ~ 99%", True),
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 5.0ms", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        85,
        "Cho & Cho",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("PM Depth [%]", "0 ~ 100%", True),
        ("AM Depth [%]", "0 ~ 100%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("PM Depth [%]", "0 ~ 100%", True),
        ("AM Depth [%]", "0 ~ 100%", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        86,
        "Cho & Sym",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("PM Depth [%]", "0 ~ 100%", True),
        ("AM Depth [%]", "0 ~ 100%", True),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Init Dly [ms]", "0 ~ 300ms", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        87,
        "Cho & Pha",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("PM Depth [%]", "0 ~ 100%", True),
        ("AM Depth [%]", "0 ~ 100%", True),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 5.0ms", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        88,
        "Sym & Sym",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Init Dly [ms]", "0 ~ 300ms", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Init Dly [ms]", "0 ~ 300ms", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        89,
        "Sym & Pha",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Init Dly [ms]", "0 ~ 300ms", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 5.0ms", True),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
    _effect(
        90,
        "Pha & Pha",
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 5.0ms", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
        ("Mod.Freq [Hz]", "0.1 ~ 40.0Hz", False),
        ("Mod.Dpth [%]", "0 ~ 100%", True),
        ("Mod.Dly [ms]", "0.1 ~ 5.0ms", False),
        ("Hi Gain [dB]", "-12 ~ +12dB", False),
    ),
)


_BY_NUMBER: dict[int, EffectType] = {effect.number: effect for effect in EFFECT_TYPES}


def effect_type(number: int) -> EffectType:
    """The type numbered ``number`` (0..90)."""
    try:
        return _BY_NUMBER[number]
    except KeyError as exc:
        raise KeyError(f"unknown effect type: {number}") from exc


def effect_parameter(type_number: int, parameter_number: int) -> EffectParameter:
    """One printed parameter of one effect type."""
    return effect_type(type_number).parameter(parameter_number)


# --- measured slot map ------------------------------------------------------
#
# E2 leaves the physical effect slots "Not in order": twelve two-byte slots
# (24 bytes) hold the eight logical parameters, and the type decides which
# slot is which.  The map is measured from a unit by tools/fxsweep.py and is
# deliberately gitignored.  Nothing below guesses a value from the manual's
# parameter order.

#: Where H04's measured map lives; absent until a unit has been swept.
DEFAULT_MAP_PATH = Path(__file__).with_name("data") / "effects.json"

#: The on-disk schema understood by this module.
MAP_VERSION = 1

#: Physical two-byte slots in one effect block.
SLOTS_PER_EFFECT = 12


class EffectMapError(ValueError):
    """A measured map is malformed or cannot answer the question asked."""


class EffectMapMissing(EffectMapError):
    """No measured map exists at the requested path."""


class EffectTypeNotMeasured(EffectMapError):
    """The requested effect type is absent from the measured map."""


class EffectParameterNotMeasured(EffectMapError):
    """The requested logical parameter is absent from the measured type."""


@dataclass(frozen=True)
class SlotMeasurement:
    """One logical parameter's measured place in the physical slot block."""

    logical: int
    name: str
    printed_range: str
    slots: tuple[int, ...]
    raw_min: int | None = None
    raw_max: int | None = None


@dataclass(frozen=True)
class MeasuredType:
    """The measured rows for one effect type."""

    number: int
    name: str
    parameters: tuple[SlotMeasurement, ...]

    def parameter(self, logical: int) -> SlotMeasurement | None:
        for measurement in self.parameters:
            if measurement.logical == logical:
                return measurement
        return None


@dataclass(frozen=True)
class EffectMap:
    """A measured ``effects.json`` document."""

    version: int
    types: dict[int, MeasuredType]
    path: Path | None = None

    @classmethod
    def load(cls, path: Path | str = DEFAULT_MAP_PATH) -> EffectMap:
        """Read and validate one measured map."""
        target = Path(path)
        try:
            text = target.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise EffectMapMissing(
                f"no measured effect map at {target}; run tools/fxsweep.py "
                "against a unit first"
            ) from exc
        except OSError as exc:
            raise EffectMapError(f"cannot read effect map {target}: {exc}") from exc
        try:
            document = json.loads(text)
        except json.JSONDecodeError as exc:
            raise EffectMapError(f"{target}: invalid JSON: {exc}") from exc
        return cls.from_document(document, path=target)

    @classmethod
    def from_document(
        cls,
        document: object,
        *,
        path: Path | None = None,
    ) -> EffectMap:
        """Validate a parsed map document."""
        if not isinstance(document, dict):
            raise EffectMapError("effect map must be a JSON object")
        version = _map_number(document.get("version"), "version", 1, MAP_VERSION)
        slots_per_effect = document.get("slots_per_effect", SLOTS_PER_EFFECT)
        _map_number(
            slots_per_effect, "slots_per_effect", SLOTS_PER_EFFECT, SLOTS_PER_EFFECT
        )
        raw_types = document.get("types")
        if not isinstance(raw_types, dict):
            raise EffectMapError("effect map has no 'types' object")
        types: dict[int, MeasuredType] = {}
        for key, entry in raw_types.items():
            measured = _measured_type(key, entry)
            if measured.number in types:
                raise EffectMapError(f"duplicate effect type {measured.number}")
            types[measured.number] = measured
        return cls(version=version, types=types, path=path)

    def measured_type(self, type_number: int) -> MeasuredType:
        """The measured rows for ``type_number``, or refuse."""
        try:
            return self.types[type_number]
        except KeyError as exc:
            raise EffectTypeNotMeasured(
                f"effect type {type_number} is not in the measured map; "
                "refusing to guess its slots"
            ) from exc

    def measurement(self, type_number: int, logical: int) -> SlotMeasurement:
        """One logical parameter's measurement, or refuse."""
        measured = self.measured_type(type_number)
        if not 1 <= logical <= SLOT_COUNT:
            raise EffectParameterNotMeasured(
                f"effect parameter must be 1..{SLOT_COUNT}, got {logical}"
            )
        result = measured.parameter(logical)
        if result is None:
            raise EffectParameterNotMeasured(
                f"effect type {type_number} has no measured parameter {logical}"
            )
        return result

    def param_slots(self, type_number: int, logical: int) -> tuple[int, ...]:
        """The measured physical slots for one logical parameter."""
        measurement = self.measurement(type_number, logical)
        if not measurement.slots:
            raise EffectMapError(
                f"effect type {type_number} parameter {logical} has no slot"
            )
        return measurement.slots

    def param_slot(self, type_number: int, logical: int) -> int:
        """The one-based physical slot holding logical parameter ``logical``."""
        measurement = self.measurement(type_number, logical)
        if len(measurement.slots) != 1:
            raise EffectMapError(
                f"effect type {type_number} parameter {logical} measured "
                f"{len(measurement.slots)} slots; refusing to pick one"
            )
        return measurement.slots[0]


def encode_slots(measurement: SlotMeasurement, value: int) -> tuple[int, ...]:
    """Encode one measured parameter into its physical slot words.

    A one-slot parameter carries the 14-bit value directly.  A two-slot
    parameter carries a 16-bit raw value as high byte then low byte; the
    TG500's own parameter-change path produced exactly that split in H04.
    A value that does not fit the measured shape is refused rather than
    truncated, so a malformed map cannot write a wrong slot silently.
    """
    if len(measurement.slots) == 1:
        if not 0 <= value <= ONE_SLOT_MAX:
            raise EffectMapError(
                f"effect parameter {measurement.logical} value {value} does not "
                f"fit one slot (0..{ONE_SLOT_MAX})"
            )
        return (value,)
    if len(measurement.slots) == 2:
        if not 0 <= value <= TWO_SLOT_MAX:
            raise EffectMapError(
                f"effect parameter {measurement.logical} value {value} does not "
                f"fit two slots (0..{TWO_SLOT_MAX})"
            )
        return (value >> 8, value & 0xFF)
    raise EffectMapError(
        f"effect parameter {measurement.logical} measured "
        f"{len(measurement.slots)} slots; refusing to guess an encoding"
    )


def _map_number(value: object, label: str, low: int, high: int) -> int:
    """Parse one integer map field, rejecting JSON booleans and out-of-range."""
    if isinstance(value, bool):
        raise EffectMapError(f"{label} must be an integer, not a boolean")
    if isinstance(value, str):
        try:
            value = int(value, 10)
        except ValueError as exc:
            raise EffectMapError(f"{label} must be an integer, got {value!r}") from exc
    if not isinstance(value, int):
        raise EffectMapError(f"{label} must be an integer, got {value!r}")
    if not low <= value <= high:
        raise EffectMapError(f"{label} must be {low}..{high}, got {value}")
    return value


def _slot_measurement(
    type_number: int,
    logical_key: object,
    raw: object,
) -> SlotMeasurement:
    logical = _map_number(logical_key, "logical parameter", 1, SLOT_COUNT)
    metadata = effect_type(type_number).parameter(logical)
    if metadata.reserved:
        raise EffectMapError(
            f"effect type {type_number} slot {logical} is reserved in E1; "
            "a measured map cannot assign it"
        )
    if not isinstance(raw, dict):
        raise EffectMapError(
            f"effect type {type_number} parameter {logical} must be an object"
        )
    raw_slots = raw.get("slots")
    if not isinstance(raw_slots, list):
        raise EffectMapError(
            f"effect type {type_number} parameter {logical} has no 'slots' list"
        )
    slots: list[int] = []
    for value in raw_slots:
        slot = _map_number(value, "physical slot", 1, SLOTS_PER_EFFECT)
        if slot in slots:
            raise EffectMapError(
                f"effect type {type_number} parameter {logical} repeats slot {slot}"
            )
        slots.append(slot)
    raw_min = raw.get("raw_min")
    raw_max = raw.get("raw_max")
    if raw_min is None and raw_max is None:
        low = high = None
    else:
        low = _map_number(raw_min, "raw_min", 0, 0x3FFF)
        high = _map_number(raw_max, "raw_max", 0, 0x3FFF)
        if low > high:
            raise EffectMapError(
                f"effect type {type_number} parameter {logical}: "
                f"raw_min {low} exceeds raw_max {high}"
            )
    return SlotMeasurement(
        logical=logical,
        name=metadata.name,
        printed_range=metadata.range,
        slots=tuple(sorted(slots)),
        raw_min=low,
        raw_max=high,
    )


def _measured_type(key: object, entry: object) -> MeasuredType:
    number = _map_number(key, "effect type", 0, TYPE_COUNT - 1)
    if not isinstance(entry, dict):
        raise EffectMapError(f"effect type {number} must be an object")
    raw_parameters = entry.get("parameters", {})
    if not isinstance(raw_parameters, dict):
        raise EffectMapError(f"effect type {number} has no 'parameters' object")
    parameters: list[SlotMeasurement] = []
    seen: set[int] = set()
    for logical_key, raw in raw_parameters.items():
        measurement = _slot_measurement(number, logical_key, raw)
        if measurement.logical in seen:
            raise EffectMapError(
                f"effect type {number} repeats parameter {measurement.logical}"
            )
        seen.add(measurement.logical)
        parameters.append(measurement)
    parameters.sort(key=lambda measurement: measurement.logical)
    return MeasuredType(
        number=number, name=effect_type(number).name, parameters=tuple(parameters)
    )


@lru_cache(maxsize=1)
def _default_map() -> EffectMap:
    return EffectMap.load(DEFAULT_MAP_PATH)


def load_map(path: Path | str | None = None, *, reload: bool = False) -> EffectMap:
    """Load a measured map; the default path is cached until ``reload``."""
    if path is not None:
        return EffectMap.load(path)
    if reload:
        _default_map.cache_clear()
    return _default_map()


def param_slot(
    type_number: int,
    logical: int,
    *,
    mapping: EffectMap | None = None,
) -> int:
    """The physical slot for one logical parameter, from a measured map.

    Without an explicit ``mapping`` this reads :data:`DEFAULT_MAP_PATH`.  A
    missing map, a missing type or a missing parameter all refuse rather than
    falling back to the manual's parameter number.
    """
    measured = load_map() if mapping is None else mapping
    return measured.param_slot(type_number, logical)
