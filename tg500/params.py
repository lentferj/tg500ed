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

"""Parameter tables from Yamaha's TG500 MIDI Data Format (1992).

The citation for every row here is Yamaha's *TG500 MIDI Data Format* (1992),
§(5), §(6) and §(7).  The rows are **data, not interpretation**: each
:class:`Param` is one line of the manual's appended Table 1, keeping the
manual's own parameter name, bulk number, parameter number, data range,
display range and bit field.  Nothing in this module encodes a value, decodes
a value or binds a record offset: those are later cards.  If the manual prints
no value, the row says so (``reserved`` or ``unknown``) rather than guessing
one.

The three tables in this card are:

* ``SETUP`` from §(5), *MIDI Parameter Change table ( Setup )*, group 4,
  sub-group 0, bulk numbers 0..31.
* ``PCTABLE`` from §(6), *MIDI Parameter Change table ( Program Change
  Table )*, group 7, sub-groups 0..63 (one per program number), parameters 0
  and 1.
* ``SWITCH`` from §(7), *MIDI Parameter Change table ( Switch Remote )*,
  group 8, sub-group 0, parameters 0..11.  The frame is byte-identical to a
  parameter change and is built by :func:`tg500.messages.switch_remote`.

The SY85 *MIDI Data Format* (E3) prints the same setup table but names the
SYSTEM bulk format ``0065SY`` where the TG500 uses ``0066SY``, and numbers the
program-change and switch-remote groups 5 and 6 instead of 7 and 8.  This card
records the difference only; no SY85-specific rows are added here.  The
profile card owns that variant.

The rows are transcribed under the project rule that Yamaha content is cited,
not redistributed: parameter names and panel labels are short factual protocol
fragments, not voice, wave or preset names.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from functools import partial

__all__ = [
    "ASCII",
    "G_DRUM",
    "G_MULTI",
    "G_PCTABLE",
    "G_PERF",
    "G_SETUP",
    "G_SWITCH",
    "G_VOICE",
    "OFFSET32",
    "OFFSET64",
    "OFFSET128",
    "PCTABLE",
    "RAW",
    "RESERVED",
    "SETUP",
    "SIGNMAG",
    "SWITCH",
    "TABLES",
    "TWOS7",
    "TWOS8X2",
    "UNKNOWN",
    "Encoding",
    "Param",
    "ParamTable",
]

# --- parameter groups (E2 §3.1.1, Table 1) ----------------------------------

#: Multi data; E2 sub-group 0 is common data, 1..16 the instrument parts.
G_MULTI = 0
#: Performance data; E2 sub-group 0 is common data, 1..4 the layers.
G_PERF = 1
#: Normal voice data; E2 sub-group 0 only.
G_VOICE = 2
#: Drum voice data; E2 sub-groups 36..84 are the key numbers.
G_DRUM = 3
#: Setup data; E2 sub-group 0 only.
G_SETUP = 4
#: Program change table; E2 sub-groups 0..63 are the program numbers.
G_PCTABLE = 7
#: Switch remote; E2 sub-group 0 only.
G_SWITCH = 8


class Encoding(StrEnum):
    """The value schemes named by the protocol tables.

    These are *names*, not implementations.  The encode/decode primitives
    arrive in a later card, and a scheme is selected by the row's
    :attr:`Param.encoding`, never guessed from the parameter's name.
    """

    #: Stored as ``value + 64`` in one seven-bit byte.
    OFFSET64 = "offset64"
    #: Stored as a two-byte offset-128 value.
    OFFSET128 = "offset128"
    #: Stored as a two-byte offset-32 pan value.
    OFFSET32 = "offset32"
    #: Signed value in one seven-bit two's-complement byte.
    TWOS7 = "twos7"
    #: Signed value in two eight-bit two's-complement bytes.
    TWOS8X2 = "twos8x2"
    #: Sign-magnitude field (nibble or five-bit).
    SIGNMAG = "signmag"
    #: Plain unsigned value with no offset.
    RAW = "raw"
    #: Seven-bit ASCII text.
    ASCII = "ascii"
    #: A row the manual marks reserved; it carries no value.
    RESERVED = "reserved"
    #: A row the manual leaves unclear or out of order; never guessed.
    UNKNOWN = "unknown"


#: Short aliases for the table rows below and for later cards.
OFFSET64 = Encoding.OFFSET64
OFFSET128 = Encoding.OFFSET128
OFFSET32 = Encoding.OFFSET32
TWOS7 = Encoding.TWOS7
TWOS8X2 = Encoding.TWOS8X2
SIGNMAG = Encoding.SIGNMAG
RAW = Encoding.RAW
ASCII = Encoding.ASCII
RESERVED = Encoding.RESERVED
UNKNOWN = Encoding.UNKNOWN


@dataclass(frozen=True)
class Param:
    """One row of one of the manual's parameter tables.

    The fields are the manual's columns plus the group/sub-group address:

    ``name``
        The manual's parameter name verbatim, including its spelling.
    ``group``, ``subgroup``
        The parameter-change group and sub-group.
    ``bulk``
        The manual's bulk number (an offset inside the bulk record), or
        ``None`` where the table prints no bulk column.  Reserved rows keep
        their bulk number so the record layout stays complete.
    ``param``
        The parameter-change parameter number, or ``None`` for a reserved row
        where the manual prints only a dash.
    ``bits``, ``shift``
        The width of the wire field and the index of its least significant
        bit.  Every row in these three tables is a whole seven-bit data byte,
        so ``bits`` is 7 and ``shift`` is 0; reserved rows have no field.
        Multi, performance and voice tables will use smaller packed fields.
    ``data_min``, ``data_max``
        The raw data range on the wire.
    ``display_min``, ``display_max``
        The first and last displayed state.  Both are integers for a purely
        numeric display (``-63 .. +63``); strings carry the manual's labels
        (``"off" .. "on"``).  A mixed cell such as ``"off, 1..16, all"`` keeps
        its first and last labels.  ``None`` means the manual prints no
        display range.
    ``encoding``
        The value scheme, as a name; see :class:`Encoding`.
    ``reserved``
        True for a row the manual marks reserved.  Such a row has no
        parameter number, no bit field and no display range.
    ``unknown``
        True only for a row the manual leaves as ``???`` or prints out of
        order.  The value and shape may be unknown, but the row is still
        present rather than invented.
    ``note``
        A short factual remark, such as the manual's list of named states.
        For a switch-remote row this is the panel label from the manual's
        NOTES column (``PLAY MODE`` and so on).
    """

    name: str
    group: int
    subgroup: int
    bulk: int | None
    param: int | None
    bits: int
    shift: int
    data_min: int
    data_max: int
    display_min: int | str | None
    display_max: int | str | None
    encoding: Encoding
    reserved: bool = False
    unknown: bool = False
    note: str = ""


@dataclass(frozen=True)
class ParamTable:
    """An ordered set of :class:`Param` rows for one parameter group.

    ``rows`` is kept in the manual's order.  ``subgroup_range`` is an optional
    ``(low, high)`` span for a table whose rows apply to every sub-group in a
    range -- the program-change table's 64 program numbers are the only such
    table in this card.  The rows stay compact: the program-change table has
    two rows, not 128, and certainly not the 64 x 256 cells the manual's empty
    ``2..255`` lines would imply.  Lookups expand the range internally, so
    every ``(group, sub-group, number)`` key still resolves.

    A lookup key is always the full ``(group, subgroup, number)`` triple.
    ``by_bulk()`` indexes rows that print a bulk number; ``by_param()``
    indexes rows that print a parameter number.  Reserved rows have no
    parameter number, and switch-remote rows have no bulk number, so each
    index simply omits the rows it cannot key.

    :meth:`validate` is the data check: duplicate keys, bit fields, ranges
    and the reserved/unknown flags.  It raises :class:`ValueError`; the three
    module tables are validated at import so a transcription slip fails at
    once.
    """

    name: str
    rows: tuple[Param, ...]
    subgroup_range: tuple[int, int] | None = None

    def __iter__(self) -> Iterator[Param]:
        return iter(self.rows)

    def __len__(self) -> int:
        return len(self.rows)

    def _subgroups(self, row: Param) -> range:
        """The sub-groups one row covers."""
        if self.subgroup_range is None:
            return range(row.subgroup, row.subgroup + 1)
        low, high = self.subgroup_range
        return range(low, high + 1)

    def _index(self, field: str) -> dict[tuple[int, int, int], Param]:
        """Index one numeric column, expanding a sub-group range."""
        index: dict[tuple[int, int, int], Param] = {}
        for row in self.rows:
            value = row.bulk if field == "bulk" else row.param
            if value is None:
                continue
            for subgroup in self._subgroups(row):
                key = (row.group, subgroup, value)
                if key in index:
                    raise ValueError(f"{self.name}: duplicate {field} key {key}")
                index[key] = row
        return index

    def by_bulk(self) -> dict[tuple[int, int, int], Param]:
        """Rows keyed by ``(group, subgroup, bulk number)``."""
        return self._index("bulk")

    def by_param(self) -> dict[tuple[int, int, int], Param]:
        """Rows keyed by ``(group, subgroup, parameter number)``."""
        return self._index("param")

    def get(
        self,
        group: int,
        subgroup: int,
        *,
        bulk: int | None = None,
        param: int | None = None,
    ) -> Param:
        """Return the row at one address, looked up by bulk *or* parameter.

        Exactly one of ``bulk`` and ``param`` must be given.  A missing row
        raises :class:`KeyError`; an ambiguous call raises
        :class:`ValueError`.
        """
        if bulk is None:
            if param is None:
                raise ValueError("pass exactly one of bulk= or param=")
            key = (group, subgroup, param)
            index = self.by_param()
        else:
            if param is not None:
                raise ValueError("pass exactly one of bulk= or param=")
            key = (group, subgroup, bulk)
            index = self.by_bulk()
        try:
            return index[key]
        except KeyError:
            raise KeyError(f"{self.name}: no parameter at {key}") from None

    def validate(self) -> None:
        """Check the table's keys, bit fields, ranges and flags.

        Raises :class:`ValueError` on the first problem.  Duplicate keys are
        checked after sub-group expansion, so the compact program-change
        table is checked as if all 64 program numbers were present.
        """
        if not self.name:
            raise ValueError("parameter table has no name")
        if self.subgroup_range is not None:
            low, high = self.subgroup_range
            if not 0 <= low <= high <= 0x7F:
                raise ValueError(
                    f"{self.name}: bad subgroup range {self.subgroup_range}"
                )
        self._index("bulk")
        self._index("param")
        for row in self.rows:
            _validate_row(self, row)


def _validate_row(table: ParamTable, row: Param) -> None:
    """Check one row against the table's shape rules."""
    where = f"{table.name}: {row.name!r}"
    _validate_address(table, row, where)
    if row.reserved:
        _validate_reserved(row, where)
        return
    _validate_flags(row, where)
    if not row.unknown:
        _validate_known_shape(row, where)
    _validate_ranges(row, where)


def _validate_address(table: ParamTable, row: Param, where: str) -> None:
    """Check the row's name, group, sub-group and numeric addresses."""
    if not row.name:
        raise ValueError(f"{where}: empty name")
    if not 0 <= row.group <= 0x0F:
        raise ValueError(f"{where}: group must be 0..15, got {row.group}")
    if not 0 <= row.subgroup <= 0x7F:
        raise ValueError(f"{where}: subgroup must be 0..127, got {row.subgroup}")
    if table.subgroup_range is not None:
        low, high = table.subgroup_range
        if not low <= row.subgroup <= high:
            raise ValueError(
                f"{where}: subgroup {row.subgroup} is outside {low}..{high}"
            )
    if row.bulk is not None and not 0 <= row.bulk <= 0x3FFF:
        raise ValueError(f"{where}: bulk number out of range: {row.bulk}")
    if row.param is not None and not 0 <= row.param <= 0x3FFF:
        raise ValueError(f"{where}: parameter number out of range: {row.param}")


def _validate_reserved(row: Param, where: str) -> None:
    """A reserved row is a bulk slot with no parameter, bits or display."""
    if row.unknown:
        raise ValueError(f"{where}: a row cannot be reserved and unknown")
    if row.encoding is not RESERVED:
        raise ValueError(f"{where}: a reserved row must use RESERVED")
    if row.param is not None:
        raise ValueError(f"{where}: a reserved row has no parameter number")
    if row.bits != 0 or row.shift != 0:
        raise ValueError(f"{where}: a reserved row has no bit field")
    if row.data_min != 0 or row.data_max != 0:
        raise ValueError(f"{where}: a reserved row has no data range")
    if row.display_min is not None or row.display_max is not None:
        raise ValueError(f"{where}: a reserved row has no display range")


def _validate_flags(row: Param, where: str) -> None:
    """Check that reserved and unknown agree with the encoding."""
    if row.encoding is RESERVED:
        raise ValueError(f"{where}: RESERVED needs reserved=True")
    if row.unknown:
        if row.encoding is not UNKNOWN:
            raise ValueError(f"{where}: an unknown row must use UNKNOWN")
    elif row.encoding is UNKNOWN:
        raise ValueError(f"{where}: UNKNOWN needs unknown=True")


def _validate_known_shape(row: Param, where: str) -> None:
    """Check a known row's parameter number and bit field."""
    if row.param is None:
        raise ValueError(f"{where}: a known row needs a parameter number")
    if row.bits < 1:
        raise ValueError(f"{where}: a known row needs at least one bit")
    if row.bits > 14:
        raise ValueError(f"{where}: bit width must be 1..14, got {row.bits}")
    if row.shift < 0:
        raise ValueError(f"{where}: bit shift must not be negative")
    if row.bits > 7:
        if row.shift != 0:
            raise ValueError(f"{where}: a multi-byte field must start at bit 0")
    elif row.shift + row.bits > 7:
        raise ValueError(f"{where}: bit field {row.shift}+{row.bits} exceeds a byte")
    if row.data_max >= 1 << row.bits:
        raise ValueError(
            f"{where}: data maximum {row.data_max} does not fit {row.bits} bits"
        )


def _validate_ranges(row: Param, where: str) -> None:
    """Check that the raw and numeric display ranges run low to high."""
    if row.data_min < 0:
        raise ValueError(f"{where}: data minimum must not be negative")
    if row.data_max < row.data_min:
        raise ValueError(
            f"{where}: data range {row.data_min}..{row.data_max} is reversed"
        )
    if (
        isinstance(row.display_min, int)
        and isinstance(row.display_max, int)
        and row.display_min > row.display_max
    ):
        raise ValueError(
            f"{where}: display range {row.display_min}..{row.display_max} is reversed"
        )


# --- §(5) Setup --------------------------------------------------------------

# A whole-byte SYSTEM row: group 4, sub-group 0, seven-bit data.
_system = partial(Param, group=G_SETUP, subgroup=0, bits=7, shift=0)


def _reserved(bulk: int) -> Param:
    """One reserved SYSTEM row: a bulk slot but no parameter or value."""
    return Param(
        name="reserved",
        group=G_SETUP,
        subgroup=0,
        bulk=bulk,
        param=None,
        bits=0,
        shift=0,
        data_min=0,
        data_max=0,
        display_min=None,
        display_max=None,
        encoding=RESERVED,
        reserved=True,
    )


SETUP = ParamTable(
    name="setup",
    rows=(
        _system(
            name="master note shift",
            bulk=0,
            param=0,
            data_min=1,
            data_max=127,
            display_min=-63,
            display_max=63,
            encoding=OFFSET64,
        ),
        _system(
            name="master fine tune",
            bulk=1,
            param=1,
            data_min=1,
            data_max=127,
            display_min=-63,
            display_max=63,
            encoding=OFFSET64,
        ),
        _reserved(2),
        _system(
            name="voice recieve ch",
            bulk=3,
            param=3,
            data_min=0,
            data_max=16,
            display_min=1,
            display_max="omni",
            encoding=RAW,
            note="1..16, omni; the manual spells this 'recieve'",
        ),
        _reserved(4),
        _system(
            name="device number",
            bulk=5,
            param=5,
            data_min=0,
            data_max=17,
            display_min="off",
            display_max="all",
            encoding=RAW,
            note="off, 1..16, all",
        ),
        _system(
            name="bulk protect switch",
            bulk=6,
            param=6,
            data_min=0,
            data_max=1,
            display_min="off",
            display_max="on",
            encoding=RAW,
        ),
        _system(
            name="program change switch",
            bulk=7,
            param=7,
            data_min=0,
            data_max=3,
            display_min="off",
            display_max="tbl",
            encoding=RAW,
            note="off, nrm, dr, tbl",
        ),
        _system(
            name="volume control device number",
            bulk=8,
            param=8,
            data_min=0,
            data_max=119,
            display_min=0,
            display_max=119,
            encoding=RAW,
        ),
        _system(
            name="controller reset",
            bulk=9,
            param=9,
            data_min=0,
            data_max=1,
            display_min="off",
            display_max="on",
            encoding=RAW,
        ),
        _system(
            name="card 1 bank",
            bulk=10,
            param=10,
            data_min=0,
            data_max=1,
            display_min="bank1",
            display_max="bank2",
            encoding=RAW,
        ),
        _system(
            name="card 2 bank",
            bulk=11,
            param=11,
            data_min=0,
            data_max=1,
            display_min="bank1",
            display_max="bank2",
            encoding=RAW,
        ),
        _system(
            name="effect switch",
            bulk=12,
            param=12,
            data_min=0,
            data_max=1,
            display_min="off",
            display_max="on",
            encoding=RAW,
        ),
        _reserved(13),
        _system(
            name="poly after touch switch",
            bulk=14,
            param=14,
            data_min=0,
            data_max=1,
            display_min="off",
            display_max="on",
            encoding=RAW,
        ),
        _system(
            name="control change switch",
            bulk=15,
            param=15,
            data_min=0,
            data_max=1,
            display_min="off",
            display_max="on",
            encoding=RAW,
        ),
        _system(
            name="output select",
            bulk=16,
            param=16,
            data_min=0,
            data_max=1,
            display_min="norm",
            display_max="indiv",
            encoding=RAW,
        ),
        _system(
            name="MC1 device number",
            bulk=17,
            param=17,
            data_min=0,
            data_max=121,
            display_min=0,
            display_max="at",
            encoding=RAW,
            note="0..120, at",
        ),
        _system(
            name="MC2 device number",
            bulk=18,
            param=18,
            data_min=0,
            data_max=121,
            display_min=0,
            display_max="at",
            encoding=RAW,
            note="0..120, at",
        ),
        _system(
            name="MC3 device number",
            bulk=19,
            param=19,
            data_min=0,
            data_max=121,
            display_min=0,
            display_max="at",
            encoding=RAW,
            note="0..120, at",
        ),
        _system(
            name="MC4 device number",
            bulk=20,
            param=20,
            data_min=0,
            data_max=121,
            display_min=0,
            display_max="at",
            encoding=RAW,
            note="0..120, at",
        ),
        _reserved(21),
        _reserved(22),
        _reserved(23),
        _reserved(24),
        _reserved(25),
        _reserved(26),
        _reserved(27),
        _reserved(28),
        _reserved(29),
        _reserved(30),
        _reserved(31),
    ),
)

# --- §(6) Program Change Table ----------------------------------------------

# E2 prints parameters 2..3, 4..5, ... 254..255 with no names or values.  They
# are empty slots, not rows: materialising 64 x 256 cells would be 16384
# records, almost all blank.  The two real rows apply to every program number
# 0..63 through ``subgroup_range``; the indexes expand that range on demand.
_pc = partial(Param, group=G_PCTABLE, subgroup=0, bits=7, shift=0)

PCTABLE = ParamTable(
    name="pctable",
    rows=(
        _pc(
            name="bank(20)",
            bulk=0,
            param=0,
            data_min=0,
            data_max=127,
            display_min=0,
            display_max=127,
            encoding=RAW,
            note="bank select",
        ),
        _pc(
            name="program number",
            bulk=1,
            param=1,
            data_min=0,
            data_max=63,
            display_min=0,
            display_max=63,
            encoding=RAW,
            note="E2 prints only '63' in the DISP column",
        ),
    ),
    subgroup_range=(0, 63),
)

# --- §(7) Switch Remote ------------------------------------------------------

# The frame is ``F0 43 10 29 08 00 00 switch 00 value F7``: a parameter change
# to group 8, sub-group 0, with the switch number as the parameter and off
# (0x00..0x3F) or on (0x40..0x7F) as the value.  ``messages.switch_remote``
# builds it, so this table only names the switches.
_switch = partial(
    Param,
    group=G_SWITCH,
    subgroup=0,
    bulk=None,
    bits=7,
    shift=0,
    data_min=0,
    data_max=0x7F,
    display_min="off",
    display_max="on",
    encoding=RAW,
)

SWITCH = ParamTable(
    name="switch",
    rows=(
        _switch(name="SW1", param=0, note="PLAY MODE"),
        _switch(name="SW2", param=1, note="EDIT COMPARE"),
        _switch(name="SW3", param=2, note="STORE/COPY"),
        _switch(name="SW4", param=3, note="UTILITY/SELECT"),
        _switch(name="SW5", param=4, note="<"),
        _switch(name="SW6", param=5, note=">"),
        _switch(name="SW7", param=6, note="PAGE"),
        _switch(name="SW8", param=7, note="MEMORY"),
        _switch(name="SW9", param=8, note="-1/NO"),
        _switch(name="SW10", param=9, note="+1/YES"),
        _switch(name="SW11", param=10, note="ENTER"),
        _switch(name="SW12", param=11, note="EXIT"),
    ),
)

#: Lookup by parameter-change group number.
TABLES: dict[int, ParamTable] = {
    G_SETUP: SETUP,
    G_PCTABLE: PCTABLE,
    G_SWITCH: SWITCH,
}

SETUP.validate()
PCTABLE.validate()
SWITCH.validate()
