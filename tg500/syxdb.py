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

"""A persistent library of TG500 sound records: the shared store, bound.

The store itself is :mod:`vinsynlib.syxdb`'s -- the schema, the migration
fence, the duplicate policy engine and the digest arithmetic live there, one
copy for the family instead of three drifting ones. What tg500ed keeps is the
instrument's half, :class:`tg500.codec.Tg500Codec`, and the facts the shared
class cannot know: the application name and its path beside this
application's favourites database, the four stored kinds, and the names the
call sites and tests use. This module is the binding between the two.

Names are never rewritten. The name of an inserted record is derived once by
the codec, which strips trailing spaces only, so a name the unit centred keeps
its leading spaces. Two imported records may honestly share a name, so
:meth:`SyxLibrary.display_names` adds a ``#n`` suffix at render time only, and
the real name is what reaches the unit.

The sound fingerprint is the codec's: it clears the eight name bytes before
hashing. :func:`sound_digest` hashes that masked record; :func:`full_digest`
hashes the raw one, so a rename changes the latter only. A voice and a drum
never compare as duplicates: the grouping key is ``(kind, sound_digest)``.

The file lives beside ``favorites.db`` in the per-platform data directory and
migrates a legacy v1 store in place on first open, through the library's own
open path -- nothing here migrates anything, and no legacy SQL remains.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from tg500 import dumps
from tg500.codec import Tg500Codec
from vinsynlib import syxdb as _syxdb
from vinsynlib.syxdb import DB_NAME, SCHEMA_VERSION, SyxMatch, SyxRecord

# The shared module's own time module, so monkeypatching ``tg500.syxdb.time``
# reaches the code that stamps rows.
time = _syxdb.time

__all__ = [
    "APP_NAME",
    "DB_NAME",
    "DRUM",
    "MULTI",
    "NAME_MASK_BYTES",
    "NAME_MASK_START",
    "PERFORMANCE",
    "SCHEMA_VERSION",
    "VOICE",
    "Bound",
    "DuplicateGroup",
    "HiddenSounds",
    "SyxLibrary",
    "SyxMatch",
    "SyxRecord",
    "default_path",
    "full_digest",
    "library_sound_digest",
    "masked_sound",
    "sound_digest",
]

#: The application whose data directory holds the library.
APP_NAME = "tg500ed"

#: The four stored sound kinds, re-exported from the dump layer so an
#: imported record's kind needs no translation on its way into the store.
VOICE = dumps.VOICE
DRUM = dumps.DRUM
PERFORMANCE = dumps.PERFORMANCE
MULTI = dumps.MULTI

#: Pinned name-mask facts, derived from the module that owns the name field.
#: The fingerprint tests and callers read them; the digest paths mask through
#: :class:`tg500.codec.Tg500Codec`, so one derivation answers both.
NAME_MASK_START = dumps.NAME_OFFSET
NAME_MASK_BYTES = dumps.NAME_LENGTH

#: The exact fingerprint: only the name is ignored.  The import planner uses it
#: to decide which destination slot already holds a sound, so a record whose
#: effects were edited must not look like the sound already in a slot.
_CODEC = Tg500Codec()

#: The library's duplicate-check codec: it also ignores the effect settings
#: and reports them as the FX tier, so records that differ only in their
#: effects match as ``fx-only`` duplicates (see :mod:`tg500.codec`).
_LIBRARY_CODEC = Tg500Codec(fx_tier=True)

#: The application's binding: its name, its paths, its codec.
Bound = _syxdb.bind(APP_NAME, _CODEC)


def default_path() -> str:
    """Where the library lives unless ``--db`` says otherwise."""
    return Bound.default_path()


# --- digest helpers ----------------------------------------------------------
#
# The module-level helpers keep their project-side two-argument spelling
# (record, kind) by binding the codec here. The shared library takes the
# codec as a third argument; the tests and call sites call them the old way.


def _record_bytes(record: bytes | Sequence[int], kind: str) -> bytes:
    """One record of ``kind``, exactly the kind's size, or a refusal.

    The shared library validates on its own paths, but the module-level
    helpers are also called directly and must refuse a wrong-sized record or
    an unknown kind with the same kind of refusal the store gives.
    """
    try:
        expected = _CODEC.kinds[kind].record_bytes
    except KeyError as exc:
        raise ValueError(
            f"unknown record kind {kind!r}; known kinds: "
            f"{', '.join(sorted(_CODEC.kinds))}"
        ) from exc
    data = bytes(record)
    if len(data) != expected:
        raise ValueError(f"a {kind} record is {expected} bytes, not {len(data)}")
    return data


def masked_sound(record: bytes | Sequence[int], kind: str) -> bytes:
    """The record with its eight name bytes cleared."""
    data = _record_bytes(record, kind)
    return _syxdb.masked_sound(data, kind, _CODEC)


def sound_digest(record: bytes | Sequence[int], kind: str) -> str:
    """SHA-256 hex over :func:`masked_sound` for one record of ``kind``."""
    data = _record_bytes(record, kind)
    return _syxdb.sound_digest(data, kind, _CODEC)


def library_sound_digest(record: bytes | Sequence[int], kind: str) -> str:
    """The library's duplicate fingerprint: the name and the effects ignored.

    This is the value stored in a library row's ``sound_digest`` column;
    :func:`sound_digest` is the exact one the import planner compares.
    """
    data = _record_bytes(record, kind)
    return _syxdb.sound_digest(data, kind, _LIBRARY_CODEC)


def full_digest(record: bytes | Sequence[int]) -> str:
    """The full-content fingerprint: SHA-256 hex over the raw record."""
    return _syxdb.full_digest(bytes(record))


# --- duplicate groups --------------------------------------------------------


@dataclass(frozen=True)
class DuplicateGroup(_syxdb.DuplicateGroup):
    """Rows sharing one kind and sound fingerprint, and their survivor.

    The library's group, with :meth:`with_tiers` defaulting to the bound
    codec so the project's no-argument call sites keep working. The tier
    logic itself is the library's.
    """

    def with_tiers(
        self, codec: _syxdb.RecordCodec | None = None
    ) -> tuple[tuple[SyxRecord, str], ...]:
        """Every row with its tier against ``best``, the survivor first."""
        return super().with_tiers(_LIBRARY_CODEC if codec is None else codec)


# --- hidden sounds -----------------------------------------------------------


#: The hidden-sound index is the shared store's; tg500ed builds it with the
#: exact codec (only the name ignored), so a record whose effects differ from
#: a hidden row still imports.
HiddenSounds = _syxdb.HiddenSounds


# --- store -------------------------------------------------------------------


class SyxLibrary:
    """The store, as tg500ed's call sites know it.

    Delegating to the library's :class:`~vinsynlib.syxdb.SyxLibrary`, with
    the two facts the shared class cannot know supplied here: the default
    path beside this application's favourites, and the codec that answers
    its record questions. A missing id reads as ``None`` rather than raising
    :class:`KeyError`, and duplicate groups carry the bound codec so their
    tiers can be read without passing one at every call site.

    The wrapper spells its surface explicitly -- every method a call site
    uses is written out here, and there is no ``__getattr__`` fallback. That
    keeps ``hasattr`` truthful, keeps a typo a typo, and keeps mypy's view of
    the class the same as its runtime behaviour; a method the shared store
    grows is added here deliberately, the way the binding itself was.
    """

    def __init__(
        self, path: str | None = None, *, codec: _syxdb.RecordCodec | None = None
    ) -> None:
        self.codec = _LIBRARY_CODEC if codec is None else codec
        self._store = _syxdb.SyxLibrary(
            default_path() if path is None else path, codec=self.codec
        )

    @property
    def shared(self) -> _syxdb.SyxLibrary:
        """The shared store, for shared functions that take it
        (``vinsynlib.syxdb.clear_library``)."""
        return self._store

    @property
    def path(self) -> str:
        """The file this store opened."""
        return self._store.path

    def close(self) -> None:
        self._store.close()

    def __enter__(self) -> SyxLibrary:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def backup_to(
        self,
        destination: str | os.PathLike[str],
        *,
        companions: Sequence[str | os.PathLike[str]] = (),
        force: bool = False,
    ) -> list[tuple[Path, Path]]:
        """Copy the store and named companions through the shared backup."""
        return self._store.backup_to(destination, companions=companions, force=force)

    @contextlib.contextmanager
    def transaction(self) -> Iterator[None]:
        """Run a multi-row operation under the lock, committed once."""
        with self._store.transaction():
            yield

    # --- writing ----------------------------------------------------------

    def insert_record(  # noqa: PLR0913 -- the provenance is the signature
        self,
        record: bytes | Sequence[int],
        *,
        kind: str,
        source_kind: str = "",
        source_path: str = "",
        source_slot: int | None = None,
        source_label: str = "",
        name: str | None = None,
        favourite: bool = False,
        rating: int = 0,
        tags: str = "",
        note: str = "",
    ) -> int:
        """Store one record of ``kind`` and return its new row id."""
        return self._store.insert_record(
            record,
            kind=kind,
            source_kind=source_kind,
            source_path=source_path,
            source_slot=source_slot,
            source_label=source_label,
            name=name,
            favourite=favourite,
            rating=rating,
            tags=tags,
            note=note,
        )

    def set_record(
        self,
        record_id: int,
        record: bytes | Sequence[int],
        *,
        kind: str | None = None,
        name: str | None = None,
    ) -> None:
        """Replace one row's bytes and recompute its derived keys."""
        self._store.set_record(record_id, record, kind=kind, name=name)

    def reindex(self) -> int:
        """Recompute every row's digests through the shared store.

        Digests only; names and annotations no longer change. Returns the
        number of rows visited.
        """
        return self._store.reindex()

    def clear_records(self) -> int:
        """Delete every row, active and hidden, and return how many went."""
        return self._store.clear_records()

    # --- reading ----------------------------------------------------------

    def get(self, record_id: int) -> SyxRecord | None:
        """One row by id, or ``None`` when the library has no such row."""
        try:
            return self._store.get(record_id)
        except KeyError:
            return None

    def find_matches(self, record: bytes | Sequence[int], kind: str) -> list[SyxMatch]:
        """Active rows of ``kind`` that are the same sound as ``record``."""
        return self._store.find_matches(record, kind=kind)

    # --- hiding -----------------------------------------------------------
    #
    # Hiding is the shared store's soft ``active`` flag: the row keeps its id,
    # provenance, annotations and linked sample assets, and only leaves the
    # default views.  It is the reversible alternative to erasing a row that
    # an import could bring straight back.

    def hide(self, record_id: int) -> bool:
        """Hide one row, returning whether it was active before."""
        return self._store.hide(record_id)

    def restore(self, record_id: int) -> bool:
        """Show a hidden row again, returning whether it was hidden before."""
        return self._store.restore(record_id)

    def list_hidden(self, *, kind: str | None = None) -> list[SyxRecord]:
        """Hidden rows only, in id order."""
        return self._store.list_hidden(kind=kind)

    def hidden_sounds(self, *, kind: str | None = None) -> HiddenSounds:
        """An index of the hidden rows, built with the exact codec.

        The exact codec is essential: only the name is ignored, unlike the
        duplicate policy, so a record whose effects differ still imports.
        """
        return self._store.hidden_sounds(kind=kind, codec=_CODEC)

    def list_records(  # noqa: PLR0913 -- one keyword per filter is the API
        self,
        *,
        kind: str | None = None,
        search: str | None = None,
        favourites: bool | None = None,
        rating_equal: int | None = None,
        rating_at_least: int | None = None,
        order: str = "id",
        inactive: bool = False,
        hidden_only: bool = False,
    ) -> list[SyxRecord]:
        """Rows matching every given filter, in the requested order.

        ``hidden_only`` lists the hidden rows alone, whatever ``inactive``
        says, and every other filter still applies.
        """
        return self._store.list_records(
            kind=kind,
            search=search,
            favourites=favourites,
            rating_equal=rating_equal,
            rating_at_least=rating_at_least,
            order=order,
            inactive=inactive,
            hidden_only=hidden_only,
        )

    def search(  # noqa: PLR0913 -- the filters mirror list_records
        self,
        pattern: str,
        *,
        kind: str | None = None,
        favourites: bool | None = None,
        rating_equal: int | None = None,
        rating_at_least: int | None = None,
        order: str = "id",
        inactive: bool = False,
        hidden_only: bool = False,
    ) -> list[SyxRecord]:
        """Rows whose real name matches ``pattern``, in the requested order."""
        return self.list_records(
            kind=kind,
            search=pattern,
            favourites=favourites,
            rating_equal=rating_equal,
            rating_at_least=rating_at_least,
            order=order,
            inactive=inactive,
            hidden_only=hidden_only,
        )

    def count(self, *, kind: str | None = None, inactive: bool = False) -> int:
        """How many rows exist, active ones by default."""
        return self._store.count(kind=kind, inactive=inactive)

    def duplicate_groups(
        self, *, kind: str | None = None, inactive: bool = False
    ) -> list[DuplicateGroup]:
        """Stored rows whose sound digest is shared, one group each.

        The library's own groups, wrapped so :meth:`DuplicateGroup.with_tiers`
        keeps its no-argument spelling at the project's call sites.
        """
        return [
            DuplicateGroup(
                digest=group.digest,
                kind=group.kind,
                best=group.best,
                others=group.others,
            )
            for group in self._store.duplicate_groups(kind=kind, inactive=inactive)
        ]

    # --- annotations ------------------------------------------------------

    def set_favourite(self, record_id: int, favourite: bool = True) -> None:
        self._store.set_favourite(record_id, favourite)

    def toggle_favourite(self, record_id: int) -> bool:
        return self._store.toggle_favourite(record_id)

    def set_rating(self, record_id: int, stars: int) -> None:
        self._store.set_rating(record_id, stars)

    def set_tags(self, record_id: int, tags: str) -> None:
        self._store.set_tags(record_id, tags)

    def set_note(self, record_id: int, note: str) -> None:
        self._store.set_note(record_id, note)

    def set_active(self, record_id: int, active: bool) -> None:
        self._store.set_active(record_id, active)

    def discard(self, record_id: int, *, merge_into: int | None = None) -> None:
        """Delete one row, optionally merging its annotations into a survivor."""
        self._store.discard(record_id, merge_into=merge_into)

    # --- rendering --------------------------------------------------------

    def display_names(self, rows: Sequence[SyxRecord]) -> dict[int, str]:
        """Real names, suffixing only exact, case-sensitive name duplicates."""
        groups: dict[str, list[SyxRecord]] = {}
        for row in rows:
            groups.setdefault(row.name, []).append(row)
        names: dict[int, str] = {}
        for group in groups.values():
            ordered = sorted(group, key=lambda row: row.id)
            for rank, row in enumerate(ordered, start=1):
                names[row.id] = f"{row.name} #{rank}" if len(ordered) > 1 else row.name
        return names
