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

"""Numeric value encoding and decoding for the parameter tables.

Every row in :mod:`tg500.params` names its value scheme with
:class:`~tg500.params.Encoding`.  This module turns that name into arithmetic:
it maps a displayed value to the integer the TG500 carries on the wire and
back again.  It knows nothing about record offsets or bulk slots -- those
bindings arrive in later cards -- and it never guesses a scheme from a
parameter's name.

The schemes are the six numeric ones from Yamaha's *TG500 MIDI Data Format*
(E2) parameter tables, plus plain unsigned data:

``OFFSET64``
    One seven-bit byte, stored as ``value + 64``.  E2's ``1..127`` data
    range displays ``-63..+63``.
``OFFSET128``
    A two-byte field, stored as ``value + 128``.  E2's ``0..255`` data range
    displays ``-127..+127``.
``OFFSET32``
    One seven-bit byte, stored as ``value + 32``.  The pan fields display
    ``-31..+31`` over a ``0..63`` data range.
``TWOS7``
    One seven-bit byte holding a seven-bit two's complement, so ``-1`` is
    ``0x7F`` and the display range is ``-63..+63``.
``TWOS8X2``
    A two-byte field whose wire integer is an eight-bit two's complement
    value in the low seven bits of the 14-bit pair.  ``-1`` is the wire
    integer 255 and ``-2`` is 254; the display range is ``-128..+127``.
``SIGNMAG``
    A field of ``bits`` bits: the top bit is the sign, the rest the
    magnitude.  With four bits ``-5`` is ``0x0D`` and ``+5`` is ``0x05``;
    with five bits ``-12`` is ``0x1C`` and ``+12`` is ``0x0C``.  The range is
    ``-(2**(bits-1)-1) .. +(2**(bits-1)-1)``.
``RAW``
    Plain unsigned data, masked to the field width.  A single-byte raw field
    accepts the seven-bit wire domain and keeps its low ``bits``; a two-byte
    raw field (``bits`` 8 or more) uses the full field range.

``ASCII``, ``RESERVED`` and ``UNKNOWN`` are names, not numbers: the record
layer handles ASCII names, and a reserved or unknown row is not editable.
Those three refuse with :class:`ValueError` rather than invent a value.

A two-byte field is one whose :attr:`~tg500.params.Param.bulk_hi` is set or
whose bit width exceeds seven.  :func:`encode_bytes` and :func:`decode_bytes`
split and join such fields most-significant-seven-bits first, matching
:func:`tg500.messages.encode_14bit`; a single-byte field is exactly one byte.

No MIDI port is opened and no record is touched here: this is arithmetic on
integers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import NoReturn

from tg500 import dumps, params
from tg500.messages import MAX_7BIT, decode_14bit, encode_14bit

__all__ = [
    "DRUM_BINDINGS",
    "DRUM_KEY_BINDINGS",
    "MULTI_BINDINGS",
    "MULTI_PART_BINDINGS",
    "PERF_BINDINGS",
    "PERF_LAYER_BINDINGS",
    "SETUP_BINDINGS",
    "VOICE_BINDINGS",
    "VOICE_FEG_INDEXES",
    "VOICE_PAGE_INDEXES",
    "VOICE_PAGE_ORDER",
    "Binding",
    "BindingTable",
    "bind_groups",
    "bind_table",
    "decode",
    "decode_bytes",
    "decode_param",
    "encode",
    "encode_bytes",
    "encode_param",
    "is_signed",
    "name",
    "scheme_range",
    "voice_feg_bindings",
    "voice_page_bindings",
]

#: The schemes whose displayed values may be negative.
_SIGNED = frozenset(
    {
        params.OFFSET64,
        params.OFFSET128,
        params.OFFSET32,
        params.TWOS7,
        params.TWOS8X2,
        params.SIGNMAG,
    }
)

#: The schemes that carry numbers.
_NUMERIC = _SIGNED | {params.RAW}

#: Schemes whose value range does not depend on the field width.
_FIXED_RANGES = {
    params.OFFSET64: (-63, 63),
    params.OFFSET128: (-127, 127),
    params.OFFSET32: (-31, 31),
    params.TWOS7: (-63, 63),
    params.TWOS8X2: (-128, 127),
}

#: Why a non-numeric scheme cannot be encoded or decoded.
_NOT_NUMERIC = {
    params.ASCII: "ASCII text has no numeric value",
    params.RESERVED: "a reserved row has no value",
    params.UNKNOWN: "an unknown row has no known value",
}


def _require_bits(bits: int) -> int:
    """Return ``bits`` when it names a wire field of 1..14 bits."""
    if not 1 <= bits <= 14:
        raise ValueError(f"bit width must be 1..14, got {bits}")
    return bits


def _mask(bits: int) -> int:
    """The largest unsigned value that fits in ``bits`` bits."""
    return (1 << bits) - 1


def _refuse(encoding: params.Encoding, action: str) -> NoReturn:
    """Raise a clear ValueError for a scheme that has no numbers."""
    reason = _NOT_NUMERIC.get(encoding, "not a numeric encoding")
    raise ValueError(f"cannot {action} {encoding.value}: {reason}")


def is_signed(encoding: params.Encoding) -> bool:
    """True when ``encoding`` can carry a negative displayed value."""
    return encoding in _SIGNED


def scheme_range(encoding: params.Encoding, bits: int) -> tuple[int, int]:
    """The inclusive value range of ``encoding`` at width ``bits``.

    This is the single place the ranges live.  ``bits`` is the field width,
    not the record length: the two-byte offset and two's-complement schemes
    name the width of the value they carry (eight bits in E2's tables), while
    :func:`encode_bytes` uses the row's :attr:`~tg500.params.Param.bulk_hi`
    to decide the wire length.
    """
    if encoding not in _NUMERIC:
        _refuse(encoding, "give a range for")
    _require_bits(bits)
    if encoding is params.SIGNMAG:
        limit = (1 << (bits - 1)) - 1
        return (-limit, limit)
    if encoding is params.RAW:
        # A single-byte raw field is fed from the seven-bit wire domain and
        # masked to its own width; a multi-byte raw field uses the width.
        return (0, MAX_7BIT if bits <= 7 else _mask(bits))
    return _FIXED_RANGES[encoding]


def _require_wire(wire: int, bits: int) -> int:
    """Return ``wire`` when it fits ``bits`` as an unsigned integer."""
    if not 0 <= wire <= _mask(bits):
        raise ValueError(f"wire value must be 0..{_mask(bits)}, got {wire}")
    return wire


def encode(encoding: params.Encoding, value: int, bits: int) -> int:
    """Encode one displayed ``value`` into its wire integer.

    The returned integer is at most 14 bits and always fits ``bits``.  A
    value outside :func:`scheme_range` raises :class:`ValueError`; so does a
    non-numeric scheme.
    """
    low, high = scheme_range(encoding, bits)
    if not low <= value <= high:
        raise ValueError(f"{encoding.value} value must be {low}..{high}, got {value}")
    if encoding is params.OFFSET64:
        wire = value + 64
    elif encoding is params.OFFSET128:
        wire = value + 128
    elif encoding is params.OFFSET32:
        wire = value + 32
    elif encoding is params.TWOS7:
        wire = value & MAX_7BIT
    elif encoding is params.TWOS8X2:
        wire = value & 0xFF
    elif encoding is params.SIGNMAG:
        sign = 1 << (bits - 1)
        magnitude = abs(value) & (sign - 1)
        wire = magnitude | (sign if value < 0 else 0)
    elif encoding is params.RAW:
        wire = value & _mask(bits)
    else:  # pragma: no cover - scheme_range() refuses these already
        _refuse(encoding, "encode")
    _require_wire(wire, bits)
    return wire


def decode(encoding: params.Encoding, wire: int, bits: int) -> int:
    """Decode one wire integer into its displayed value.

    ``wire`` must fit ``bits``.  A wire value that maps outside
    :func:`scheme_range` -- offset 64's unused zero, for example -- raises
    :class:`ValueError` rather than reporting an out-of-range value.
    """
    low, high = scheme_range(encoding, bits)
    _require_wire(wire, bits)
    if encoding is params.OFFSET64:
        value = wire - 64
    elif encoding is params.OFFSET128:
        value = wire - 128
    elif encoding is params.OFFSET32:
        value = wire - 32
    elif encoding is params.TWOS7:
        value = wire - 128 if wire & 0x40 else wire
    elif encoding is params.TWOS8X2:
        value = wire - 256 if wire & 0x80 else wire
    elif encoding is params.SIGNMAG:
        sign = 1 << (bits - 1)
        magnitude = wire & (sign - 1)
        value = -magnitude if wire & sign else magnitude
    elif encoding is params.RAW:
        value = wire
    else:  # pragma: no cover - scheme_range() refuses these already
        _refuse(encoding, "decode")
    if not low <= value <= high:
        raise ValueError(
            f"{encoding.value} wire {wire} decodes to {value}, outside {low}..{high}"
        )
    return value


def encode_param(param: params.Param, value: int) -> int:
    """Encode ``value`` for one table row.

    The scheme comes from ``param.encoding`` and the width from
    ``param.bits``; the row's name is never consulted.
    """
    return encode(param.encoding, value, param.bits)


def decode_param(param: params.Param, wire: int) -> int:
    """Decode ``wire`` for one table row, using the row's scheme and width."""
    return decode(param.encoding, wire, param.bits)


def _is_two_byte(param: params.Param) -> bool:
    """True when a row occupies two wire bytes."""
    return param.bulk_hi is not None or param.bits > 7


def encode_bytes(param: params.Param, value: int) -> tuple[int, ...]:
    """Encode ``value`` into one byte, or two MS7-first bytes.

    The number of bytes follows the row, not the value: a two-byte row always
    returns two bytes, even when its value is small.
    """
    wire = encode_param(param, value)
    if _is_two_byte(param):
        return encode_14bit(wire)
    return (wire,)


def decode_bytes(param: params.Param, values: tuple[int, ...]) -> int:
    """Decode one byte, or two MS7-first bytes, for one table row.

    The byte count must match the row exactly; a truncated or over-long
    sequence raises :class:`ValueError`.
    """
    expected = 2 if _is_two_byte(param) else 1
    if len(values) != expected:
        raise ValueError(f"{param.name} expects {expected} byte(s), got {len(values)}")
    wire = decode_14bit(values[0], values[1]) if expected == 2 else values[0]
    return decode_param(param, wire)


# ---------------------------------------------------------------------------
# Record bindings (T11: Normal Voice)
# ---------------------------------------------------------------------------


class BindingKeyError(KeyError, ValueError):
    """Raised for an unknown binding key (int or str)."""


def _slug(name: str) -> str:
    """Turn a parameter name into a stable, readable binding key.

    Lowercases ASCII, collapses runs of non-alphanumeric characters to a
    single underscore and strips leading/trailing underscores.  Falls back to
    ``"param"`` when the name has no alphanumeric characters.
    """
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return slug or "param"


@dataclass(frozen=True)
class Binding:
    """One numeric parameter bound to a byte offset inside a record.

    Derived from a :class:`tg500.params.Param`.  Reserved, unknown and ASCII
    rows are never bound, and a row with no bulk number is skipped too.  Names
    are handled by :mod:`tg500.dumps`, not by this layer.
    """

    param: params.Param
    offset: int
    offset_hi: int | None
    width: int
    shift: int
    encoding: params.Encoding
    key: str = ""

    def __post_init__(self) -> None:
        if not self.key:
            object.__setattr__(self, "key", _slug(self.param.name))

    def _mask(self) -> int:
        return (1 << self.width) - 1

    def get(self, data: bytes | bytearray) -> int:
        """Read the field from ``data`` and decode it."""
        if self.offset >= len(data):
            raise ValueError(
                f"buffer too short for {self.param.name}: need offset {self.offset}"
            )
        if self.offset_hi is None:
            combined = data[self.offset]
        else:
            if self.offset_hi >= len(data):
                raise ValueError(
                    "buffer too short for "
                    f"{self.param.name}: need offset {self.offset_hi}"
                )
            combined = (data[self.offset] << 7) | data[self.offset_hi]
        wire = (combined >> self.shift) & self._mask()
        return decode_param(self.param, wire)

    def documented_range(self) -> tuple[int, int] | None:
        """The manual's documented range for this row, in get/set units.

        A ``RAW`` row's ``data_min``/``data_max`` are wire values, so they
        are returned directly.  Every other scheme's data range is the
        encoded span; what a user may choose is the displayed range, which
        is returned only when the manual prints both ends as integers.
        """
        if self.encoding is params.RAW:
            return (self.param.data_min, self.param.data_max)
        low, high = self.param.display_min, self.param.display_max
        if isinstance(low, int) and isinstance(high, int):
            return (low, high)
        return None

    def set(self, data: bytearray, value: int) -> None:
        """Encode ``value`` and write the field into ``data`` in place.

        This is the low-level writer used to build and patch records: it
        enforces the scheme's encoding and field width, not the row's
        documented data range.  :meth:`set_user` adds that check.
        """
        wire = encode_param(self.param, value)
        if self.offset >= len(data):
            raise ValueError(
                f"buffer too short for {self.param.name}: need offset {self.offset}"
            )
        if self.offset_hi is None:
            byte = data[self.offset]
            byte = (byte & ~(self._mask() << self.shift)) | (wire << self.shift)
            data[self.offset] = byte & 0x7F
        else:
            if self.offset_hi >= len(data):
                raise ValueError(
                    "buffer too short for "
                    f"{self.param.name}: need offset {self.offset_hi}"
                )
            combined = (data[self.offset] << 7) | data[self.offset_hi]
            combined = (combined & ~(self._mask() << self.shift)) | (wire << self.shift)
            data[self.offset] = (combined >> 7) & 0x7F
            data[self.offset_hi] = combined & 0x7F

    def set_user(self, data: bytearray, value: int) -> None:
        """Write ``value`` after checking the manual's documented range."""
        documented = self.documented_range()
        if documented is not None:
            low, high = documented
            if not low <= value <= high:
                raise ValueError(
                    f"{self.param.name}: value must be {low}..{high}, got {value}"
                )
        self.set(data, value)


@dataclass(frozen=True)
class BindingTable:
    """An ordered, immutable set of :class:`Binding` objects."""

    bindings: tuple[Binding, ...]
    by_number: dict[int, Binding] = field(init=False, repr=False)
    by_key: dict[str, Binding] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        # Assign a unique, deterministic key to every binding.  A binding
        # that already carries a key keeps it as the base slug; duplicates get
        # ``_2``, ``_3`` ... in table order.
        new_bindings: list[Binding] = []
        used: set[str] = set()
        for binding in self.bindings:
            base = binding.key or _slug(binding.param.name)
            key = base
            n = 2
            while key in used:
                key = f"{base}_{n}"
                n += 1
            used.add(key)
            updated = binding
            if key != binding.key:
                updated = replace(binding, key=key)
            new_bindings.append(updated)
        object.__setattr__(self, "bindings", tuple(new_bindings))

        by_number: dict[int, Binding] = {}
        for binding in new_bindings:
            number = binding.param.param
            if number is None:
                continue
            # First binding wins for a shared parameter number (backward
            # compatible with the pre-T11b integer access).
            by_number.setdefault(number, binding)
        object.__setattr__(self, "by_number", by_number)

        object.__setattr__(
            self, "by_key", {binding.key: binding for binding in new_bindings}
        )

    def binding(self, key: int | str) -> Binding:
        if isinstance(key, str):
            try:
                return self.by_key[key]
            except KeyError as exc:
                raise BindingKeyError(f"unknown binding key: {key!r}") from exc
        try:
            return self.by_number[int(key)]
        except KeyError as exc:
            raise BindingKeyError(f"unknown parameter number: {key}") from exc

    def get(self, data: bytes | bytearray, key: int | str) -> int:
        return self.binding(key).get(data)

    def set(self, data: bytes | bytearray, key: int | str, value: int) -> bytes:
        binding = self.binding(key)
        out = bytearray(data)
        binding.set(out, value)
        return bytes(out)

    def numbers(self) -> tuple[int, ...]:
        result: list[int] = []
        for binding in self.bindings:
            number = binding.param.param
            if number is not None:
                result.append(number)
        return tuple(result)

    def keys(self) -> tuple[str, ...]:
        return tuple(binding.key for binding in self.bindings)

    def __len__(self) -> int:
        return len(self.bindings)

    def __iter__(self):
        return iter(self.bindings)


def bind_table(table: params.ParamTable) -> BindingTable:
    """Build a :class:`BindingTable` from one parameter table.

    Reserved, unknown and ASCII rows and rows without a bulk number are
    skipped; every other row becomes one binding at its documented offset.
    """
    bindings: list[Binding] = []
    for row in table.rows:
        if row.reserved or row.unknown or row.encoding is params.ASCII:
            continue
        if row.bulk is None or row.param is None:
            continue
        bindings.append(
            Binding(
                param=row,
                offset=row.bulk,
                offset_hi=row.bulk_hi,
                width=row.bits,
                shift=row.shift,
                encoding=row.encoding,
            )
        )
    return BindingTable(tuple(bindings))


VOICE_BINDINGS = bind_table(params.VOICE)

#: The Voice Edit pages of the printed TG500 manual, in page order, and the
#: ``VOICE_BINDINGS`` indexes each page owns.  The grouping follows the
#: manual's page structure (``docs/reference/tg500e1.txt``):
#:
#: * ``common``  — 2 Level/Name (2-1 Level): total level, volume low limit
#: * ``osc``     — 3-1 Oscillator: wave card/ID, memory bank, wave, reverse,
#:                 mode, note shift/fixed note, fine tune, random pitch
#: * ``aeg``     — 3-2 AEG: level/rate, scale point/offset, sensitivity
#: * ``filter``  — 3-3 Filter: type/cutoff/resonance/bandwidth/velocity, FEG
#:                 level/rate, scale point/offset, sensitivity
#: * ``peg``     — 3-4 PEG: level/rate (including loop), sensitivity
#: * ``lfo``     — 3-5 LFO: wave/speed/delay/phase, depths, sensitivity
#: * ``ctrl``    — 3-6 Controller: MC1-MC4, after touch, pitch bend, poly AT
#: * ``effect``  — 3-7 Effect: mode, types, levels, mix/balance, send,
#:                 control limits, effect LFO
#:
#: The indexes are the manual's physical blocks in ``params.VOICE`` order; a
#: test asserts that the pages are disjoint and together cover every voice
#: binding, so a table change cannot silently leave a parameter unreachable.
VOICE_PAGE_ORDER: tuple[str, ...] = (
    "common",
    "osc",
    "aeg",
    "filter",
    "peg",
    "lfo",
    "ctrl",
    "effect",
)

#: page -> ``VOICE_BINDINGS`` indexes (manual 2-1, 3-1 … 3-7).
VOICE_PAGE_INDEXES: dict[str, tuple[int, ...]] = {
    "common": (47, 40),
    "osc": (20, 21, 49, 50, 51, 52, 53, 54, 55),
    "aeg": tuple(range(80, 99)),
    "filter": tuple(range(99, 129)),
    "peg": tuple(range(56, 70)),
    "lfo": tuple(range(70, 80)),
    "ctrl": (*range(22, 40), *range(41, 47)),
    "effect": (*range(0, 20), 48),
}

#: The filter page's FEG levels/rates (manual 3-3-02/03), also offered as its
#: own page for quick envelope work.
VOICE_FEG_INDEXES: tuple[int, ...] = tuple(range(107, 120))


def voice_page_bindings(page: str) -> list[Binding]:
    """The bindings owned by one manual Voice Edit page.

    Unknown page names return the full table so older callers keep working.
    """
    indexes = VOICE_PAGE_INDEXES.get(str(page or "").lower())
    if indexes is None:
        return list(VOICE_BINDINGS)
    bindings = list(VOICE_BINDINGS)
    return [bindings[index] for index in indexes]


def voice_feg_bindings() -> list[Binding]:
    """The filter envelope's levels and rates, for the dedicated FEG page."""
    bindings = list(VOICE_BINDINGS)
    return [bindings[index] for index in VOICE_FEG_INDEXES]


def bind_groups(table: params.ParamTable) -> dict[int, BindingTable]:
    """Partition ``table`` by sub-group and return one binding table each.

    Each sub-group becomes its own immutable :class:`BindingTable`, built with
    the same rules as :func:`bind_table`.  The returned mapping's keys are the
    sub-group numbers (an integer is a sub-group, never a parameter number),
    so performance layers are ``1..4``, multi parts ``1..16`` and drum keys
    ``36..84`` (plus ``0`` for every table's common block).
    """
    grouped: dict[int, list[params.Param]] = {}
    for row in table.rows:
        for subgroup in table._subgroups(row):
            grouped.setdefault(subgroup, []).append(row)
    return {
        subgroup: bind_table(
            params.ParamTable(name=table.name, rows=tuple(grouped[subgroup]))
        )
        for subgroup in sorted(grouped)
    }


PERF_BINDINGS = bind_groups(params.PERF)
MULTI_BINDINGS = bind_groups(params.MULTI)
DRUM_BINDINGS = bind_groups(params.DRUM)

#: Setup is a single (non-grouped) parameter table.
SETUP_BINDINGS = bind_table(params.SETUP)

#: Convenience aliases that name the sub-group kind explicitly.  These are the
#: same mappings as above; an integer key is the sub-group, not a parameter.
PERF_LAYER_BINDINGS = PERF_BINDINGS
MULTI_PART_BINDINGS = MULTI_BINDINGS
DRUM_KEY_BINDINGS = DRUM_BINDINGS


def name(data: bytes) -> str:
    """Read the eight-character name from a voice record's data payload."""
    return dumps.decode_name(data[73:81])
