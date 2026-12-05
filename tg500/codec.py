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
not rewrite record bytes on its own -- and no FX tier, so the fingerprint is
the sound digest and the raw bytes are the full digest.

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
        return Mask(*runs)
