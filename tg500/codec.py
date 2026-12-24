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

"""The codec that answers the shared library's questions about TG500 records.

:mod:`vinsynlib.syxdb` owns what a duplicate is, where the rows live, how an
import treats a hit and how a fingerprint is computed. What it cannot own is
what a byte *means*: the record's width, its name field and the bits a rename
is allowed to touch are facts about this instrument, and they belong to the
project that reads it. This module is that answer for the TG500's sound
records, so the shared store can be the store without learning Yamaha's bulk
format.

Nothing here repeats a number another module already owns. The widths come
from :data:`tg500.dumps.FORMATS`, and the name is decoded by the same
:func:`tg500.dumps.decode_name` the dump parser and the editor path share, so
a correction to the layout is automatically the library's truth too. That
single-truth rule is why this class delegates rather than re-deriving.

Only the four *named sound* groups E2's appended Table 1 lists are kinds: the
normal voice, the drum voice, the performance and the multi. Each carries the
same eight-byte name at bulk 73..80, which is the one region the sound mask
clears: a record renamed on the unit then fingerprints as the sound it
already was, while every other byte still counts and a real edit is still a
new sound. The setup record is a configuration, not a sound, and E2 gives it
no name row; it is refused rather than hashed under a mask that would hide
eight unrelated parameters. There is no extra (remap) mask -- the TG500 does
not rewrite record bytes on its own.

By default there is also no FX tier, so the fingerprint is the sound digest
and the raw bytes are the full digest; this is the exact notion the import
planner relies on when it decides which destination slot already holds a
sound.  ``Tg500Codec(fx_tier=True)`` is the library's duplicate-check codec:
it additionally ignores the effect settings (see :data:`FX_RUNS`) when
fingerprinting, and reports them through :meth:`Tg500Codec.fx_bytes`, so two
records that differ *only* in their effects match as an ``fx-only`` duplicate
-- which the "skip duplicates of the same sound" policy refuses -- while a
change anywhere else is still a different sound.

The kinds are the store's vocabulary, not a second wire format: they are the
same strings :mod:`tg500.dumps` uses, so an imported record's kind needs no
translation on its way into the library.
"""

from __future__ import annotations

from tg500 import bundle, dumps
from vinsynlib.syxdb import KindSpec, Mask, RecordCodec

__all__ = ["Tg500Codec"]

#: The four named sound kinds, in E2's appended Table 1 order.
#:
#: Effect, setup, drum-setup and system records are different records and
#: become new entries here only when a reader gives them a meaning the store
#: can compare, never a new column in the shared schema.
KINDS: tuple[str, ...] = (
    dumps.VOICE,
    dumps.DRUM,
    dumps.PERFORMANCE,
    dumps.MULTI,
)


#: Byte runs ``(start, count)`` of a record's effect settings, by kind.
#:
#: Derived from E2's parameter tables (``tests/test_codec.py`` re-checks them
#: against :mod:`tg500.params` so a table correction cannot leave them stale).
#: A voice's effect block is bulk 1..63 and 65..69 -- mode, the two types, the
#: controller routing and limits, both effects' parameters and levels, mix,
#: balance and the effect LFO -- plus its effect send level at bulk 118.  The
#: reserved bytes inside and beside the block (0, 64, 70..72) are left out on
#: purpose: they are not effect settings, so a difference there still makes a
#: different sound.  Drum, performance and multi records carry the same block
#: at bulk 1..72 (their trailing "effect insert" rows included).
FX_RUNS: dict[str, tuple[tuple[int, int], ...]] = {
    dumps.VOICE: ((1, 63), (65, 5), (118, 1)),
    dumps.DRUM: ((1, 72),),
    dumps.PERFORMANCE: ((1, 72),),
    dumps.MULTI: ((1, 72),),
}


def _width(kind: str) -> int:
    """The payload width E2 gives one kind, or a named refusal.

    The answer comes from :data:`tg500.dumps.FORMATS` through the kind's
    format, so the width is never re-typed here. A kind without a verified
    fixed width -- the unverified SY85 setup -- has no entry in ``KINDS`` in
    the first place; this function only refuses what the table does not have.
    """
    for _fmt, (candidate, length) in dumps.FORMATS.items():
        if candidate == kind and length is not None:
            return length
    raise ValueError(f"unknown record kind {kind!r}")


class Tg500Codec(RecordCodec):
    """The TG500's record shapes, as the shared store needs them.

    The kind table is the codec's own constant, not per-instance state; the
    library reads it at codec level too.
    """

    # A class attribute on purpose: the kinds are the codec's own constant,
    # not per-instance state, and the base class declares them at codec
    # level too. Hence no ClassVar -- mypy reads the base's annotation as an
    # instance variable -- and no per-instance re-assignment either.
    kinds = {  # noqa: RUF012
        kind: KindSpec(
            name=kind,
            # The table's constant, not a printed size: dumps is the single
            # truth about the payload width.
            record_bytes=_width(kind),
            help=f"a TG500 {kind} record",
        )
        for kind in KINDS
    }

    def __init__(self, *, fx_tier: bool = False) -> None:
        #: Whether effect settings are ignored by the fingerprint and reported
        #: through :meth:`fx_bytes` (the library's duplicate-check codec).
        self.fx_tier = fx_tier
        #: Only the FX-tier codec names a scheme, so only it re-indexes a
        #: library written before the FX tier.
        self.digest_scheme = "fx-tier-1" if fx_tier else ""
        self.digest_scheme_key = "tg500_digest_scheme"

    def _require_kind(self, kind: str) -> None:
        """Refuse a kind this codec does not name, before touching bytes."""
        if kind not in self.kinds:
            raise ValueError(
                f"unknown record kind {kind!r}; "
                f"known kinds: {', '.join(sorted(self.kinds))}"
            )

    def name(self, record: bytes, kind: str) -> str:
        """The instrument's own name for one record, before any cleanup.

        The decoding is :func:`tg500.dumps.decode_name`'s -- the same reader
        the dump parser uses -- so a record this store accepted always
        decodes here too. Only the field's trailing spaces go; a name the
        unit centred keeps its leading spaces, because that centring is how
        it looks on the display. An undeclared kind or a record of the wrong
        width is refused rather than read at a guessed offset: the name mask
        names absolute bits, and a short record would otherwise put the
        slice somewhere else silently.
        """
        self._require_kind(kind)
        width = self.kinds[kind].record_bytes
        data = bytes(record)
        if len(data) != width:
            raise ValueError(f"a {kind} record is {width} bytes, not {len(data)}")
        return dumps.decode_name(data[dumps.name_field(kind)])

    def sound_mask(self, kind: str) -> Mask:
        """Bits two records may differ in and still be the same sound.

        One run, the eight name bytes at E2's bulk 73..80
        (:data:`tg500.dumps.NAME_OFFSET` and
        :data:`tg500.dumps.NAME_LENGTH`). A rename therefore collapses to the
        sound it already was, while a change to any other byte -- a
        parameter, a level, an effect setting -- is a different sound. The
        start and width are derived from the module that owns the field, not
        re-typed, so a corrected name layout moves the mask with it.
        """
        self._require_kind(kind)
        runs = [(dumps.NAME_OFFSET * 8, dumps.NAME_LENGTH * 8)]
        runs.extend(bundle.reference_mask_runs(kind))
        if self.fx_tier:
            runs.extend((start * 8, count * 8) for start, count in FX_RUNS[kind])
        return Mask(*runs)

    def fx_bytes(self, record: bytes, kind: str) -> bytes | None:
        """The effect settings, when this codec has an FX tier; else ``None``.

        Two records whose sound fingerprints match are a ``full`` duplicate
        when these bytes agree and an ``fx-only`` duplicate when they do not.
        An undeclared kind or a wrong-width record is refused rather than
        sliced at a guessed offset.
        """
        if not self.fx_tier:
            return None
        self._require_kind(kind)
        data = bytes(record)
        width = self.kinds[kind].record_bytes
        if len(data) != width:
            raise ValueError(f"a {kind} record is {width} bytes, not {len(data)}")
        return b"".join(data[start : start + count] for start, count in FX_RUNS[kind])
