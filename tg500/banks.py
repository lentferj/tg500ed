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

"""Bank map and TG500/SY85 profiles.

The TG500's banks, their sizes and their memory types are transcribed from
Yamaha's *TG500 Owner's Manual* (E1) and the *TG500 MIDI Data Format* (E2):

* E1, "384 Presets and 192 User RAM Locations": 252 preset voices, 4 preset
  drum voices and 128 preset performances; 126 internal voices, 2 internal
  drum voices, 64 internal performances and 16 multis.
* E2, "Program bank change": the ``Bn 00 xx 20 xx`` values for every voice,
  performance and multi bank.

Each 64-slot memory bank therefore holds 63 voices plus one drum voice at
memory number 63; E1's "one drum voice per bank" and the bench notes agree.
Preset banks are ROM.  They are read by selecting the bank and dumping the
edit buffer (memory type 127), never by a direct bulk request.

The SY85 profile is best effort and **unverified**.  It shares the model ID
``0x29`` but its setup bulk is ``0065SY`` rather than ``0066SY``.  Its four
internal voice banks and two internal performance banks are documented in the
*SY85 MIDI Data Format* (E3); its rhythm, sequencer and sample bulk are not
driven by this tool.  SY85 writes stay disabled.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from tg500 import dumps, messages

__all__ = [
    "EDIT_BUFFER_MT",
    "SY85",
    "TG500",
    "Bank",
    "Kind",
    "Profile",
    "ReadStrategy",
    "Selection",
    "SlotRef",
    "bank",
    "banks",
    "detect_profile",
    "iter_slots",
    "read_strategy",
    "selection",
    "slot",
]

# --- kinds ------------------------------------------------------------------


class Kind:
    VOICE = "voice"
    DRUM = "drum"
    PERFORMANCE = "performance"
    MULTI = "multi"
    SETUP = "setup"


# --- dataclasses ------------------------------------------------------------


@dataclass(frozen=True)
class Bank:
    key: str
    label: str
    kind: str
    count: int
    memory_type: int | None
    first: int
    format: str
    writable: bool
    rom: bool
    direct_read: bool
    drum_slot: int | None
    note: str = ""
    present: bool = True


@dataclass(frozen=True)
class SlotRef:
    bank_key: str
    index: int

    @property
    def label(self) -> str:
        return f"{_BANK_LABELS.get(self.bank_key, self.bank_key)} {self.index:03d}"


@dataclass(frozen=True)
class Profile:
    name: str
    model_id: int
    setup_format: str
    banks: tuple[Bank, ...]
    verified: bool
    writes_allowed: bool
    note: str = ""


@dataclass(frozen=True)
class Selection:
    cc0: int | None
    cc32: int | None
    program: int | None

    def messages(self, channel: int = 0) -> list[tuple[int, ...]]:
        if self.cc0 is None or self.cc32 is None or self.program is None:
            raise ValueError("selection is not documented for this bank")
        if not 0 <= channel <= 15:
            raise ValueError(f"channel must be 0..15, got {channel}")
        return [
            (0xB0 | channel, 0, self.cc0),
            (0xB0 | channel, 32, self.cc32),
            (0xC0 | channel, self.program),
        ]


@dataclass(frozen=True)
class ReadStrategy:
    """How one bank is read; ROM banks need a select and the edit buffer."""

    mode: str
    memory_type: int | None

    def __str__(self) -> str:
        return self.mode


EDIT_BUFFER_MT = 127


# --- bank select (E2, "Program bank change") --------------------------------
#
# ``Bn 00 xx 20 xx`` values as printed in E2.  A bank absent from this table
# refuses selection instead of guessing a value.

_BANK_SELECT: dict[str, tuple[int, int]] = {
    "int1-voices": (0, 0),
    "int2-voices": (0, 3),
    "pre1-voices": (0, 2),
    "pre2-voices": (0, 5),
    "pre3-voices": (0, 8),
    "pre4-voices": (0, 11),
    "card1-voices": (0, 1),
    "card2-voices": (0, 4),
    "card3-voices": (0, 7),
    "card4-voices": (0, 10),
    "int1-performances": (0, 64),
    "pre1-performances": (0, 66),
    "pre2-performances": (0, 69),
    "card1-performances": (0, 65),
    "card2-performances": (0, 68),
    # E2 prints "Internal1 Multi 00,16"; 16 is decimal.
    "multi": (0, 16),
}

_SY85_BANK_SELECT: dict[str, tuple[int, int]] = {
    "int1-voices": (0, 0),
    "int2-voices": (0, 3),
    "int3-voices": (0, 6),
    "int4-voices": (0, 9),
    "int1-performances": (0, 64),
    "int2-performances": (0, 67),
}


# --- labels -----------------------------------------------------------------

_BANK_LABELS: dict[str, str] = {}


def _bank(  # noqa: PLR0913, PLR0917
    key: str,
    label: str,
    kind: str,
    count: int,
    memory_type: int | None,
    fmt: str,
    *,
    writable: bool,
    rom: bool = False,
    direct_read: bool = True,
    drum_slot: int | None = None,
    first: int = 0,
    note: str = "",
    present: bool = True,
) -> Bank:
    bank = Bank(
        key=key,
        label=label,
        kind=kind,
        count=count,
        memory_type=memory_type,
        first=first,
        format=fmt,
        writable=writable,
        rom=rom,
        direct_read=direct_read,
        drum_slot=drum_slot,
        note=note,
        present=present,
    )
    _BANK_LABELS[key] = label
    return bank


# --- TG500 banks ------------------------------------------------------------

_VOICE_NOTE = "63 voices 000-062; 063 is the drum voice"
_ROM_NOTE = "ROM; select the bank and dump edit buffer 127"
_CARD_NOTE = "documented; no card probed in v1"

_TG: list[Bank] = []

for _i, _mt in ((1, 0), (2, 3)):
    _TG.append(
        _bank(
            f"int{_i}-voices",
            f"Int{_i} voices",
            Kind.VOICE,
            63,
            _mt,
            dumps.FMT_VOICE,
            writable=True,
            note=_VOICE_NOTE,
        )
    )
    _TG.append(
        _bank(
            f"int{_i}-drum",
            f"Int{_i} drum",
            Kind.DRUM,
            1,
            _mt,
            dumps.FMT_DRUM,
            writable=True,
            drum_slot=63,
            first=63,
        )
    )

for _i in range(1, 5):
    _TG.append(
        _bank(
            f"pre{_i}-voices",
            f"Pre{_i} voices",
            Kind.VOICE,
            63,
            None,
            dumps.FMT_VOICE,
            writable=False,
            rom=True,
            direct_read=False,
            note=_ROM_NOTE,
        )
    )
    _TG.append(
        _bank(
            f"pre{_i}-drum",
            f"Pre{_i} drum",
            Kind.DRUM,
            1,
            None,
            dumps.FMT_DRUM,
            writable=False,
            rom=True,
            direct_read=False,
            drum_slot=63,
            first=63,
            note=_ROM_NOTE,
        )
    )

_TG.append(
    _bank(
        "int1-performances",
        "Int1 performances",
        Kind.PERFORMANCE,
        64,
        0,
        dumps.FMT_PERF,
        writable=True,
    )
)
for _i in (1, 2):
    _TG.append(
        _bank(
            f"pre{_i}-performances",
            f"Pre{_i} performances",
            Kind.PERFORMANCE,
            64,
            None,
            dumps.FMT_PERF,
            writable=False,
            rom=True,
            direct_read=False,
            note=_ROM_NOTE,
        )
    )

_TG.append(_bank("multi", "Multi", Kind.MULTI, 16, 0, dumps.FMT_MULTI, writable=True))
_TG.append(_bank("setup", "Setup", Kind.SETUP, 1, 0, dumps.FMT_SETUP, writable=True))

for _i in range(1, 5):
    _TG.append(
        _bank(
            f"card{_i}-voices",
            f"Card{_i} voices",
            Kind.VOICE,
            63,
            None,
            dumps.FMT_VOICE,
            writable=False,
            direct_read=False,
            note=_CARD_NOTE,
            present=False,
        )
    )
for _i in (1, 2):
    _TG.append(
        _bank(
            f"card{_i}-performances",
            f"Card{_i} performances",
            Kind.PERFORMANCE,
            64,
            None,
            dumps.FMT_PERF,
            writable=False,
            direct_read=False,
            note=_CARD_NOTE,
            present=False,
        )
    )

TG500 = Profile(
    name="tg500",
    model_id=0x29,
    setup_format=dumps.FMT_SETUP,
    banks=tuple(_TG),
    verified=True,
    writes_allowed=True,
    note="verified target",
)

# --- SY85 banks -------------------------------------------------------------

_SY: list[Bank] = []

for _i, _mt in ((1, 0), (2, 3), (3, 6), (4, 9)):
    _SY.append(
        _bank(
            f"int{_i}-voices",
            f"Int{_i} voices",
            Kind.VOICE,
            64,
            _mt,
            dumps.FMT_VOICE,
            writable=False,
            note="read-only profile; 64 voices per bank; writes disabled",
        )
    )

for _i, _mt in ((1, 0), (2, 3), (3, 6), (4, 9)):
    _SY.append(
        _bank(
            f"int{_i}-drum",
            f"Int{_i} drum",
            Kind.DRUM,
            1,
            _mt,
            dumps.FMT_DRUM,
            writable=False,
            drum_slot=63,
            first=63,
            note="read-only profile; writes disabled",
        )
    )

for _i, _mt in ((1, 0), (2, 3)):
    _SY.append(
        _bank(
            f"int{_i}-performances",
            f"Int{_i} performances",
            Kind.PERFORMANCE,
            64,
            _mt,
            dumps.FMT_PERF,
            writable=False,
            note="read-only profile; writes disabled",
        )
    )

# The SY85 stores one multi per song; E3 documents 10 songs.
_SY.append(
    _bank(
        "multi",
        "Multi",
        Kind.MULTI,
        10,
        0,
        dumps.FMT_MULTI,
        writable=False,
        note="read-only profile; one multi per song (10 songs)",
    )
)
_SY.append(
    _bank(
        "setup",
        "Setup",
        Kind.SETUP,
        1,
        0,
        dumps.FMT_SY85_SETUP,
        writable=False,
        note="read-only profile; rhythm/seq/sample bulk undriven",
    )
)

SY85 = Profile(
    name="sy85",
    model_id=0x29,
    setup_format=dumps.FMT_SY85_SETUP,
    banks=tuple(_SY),
    verified=False,
    writes_allowed=False,
    note="best-effort, unverified; rhythm/seq/sample bulk undriven",
)

# --- public helpers ---------------------------------------------------------


def detect_profile(frame: bytes) -> Profile | None:
    """Return the profile whose setup bulk format is in *frame*.

    A parsed bulk dump is authoritative.  A raw or truncated frame is still
    inspected for the eight-character format so a partial read can select the
    right profile; anything else returns ``None`` rather than guessing.
    """
    try:
        record = dumps.parse_dump(frame)
    except ValueError:
        record = None
    if record is not None:
        if record.fmt == dumps.FMT_SETUP:
            return TG500
        if record.fmt == dumps.FMT_SY85_SETUP:
            return SY85
    try:
        message = messages.parse(frame)
    except ValueError:
        message = None
    if message is not None:
        # A well-formed bulk *request* also carries the format name; only a
        # dump (or an unparseable partial frame below) proves a profile.
        return None
    if dumps.FMT_SETUP.encode() in frame:
        return TG500
    if dumps.FMT_SY85_SETUP.encode() in frame:
        return SY85
    return None


def bank(profile: Profile, key: str) -> Bank:
    for candidate in profile.banks:
        if candidate.key == key:
            return candidate
    raise KeyError(f"no bank {key!r} in profile {profile.name!r}")


def banks(profile: Profile, kind: str | None = None) -> tuple[Bank, ...]:
    if kind is None:
        return profile.banks
    return tuple(candidate for candidate in profile.banks if candidate.kind == kind)


def slot(profile: Profile, key: str, index: int) -> SlotRef:
    candidate = bank(profile, key)
    if not candidate.present:
        raise ValueError(f"{candidate.label} is not present")
    if not 0 <= index < candidate.count:
        raise ValueError(
            f"{candidate.label} has {candidate.count} slots, "
            f"so {index} is outside 0..{candidate.count - 1}"
        )
    return SlotRef(bank_key=key, index=index)


def iter_slots(profile: Profile, key: str) -> Iterator[SlotRef]:
    candidate = bank(profile, key)
    if not candidate.present:
        return
    for index in range(candidate.count):
        yield SlotRef(bank_key=key, index=index)


def _select_table(profile: Profile) -> dict[str, tuple[int, int]]:
    return _SY85_BANK_SELECT if profile is SY85 else _BANK_SELECT


def selection(profile: Profile, bank_key: str, index: int) -> Selection:
    """Return the bank-select and program-change values for one slot.

    A drum voice lives at memory number 63 of its sibling voice bank, so its
    selection is the voice bank's bank-select plus program change 63.  Setup
    and other non-selectable banks refuse rather than invent a value.
    """
    candidate = bank(profile, bank_key)
    if not 0 <= index < candidate.count:
        raise ValueError(
            f"{candidate.label} has {candidate.count} slots, "
            f"so {index} is outside 0..{candidate.count - 1}"
        )
    table = _select_table(profile)
    key = bank_key
    program = index
    if profile in (TG500, SY85) and bank_key.endswith("-drum"):
        key = bank_key.removesuffix("-drum") + "-voices"
        program = 63
    if key not in table:
        raise ValueError(f"no documented bank-select value for {bank_key!r}")
    cc0, cc32 = table[key]
    return Selection(cc0=cc0, cc32=cc32, program=program)


def read_strategy(bank_obj: Bank) -> ReadStrategy:
    if bank_obj.rom:
        return ReadStrategy("select-then-edit-buffer", EDIT_BUFFER_MT)
    if bank_obj.direct_read:
        return ReadStrategy("direct", bank_obj.memory_type)
    return ReadStrategy("unknown", None)
