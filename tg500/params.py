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
§(1), §(2), §(5), §(6) and §(7).  The rows are **data, not interpretation**: each
:class:`Param` is one line of the manual's appended Table 1, keeping the
manual's own parameter name, bulk number, parameter number, data range,
display range and bit field.  Nothing in this module encodes a value, decodes
a value or binds a record offset: those are later cards.  If the manual prints
no value, the row says so (``reserved`` or ``unknown``) rather than guessing
one.

The five tables in this module are:

* ``MULTI`` from §(1), *MIDI Parameter Change table ( Multi )*, group 0:
  sub-group 0 is the common block, bulk numbers 0..93; sub-groups 1..16 are
  the instrument parts, bulk numbers 94..253.  The manual prints some fields
  as bit spans (``b0,1``, ``b2,3``, ``b4..b7``) and some as two-byte bulk
  pairs (``94,95``); those are separate rows here.
* ``PERF`` from §(2), *MIDI Parameter Change table ( Performance )*, group 1:
  sub-group 0 is the common block, bulk numbers 0..83; sub-groups 1..4 are
  the layers, bulk numbers 84..255.
* ``SETUP`` from §(5), *MIDI Parameter Change table ( Setup )*, group 4,
  sub-group 0, bulk numbers 0..31.
* ``PCTABLE`` from §(6), *MIDI Parameter Change table ( Program Change
  Table )*, group 7, sub-groups 0..63 (one per program number), parameters 0
  and 1.
* ``SWITCH`` from §(7), *MIDI Parameter Change table ( Switch Remote )*,
  group 8, sub-group 0, parameters 0..11.  The frame is byte-identical to a
  parameter change and is built by :func:`tg500.messages.switch_remote`.

E2 prints ``0..???`` and ``Not in order`` for the eight effect1 and eight
effect2 parameter slots in both common blocks.  Those rows are transcribed as
explicitly **UNKNOWN**: the logical parameter numbers are kept, but the data
ranges and the bulk slots the manual omits stay empty until cards T15/T16
measure the per-type slot map.  No value is invented to fill a ``???``.

The SY85 *MIDI Data Format* (E3) prints the same Multi (group 0) and
Performance (group 1) tables, so both profiles share these rows.  E3 names the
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
from dataclasses import dataclass, replace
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
    "MULTI",
    "OFFSET32",
    "OFFSET64",
    "OFFSET128",
    "PCTABLE",
    "PERF",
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
    ``bulk_hi``
        The second byte of a two-byte bulk pair (the manual's ``84,85``), or
        ``None`` for a single-byte row.  ``bulk`` is always the first byte.
    ``param``
        The parameter-change parameter number, or ``None`` for a reserved row
        where the manual prints only a dash.
    ``bits``, ``shift``
        The width of the wire field and the index of its least significant
        bit.  A packed row uses ``shift`` to place a sub-field inside the byte
        or two-byte bulk pair; a whole-byte field is ``bits`` 7 and ``shift``
        0.  Reserved rows have no field, except a reserved bit inside a packed
        two-byte row.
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
    bulk_hi: int | None = None


@dataclass(frozen=True)
class ParamTable:
    """An ordered set of :class:`Param` rows for one parameter group.

    ``rows`` is kept in the manual's order.  ``subgroup_range`` is an optional
    ``(low, high)`` span for a table whose rows apply to every sub-group in a
    range -- the program-change table's 64 program numbers and the multi
    instrument parts and performance layers are the tables that use it.  The
    rows stay compact: the program-change table has two rows, not 128, and
    certainly not the 64 x 256 cells the manual's empty ``2..255`` lines would
    imply.  Lookups expand the range internally, so every ``(group, sub-group,
    number)`` key still resolves.

    A lookup key is always the full ``(group, subgroup, number)`` triple.
    ``by_bulk()`` and ``by_param()`` index rows that print a bulk or parameter
    number, but only while that triple is unique.  A bit-packed address (the
    multi memory bank's ``b0,1``, ``b2,3`` and ``b4..b7`` rows, for example)
    has several rows at one bulk slot; :meth:`at_bulk` returns the whole
    packed set in shift order.  Reserved rows have no parameter number, and
    switch-remote rows have no bulk number, so each index omits the rows it
    cannot key.

    :meth:`validate` is the data check: duplicate keys, bit fields, ranges
    and the reserved/unknown flags.  It raises :class:`ValueError`; every
    module table is validated at import so a transcription slip fails at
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

    def _rows_at(
        self, field: str, group: int, subgroup: int, value: int
    ) -> tuple[Param, ...]:
        """Every row at one address, in shift order."""
        rows: list[Param] = []
        for row in self.rows:
            if row.group != group or subgroup not in self._subgroups(row):
                continue
            if (row.bulk if field == "bulk" else row.param) == value:
                rows.append(row)
        return tuple(sorted(rows, key=lambda row: row.shift))

    def at_bulk(self, group: int, subgroup: int, bulk: int) -> tuple[Param, ...]:
        """Every row at one bulk slot, in shift order.

        A two-byte row is found at its first byte; ``bulk_hi`` names the
        second byte of the pair.  A slot with no row gives an empty tuple.
        """
        return self._rows_at("bulk", group, subgroup, bulk)

    def _index(self, field: str) -> dict[tuple[int, int, int], Param]:
        """Index one numeric column where the key is unique."""
        index: dict[tuple[int, int, int], Param] = {}
        for row in self.rows:
            value = row.bulk if field == "bulk" else row.param
            if value is None:
                continue
            for subgroup in self._subgroups(row):
                key = (row.group, subgroup, value)
                if key in index:
                    raise ValueError(f"{self.name}: ambiguous {field} key {key}")
                index[key] = row
        return index

    def _check_duplicates(self, field: str) -> None:
        """Reject two rows with the same address and bit shift.

        Packed rows deliberately share an address, so the shift is part of
        the duplicate key; two rows at the same address and shift would write
        the same bits.  The name is deliberately *not* part of the key: a
        renamed duplicate still writes the same bits.
        """
        seen: set[tuple[int, int, int, int]] = set()
        for row in self.rows:
            value = row.bulk if field == "bulk" else row.param
            if value is None:
                continue
            for subgroup in self._subgroups(row):
                key = (row.group, subgroup, value, row.shift)
                if key in seen:
                    raise ValueError(f"{self.name}: duplicate {field} key {key[:3]}")
                seen.add(key)

    def by_bulk(self) -> dict[tuple[int, int, int], Param]:
        """Rows keyed by ``(group, subgroup, bulk number)``.

        A table with a packed bulk slot is ambiguous here; use
        :meth:`at_bulk` for those slots.
        """
        return self._index("bulk")

    def by_param(self) -> dict[tuple[int, int, int], Param]:
        """Rows keyed by ``(group, subgroup, parameter number)``.

        A packed parameter number is ambiguous here; use :meth:`at_bulk`
        with the row's bulk slot for those rows.
        """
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
            field, value = "param", param
        else:
            if param is not None:
                raise ValueError("pass exactly one of bulk= or param=")
            field, value = "bulk", bulk
        rows = self._rows_at(field, group, subgroup, value)
        if not rows:
            key = (group, subgroup, value)
            raise KeyError(f"{self.name}: no parameter at {key}")
        if len(rows) > 1:
            raise ValueError(f"{self.name}: {field} {value} is packed; use at_bulk()")
        return rows[0]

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
        self._check_duplicates("bulk")
        self._check_duplicates("param")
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
    _validate_bulk_pair(row, where)
    if row.param is not None and not 0 <= row.param <= 0x3FFF:
        raise ValueError(f"{where}: parameter number out of range: {row.param}")


def _validate_bulk_pair(row: Param, where: str) -> None:
    """Check that bulk_hi is the second byte of the row's bulk pair."""
    if row.bulk_hi is None:
        return
    if row.bulk is None:
        raise ValueError(f"{where}: bulk_hi needs a bulk number")
    if not 0 <= row.bulk_hi <= 0x3FFF:
        raise ValueError(f"{where}: bulk_hi out of range: {row.bulk_hi}")
    if row.bulk_hi != row.bulk + 1:
        raise ValueError(f"{where}: bulk_hi {row.bulk_hi} is not bulk+1 ({row.bulk})")


def _validate_reserved(row: Param, where: str) -> None:
    """A reserved row is a slot with no parameter, data or display.

    A single-byte reserved row has no bit field at all.  A reserved bit
    inside a packed two-byte row still records its ``shift`` and ``bits`` so
    the layout is explicit.
    """
    if row.unknown:
        raise ValueError(f"{where}: a row cannot be reserved and unknown")
    if row.encoding is not RESERVED:
        raise ValueError(f"{where}: a reserved row must use RESERVED")
    if row.param is not None:
        raise ValueError(f"{where}: a reserved row has no parameter number")
    if row.bulk_hi is None:
        if row.bits != 0 or row.shift != 0:
            raise ValueError(f"{where}: a single-byte reserved row has no field")
    else:
        if row.bits < 0 or row.shift < 0:
            raise ValueError(f"{where}: a reserved bit field is negative")
        if row.shift + row.bits > 14:
            raise ValueError(
                f"{where}: reserved field {row.shift}+{row.bits} exceeds 14 bits"
            )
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
    if row.bits > 7 and row.shift != 0:
        raise ValueError(f"{where}: a multi-byte field must start at bit 0")
    limit = 14 if row.bulk_hi is not None else 7
    if row.shift + row.bits > limit:
        raise ValueError(
            f"{where}: bit field {row.shift}+{row.bits} exceeds {limit} bits"
        )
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

# --- §(1) Multi --------------------------------------------------------------

_mcommon = partial(Param, group=G_MULTI, subgroup=0, bits=7, shift=0)
_minst = partial(Param, group=G_MULTI, subgroup=1, bits=7, shift=0)


def _reserved_row(
    group: int,
    subgroup: int,
    bulk: int,
    *,
    bulk_hi: int | None = None,
    field: tuple[int, int] | None = None,
) -> Param:
    """One reserved row, optionally a packed bit inside a two-byte pair.

    ``field`` is ``(bits, shift)`` for a reserved bit inside a packed pair.
    """
    bits, shift = field if field is not None else (0, 0)
    return Param(
        name="reserved",
        group=group,
        subgroup=subgroup,
        bulk=bulk,
        bulk_hi=bulk_hi,
        param=None,
        bits=bits,
        shift=shift,
        data_min=0,
        data_max=0,
        display_min=None,
        display_max=None,
        encoding=RESERVED,
        reserved=True,
    )


def _reserved_span(
    group: int, subgroup: int, start: int, stop: int
) -> tuple[Param, ...]:
    """Reserved single-byte rows for the half-open bulk span ``start:stop``."""
    return tuple(_reserved_row(group, subgroup, bulk) for bulk in range(start, stop))


def _unknown_effect(group: int, name: str, param: int, bulk: int | None) -> Param:
    """One effect parameter slot the manual prints as ``???``."""
    return Param(
        name=name,
        group=group,
        subgroup=0,
        bulk=bulk,
        param=param,
        bits=0,
        shift=0,
        data_min=0,
        data_max=0,
        display_min=None,
        display_max=None,
        encoding=UNKNOWN,
        unknown=True,
        note="E2 prints 0..??? and Not in order",
    )


def _multi_common_rows() -> tuple[Param, ...]:
    """E2 §(1) MULTI PARAMETERS, common block (s=0, bulk 0..93)."""
    return (
        _reserved_row(G_MULTI, 0, 0),
        _mcommon(
            name="effect mode",
            bulk=1,
            param=1,
            data_min=0,
            data_max=2,
            display_min="off",
            display_max="para",
            encoding=RAW,
            note="off, seri, para",
        ),
        _mcommon(
            name="effect1 type",
            bulk=2,
            param=2,
            data_min=0,
            data_max=90,
            display_min=0,
            display_max=90,
            encoding=RAW,
        ),
        _mcommon(
            name="effect2 type",
            bulk=3,
            param=3,
            data_min=0,
            data_max=90,
            display_min=0,
            display_max=90,
            encoding=RAW,
        ),
        _mcommon(
            name="effect control1 parameter",
            bulk=4,
            param=4,
            data_min=0,
            data_max=31,
            display_min="off",
            display_max="Ef_Ins2b",
            encoding=RAW,
            note="off..Ef_Ins2b",
        ),
        _mcommon(
            name="effect control1 add controller",
            bulk=5,
            param=5,
            data_min=0,
            data_max=124,
            display_min=0,
            display_max=124,
            encoding=RAW,
        ),
        _mcommon(
            name="effect control2 parameter",
            bulk=6,
            param=6,
            data_min=0,
            data_max=31,
            display_min="off",
            display_max="Ef_Ins2b",
            encoding=RAW,
            note="off..Ef_Ins2b",
        ),
        _mcommon(
            name="effect control2 add controller",
            bulk=7,
            param=7,
            data_min=0,
            data_max=124,
            display_min=0,
            display_max=124,
            encoding=RAW,
        ),
        _mcommon(
            name="effect control2 min limit",
            bulk=8,
            param=8,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _mcommon(
            name="effect control2 max limit",
            bulk=9,
            param=9,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _unknown_effect(G_MULTI, "effect1 parameter1", 10, 10),
        _unknown_effect(G_MULTI, "effect1 parameter2", 11, None),
        _unknown_effect(G_MULTI, "effect1 parameter3", 12, None),
        _unknown_effect(G_MULTI, "effect1 parameter4", 13, None),
        _unknown_effect(G_MULTI, "effect1 parameter5", 14, None),
        _unknown_effect(G_MULTI, "effect1 parameter6", 15, None),
        _unknown_effect(G_MULTI, "effect1 parameter7", 16, None),
        _unknown_effect(G_MULTI, "effect1 parameter8", 17, 33),
        _mcommon(
            name="effect1 level-a",
            bulk=34,
            param=18,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _mcommon(
            name="effect1 level-b",
            bulk=35,
            param=19,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _unknown_effect(G_MULTI, "effect2 parameter1", 20, 36),
        _unknown_effect(G_MULTI, "effect2 parameter2", 21, None),
        _unknown_effect(G_MULTI, "effect2 parameter3", 22, None),
        _unknown_effect(G_MULTI, "effect2 parameter4", 23, None),
        _unknown_effect(G_MULTI, "effect2 parameter5", 24, None),
        _unknown_effect(G_MULTI, "effect2 parameter6", 25, None),
        _unknown_effect(G_MULTI, "effect2 parameter7", 26, None),
        _unknown_effect(G_MULTI, "effect2 parameter8", 27, 59),
        _mcommon(
            name="effect2 level-a",
            bulk=60,
            param=28,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _mcommon(
            name="effect2 level-b",
            bulk=61,
            param=29,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _mcommon(
            name="effect mix level",
            bulk=62,
            param=30,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _mcommon(
            name="effect balance out1",
            bulk=63,
            param=31,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _mcommon(
            name="effect balance out2",
            bulk=64,
            param=32,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _mcommon(
            name="effect control1 min limit",
            bulk=65,
            param=33,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _mcommon(
            name="effect control1 max limit",
            bulk=66,
            param=34,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _mcommon(
            name="effect lfo wave",
            bulk=67,
            param=35,
            data_min=0,
            data_max=6,
            display_min="tri",
            display_max="1tm",
            encoding=RAW,
            note="tri..1tm",
        ),
        _mcommon(
            name="effect lfo speed",
            bulk=68,
            param=36,
            data_min=0,
            data_max=99,
            display_min=0,
            display_max=99,
            encoding=RAW,
        ),
        _mcommon(
            name="effect lfo delay time",
            bulk=69,
            param=37,
            data_min=0,
            data_max=99,
            display_min=0,
            display_max=99,
            encoding=RAW,
        ),
        _mcommon(
            name="effect insert 1b",
            bulk=70,
            param=38,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _mcommon(
            name="effect insert 2a",
            bulk=71,
            param=39,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _mcommon(
            name="effect insert 2b",
            bulk=72,
            param=40,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _mcommon(
            name="multi name top",
            bulk=73,
            param=49,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _mcommon(
            name="multi name |",
            bulk=74,
            param=50,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _mcommon(
            name="multi name |",
            bulk=75,
            param=51,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _mcommon(
            name="multi name |",
            bulk=76,
            param=52,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _mcommon(
            name="multi name |",
            bulk=77,
            param=53,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _mcommon(
            name="multi name |",
            bulk=78,
            param=54,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _mcommon(
            name="multi name |",
            bulk=79,
            param=55,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _mcommon(
            name="multi name bottom",
            bulk=80,
            param=56,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        *_reserved_span(G_MULTI, 0, 81, 92),
        _reserved_row(G_MULTI, 0, 92, bulk_hi=93),
    )


def _multi_inst_rows() -> tuple[Param, ...]:
    """E2 §(1) MULTI PARAMETERS, instrument parts (s=1..16, bulk 94..253)."""
    return (
        _minst(
            name="inst memory bank",
            bulk=94,
            bulk_hi=95,
            param=0,
            bits=2,
            shift=0,
            data_min=0,
            data_max=3,
            display_min=1,
            display_max=4,
            encoding=RAW,
        ),
        _minst(
            name="inst memory",
            bulk=94,
            bulk_hi=95,
            param=0,
            bits=2,
            shift=2,
            data_min=0,
            data_max=3,
            display_min="int",
            display_max="pre",
            encoding=RAW,
            note="int, crd, pre",
        ),
        _minst(
            name="inst off/on for ind1..4",
            bulk=94,
            bulk_hi=95,
            param=0,
            bits=4,
            shift=4,
            data_min=0,
            data_max=15,
            display_min=0,
            display_max=1,
            encoding=RAW,
            note="off/on for ind1..4",
        ),
        _minst(
            name="inst voice number",
            bulk=96,
            bulk_hi=97,
            param=1,
            bits=6,
            shift=0,
            data_min=0,
            data_max=63,
            display_min=0,
            display_max=63,
            encoding=RAW,
        ),
        _minst(
            name="inst v,p select",
            bulk=96,
            bulk_hi=97,
            param=1,
            bits=1,
            shift=6,
            data_min=0,
            data_max=1,
            display_min="pfm",
            display_max="vce",
            encoding=RAW,
            note="pfm/vce",
        ),
        _minst(
            name="inst switch",
            bulk=96,
            bulk_hi=97,
            param=1,
            bits=1,
            shift=7,
            data_min=0,
            data_max=1,
            display_min="off",
            display_max="on",
            encoding=RAW,
        ),
        _minst(
            name="inst volume",
            bulk=98,
            param=2,
            data_min=0,
            data_max=127,
            display_min=0,
            display_max=127,
            encoding=RAW,
        ),
        _minst(
            name="inst tune",
            bulk=99,
            param=3,
            data_min=1,
            data_max=127,
            display_min=-63,
            display_max=63,
            encoding=OFFSET64,
        ),
        _minst(
            name="inst note shift",
            bulk=100,
            param=4,
            data_min=1,
            data_max=127,
            display_min=-63,
            display_max=63,
            encoding=OFFSET64,
        ),
        _minst(
            name="inst pan",
            bulk=101,
            param=5,
            bits=6,
            shift=0,
            data_min=0,
            data_max=63,
            display_min=-31,
            display_max=31,
            encoding=OFFSET32,
        ),
        _minst(
            name="inst pan source",
            bulk=101,
            param=5,
            bits=1,
            shift=6,
            data_min=0,
            data_max=1,
            display_min="multi",
            display_max="vce/pfm",
            encoding=RAW,
            note="multi, vce/pfm",
        ),
        _minst(
            name="inst off/on for send1..4",
            bulk=102,
            param=6,
            bits=4,
            shift=0,
            data_min=0,
            data_max=15,
            display_min="off",
            display_max="on",
            encoding=RAW,
            note="off/on for send1..4",
        ),
        _minst(
            name="inst off/on for out1,2",
            bulk=102,
            param=6,
            bits=2,
            shift=4,
            data_min=0,
            data_max=3,
            display_min="off",
            display_max="on",
            encoding=RAW,
            note="off/on for out1,2",
        ),
        _minst(
            name="inst off/on for vce send",
            bulk=102,
            param=6,
            bits=1,
            shift=6,
            data_min=0,
            data_max=1,
            display_min="off",
            display_max="on",
            encoding=RAW,
            note="off/on for vce send",
        ),
        _minst(
            name="inst effect send",
            bulk=103,
            param=7,
            data_min=0,
            data_max=127,
            display_min=0,
            display_max=127,
            encoding=RAW,
        ),
        *_reserved_span(G_MULTI, 1, 104, 254),
    )


# --- §(2) Performance --------------------------------------------------------

_pcommon = partial(Param, group=G_PERF, subgroup=0, bits=7, shift=0)
_player = partial(Param, group=G_PERF, subgroup=1, bits=7, shift=0)


def _perf_common_rows() -> tuple[Param, ...]:
    """E2 §(2) PERFORMANCE PARAMETERS, common block (s=0, bulk 0..83)."""
    return (
        _reserved_row(G_PERF, 0, 0),
        _pcommon(
            name="effect mode",
            bulk=1,
            param=1,
            data_min=0,
            data_max=2,
            display_min="off",
            display_max="par",
            encoding=RAW,
            note="off, seri, par",
        ),
        _pcommon(
            name="effect1 type",
            bulk=2,
            param=2,
            data_min=0,
            data_max=90,
            display_min=0,
            display_max=90,
            encoding=RAW,
        ),
        _pcommon(
            name="effect2 type",
            bulk=3,
            param=3,
            data_min=0,
            data_max=90,
            display_min=0,
            display_max=90,
            encoding=RAW,
        ),
        _pcommon(
            name="effect control1 parameter",
            bulk=4,
            param=4,
            data_min=0,
            data_max=31,
            display_min="off",
            display_max="Ef_Ins2b",
            encoding=RAW,
            note="off..Ef_Ins2b",
        ),
        _pcommon(
            name="effect control1 add controller",
            bulk=5,
            param=5,
            data_min=0,
            data_max=124,
            display_min=0,
            display_max=124,
            encoding=RAW,
        ),
        _pcommon(
            name="effect control2 parameter",
            bulk=6,
            param=6,
            data_min=0,
            data_max=31,
            display_min="off",
            display_max="Ef_Ins2b",
            encoding=RAW,
            note="off..Ef_Ins2b",
        ),
        _pcommon(
            name="effect control2 add controller",
            bulk=7,
            param=7,
            data_min=0,
            data_max=124,
            display_min=0,
            display_max=124,
            encoding=RAW,
        ),
        _pcommon(
            name="effect control2 min limit",
            bulk=8,
            param=8,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _pcommon(
            name="effect control2 max limit",
            bulk=9,
            param=9,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _unknown_effect(G_PERF, "effect1 parameter1", 10, 10),
        _unknown_effect(G_PERF, "effect1 parameter2", 11, None),
        _unknown_effect(G_PERF, "effect1 parameter3", 12, None),
        _unknown_effect(G_PERF, "effect1 parameter4", 13, None),
        _unknown_effect(G_PERF, "effect1 parameter5", 14, None),
        _unknown_effect(G_PERF, "effect1 parameter6", 15, None),
        _unknown_effect(G_PERF, "effect1 parameter7", 16, None),
        _unknown_effect(G_PERF, "effect1 parameter8", 17, 33),
        _pcommon(
            name="effect1 level-a",
            bulk=34,
            param=18,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _pcommon(
            name="effect1 level-b",
            bulk=35,
            param=19,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _unknown_effect(G_PERF, "effect2 parameter1", 20, 36),
        _unknown_effect(G_PERF, "effect2 parameter2", 21, None),
        _unknown_effect(G_PERF, "effect2 parameter3", 22, None),
        _unknown_effect(G_PERF, "effect2 parameter4", 23, None),
        _unknown_effect(G_PERF, "effect2 parameter5", 24, None),
        _unknown_effect(G_PERF, "effect2 parameter6", 25, None),
        _unknown_effect(G_PERF, "effect2 parameter7", 26, None),
        _unknown_effect(G_PERF, "effect2 parameter8", 27, 59),
        _pcommon(
            name="effect2 level-a",
            bulk=60,
            param=28,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _pcommon(
            name="effect2 level-b",
            bulk=61,
            param=29,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _pcommon(
            name="effect mix level",
            bulk=62,
            param=30,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _pcommon(
            name="effect balance out1",
            bulk=63,
            param=31,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _pcommon(
            name="effect balance out2",
            bulk=64,
            param=32,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _pcommon(
            name="effect control1 min limit",
            bulk=65,
            param=33,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _pcommon(
            name="effect control1 max limit",
            bulk=66,
            param=34,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _pcommon(
            name="effect lfo wave",
            bulk=67,
            param=35,
            data_min=0,
            data_max=6,
            display_min="tri",
            display_max="1tm",
            encoding=RAW,
            note="tri..1tm",
        ),
        _pcommon(
            name="effect lfo speed",
            bulk=68,
            param=36,
            data_min=0,
            data_max=99,
            display_min=0,
            display_max=99,
            encoding=RAW,
        ),
        _pcommon(
            name="effect lfo delay time",
            bulk=69,
            param=37,
            data_min=0,
            data_max=99,
            display_min=0,
            display_max=99,
            encoding=RAW,
        ),
        _pcommon(
            name="effect insert 1b",
            bulk=70,
            param=38,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _pcommon(
            name="effect insert 2a",
            bulk=71,
            param=39,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _pcommon(
            name="effect insert 2b",
            bulk=72,
            param=40,
            data_min=0,
            data_max=100,
            display_min=0,
            display_max=100,
            encoding=RAW,
        ),
        _pcommon(
            name="performance name top",
            bulk=73,
            param=49,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _pcommon(
            name="performance name |",
            bulk=74,
            param=50,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _pcommon(
            name="performance name |",
            bulk=75,
            param=51,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _pcommon(
            name="performance name |",
            bulk=76,
            param=52,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _pcommon(
            name="performance name |",
            bulk=77,
            param=53,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _pcommon(
            name="performance name |",
            bulk=78,
            param=54,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _pcommon(
            name="performance name |",
            bulk=79,
            param=55,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _pcommon(
            name="performance name bottom",
            bulk=80,
            param=56,
            data_min=32,
            data_max=127,
            display_min=32,
            display_max=127,
            encoding=ASCII,
            note="ASCII",
        ),
        _reserved_row(G_PERF, 0, 81),
        _reserved_row(G_PERF, 0, 82),
        _pcommon(
            name="performance total level",
            bulk=83,
            param=59,
            data_min=0,
            data_max=127,
            display_min=0,
            display_max=127,
            encoding=RAW,
        ),
    )


def _perf_pair(
    name: str, bulk: int, param: int, display_min: int, display_max: int
) -> Param:
    """One two-byte signed performance layer field."""
    return _player(
        name=name,
        bulk=bulk,
        bulk_hi=bulk + 1,
        param=param,
        bits=8,
        shift=0,
        data_min=0,
        data_max=255,
        display_min=display_min,
        display_max=display_max,
        encoding=TWOS8X2,
    )


def _perf_layer_rows() -> tuple[Param, ...]:
    """E2 §(2) PERFORMANCE PARAMETERS, layers (s=1..4, bulk 84..255)."""
    return (
        _player(
            name="layer memory bank",
            bulk=84,
            bulk_hi=85,
            param=0,
            bits=2,
            shift=0,
            data_min=0,
            data_max=3,
            display_min=1,
            display_max=4,
            encoding=RAW,
        ),
        _reserved_row(G_PERF, 1, 84, bulk_hi=85, field=(1, 2)),
        _player(
            name="layer memory",
            bulk=84,
            bulk_hi=85,
            param=0,
            bits=1,
            shift=3,
            data_min=0,
            data_max=1,
            display_min="int",
            display_max="pre",
            encoding=RAW,
            note="int(card)/pre",
        ),
        _reserved_row(G_PERF, 1, 84, bulk_hi=85, field=(4, 4)),
        _player(
            name="layer voice number",
            bulk=86,
            bulk_hi=87,
            param=1,
            bits=7,
            shift=0,
            data_min=0,
            data_max=62,
            display_min=0,
            display_max=62,
            encoding=RAW,
        ),
        _player(
            name="layer switch",
            bulk=86,
            bulk_hi=87,
            param=1,
            bits=1,
            shift=7,
            data_min=0,
            data_max=1,
            display_min="off",
            display_max="on",
            encoding=RAW,
        ),
        _player(
            name="layer volume",
            bulk=88,
            param=2,
            data_min=0,
            data_max=127,
            display_min=0,
            display_max=127,
            encoding=RAW,
        ),
        _player(
            name="layer detune",
            bulk=89,
            param=3,
            bits=4,
            shift=0,
            data_min=0,
            data_max=15,
            display_min=-7,
            display_max=7,
            encoding=SIGNMAG,
        ),
        _player(
            name="MC3,4 enable",
            bulk=89,
            param=3,
            bits=2,
            shift=4,
            data_min=0,
            data_max=3,
            display_min="off",
            display_max="on",
            encoding=RAW,
            note="off/on (MC3, MC4)",
        ),
        _player(
            name="layer note shift",
            bulk=90,
            param=4,
            data_min=1,
            data_max=127,
            display_min=-63,
            display_max=63,
            encoding=OFFSET64,
        ),
        _player(
            name="layer pan",
            bulk=91,
            param=5,
            bits=6,
            shift=0,
            data_min=0,
            data_max=63,
            display_min=-31,
            display_max=31,
            encoding=OFFSET32,
        ),
        _player(
            name="layer off/on for send1..4",
            bulk=92,
            param=6,
            bits=4,
            shift=0,
            data_min=0,
            data_max=15,
            display_min="off",
            display_max="on",
            encoding=RAW,
            note="off/on for send1..4",
        ),
        _player(
            name="layer off/on for out1,2",
            bulk=92,
            param=6,
            bits=2,
            shift=4,
            data_min=0,
            data_max=3,
            display_min="off",
            display_max="on",
            encoding=RAW,
            note="off/on for out1,2",
        ),
        _player(
            name="layer effect send",
            bulk=93,
            param=7,
            data_min=0,
            data_max=127,
            display_min=0,
            display_max=127,
            encoding=RAW,
        ),
        _player(
            name="layer effect send velocity sensitivity",
            bulk=94,
            bulk_hi=95,
            param=8,
            bits=4,
            shift=0,
            data_min=0,
            data_max=15,
            display_min=-7,
            display_max=7,
            encoding=SIGNMAG,
        ),
        _player(
            name="layer effect send scaling",
            bulk=94,
            bulk_hi=95,
            param=8,
            bits=4,
            shift=4,
            data_min=0,
            data_max=15,
            display_min=-7,
            display_max=7,
            encoding=SIGNMAG,
        ),
        _player(
            name="layer note limit low",
            bulk=96,
            param=9,
            data_min=0,
            data_max=127,
            display_min="C-2",
            display_max="G8",
            encoding=RAW,
        ),
        _player(
            name="layer note limit high",
            bulk=97,
            param=10,
            data_min=0,
            data_max=127,
            display_min="C-2",
            display_max="G8",
            encoding=RAW,
        ),
        _player(
            name="layer velocity limit low",
            bulk=98,
            param=11,
            data_min=1,
            data_max=127,
            display_min=1,
            display_max=127,
            encoding=RAW,
        ),
        _player(
            name="layer velocity limit high",
            bulk=99,
            param=12,
            data_min=1,
            data_max=127,
            display_min=1,
            display_max=127,
            encoding=RAW,
        ),
        _perf_pair("layer AEG R1", 100, 13, -63, 63),
        _perf_pair("layer AEG D1R", 102, 14, -63, 63),
        _perf_pair("layer AEG D2R", 104, 15, -63, 63),
        _perf_pair("layer AEG RR", 106, 16, -63, 63),
        _perf_pair("layer AEG velocity sensitivity", 108, 17, -14, 14),
        _perf_pair("layer filter cutoff", 110, 18, -127, 127),
        _perf_pair("layer filter velocity sensitivity", 112, 19, -127, 127),
        _perf_pair("layer filter resonance", 114, 20, -99, 99),
        _perf_pair("layer LFO speed", 116, 21, -99, 99),
        _perf_pair("layer LFO depth", 118, 22, -99, 99),
        _player(
            name="layer AT use",
            bulk=120,
            bulk_hi=121,
            param=23,
            bits=3,
            shift=0,
            data_min=0,
            data_max=7,
            display_min="off",
            display_max="d",
            encoding=RAW,
            note="off, use a,b,c,d",
        ),
        _reserved_row(G_PERF, 1, 120, bulk_hi=121, field=(1, 3)),
        _player(
            name="layer MIDI Control1 use",
            bulk=120,
            bulk_hi=121,
            param=23,
            bits=3,
            shift=4,
            data_min=0,
            data_max=7,
            display_min="off",
            display_max="d",
            encoding=RAW,
            note="off, use a,b,c,d",
        ),
        _reserved_row(G_PERF, 1, 120, bulk_hi=121, field=(1, 7)),
        _player(
            name="layer MIDI Control2 use",
            bulk=122,
            bulk_hi=123,
            param=24,
            bits=3,
            shift=0,
            data_min=0,
            data_max=7,
            display_min="off",
            display_max="d",
            encoding=RAW,
            note="off, use a,b,c,d",
        ),
        _reserved_row(G_PERF, 1, 122, bulk_hi=123, field=(1, 3)),
        _player(
            name="layer PEG switch",
            bulk=122,
            bulk_hi=123,
            param=24,
            bits=1,
            shift=4,
            data_min=0,
            data_max=1,
            display_min="off",
            display_max="on",
            encoding=RAW,
        ),
        _player(
            name="layer sustain switch",
            bulk=122,
            bulk_hi=123,
            param=24,
            bits=1,
            shift=5,
            data_min=0,
            data_max=1,
            display_min="off",
            display_max="on",
            encoding=RAW,
        ),
        _player(
            name="fixed mode note#",
            bulk=124,
            bulk_hi=125,
            param=25,
            bits=7,
            shift=0,
            data_min=0,
            data_max=127,
            display_min="C-2",
            display_max="G8",
            encoding=RAW,
        ),
        _player(
            name="frequency fix switch",
            bulk=124,
            bulk_hi=125,
            param=25,
            bits=1,
            shift=7,
            data_min=0,
            data_max=1,
            display_min="normal",
            display_max="fix",
            encoding=RAW,
        ),
        _reserved_row(G_PERF, 1, 126),
        *_reserved_span(G_PERF, 1, 127, 256),
    )


def _spread(rows: tuple[Param, ...], low: int, high: int) -> tuple[Param, ...]:
    """Repeat one sub-group's rows over ``low..high``."""
    return tuple(
        replace(row, subgroup=subgroup)
        for subgroup in range(low, high + 1)
        for row in rows
    )


MULTI = ParamTable(
    name="multi",
    rows=_multi_common_rows() + _spread(_multi_inst_rows(), 1, 16),
)

PERF = ParamTable(
    name="performance",
    rows=_perf_common_rows() + _spread(_perf_layer_rows(), 1, 4),
)

#: Lookup by parameter-change group number.
TABLES: dict[int, ParamTable] = {
    G_MULTI: MULTI,
    G_PERF: PERF,
    G_SETUP: SETUP,
    G_PCTABLE: PCTABLE,
    G_SWITCH: SWITCH,
}

SETUP.validate()
PCTABLE.validate()
SWITCH.validate()
MULTI.validate()
PERF.validate()
