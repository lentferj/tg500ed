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
import sqlite3
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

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

#: Names the digest scheme the stored ``sound_digest`` column was computed
#: under.  The shared schema cannot tell that a codec mask changed, so the
#: wrapper records the scheme in ``library_meta`` and re-indexes once when a
#: library written under an older scheme is opened.
_DIGEST_SCHEME_KEY = "tg500_digest_scheme"
_DIGEST_SCHEME = "fx-tier-1"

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


class HiddenSounds:
    """The hidden rows, indexed by exact sound, for import-time lookups.

    A hidden row is a decision: the user does not want that sound in the
    normal views.  An import must not undo it by inserting the same sound
    again, so the ingest asks this index before it applies the duplicate
    policy.  The test is deliberately stricter than the policy's: only the
    name is ignored, so a record whose effects or any other parameter differ
    is a different sound and still imports.  Active rows are never in the
    index; :meth:`SyxLibrary.find_matches` already covers them.
    """

    def __init__(self, rows: Sequence[SyxRecord]) -> None:
        self._by_sound: dict[tuple[str, str], list[SyxRecord]] = {}
        for row in rows:
            try:
                key = (row.kind, sound_digest(row.record, row.kind))
            except ValueError:
                continue  # an unreadable stored row can match nothing
            self._by_sound.setdefault(key, []).append(row)

    def __len__(self) -> int:
        return sum(len(rows) for rows in self._by_sound.values())

    def find(self, record: bytes | Sequence[int], kind: str) -> list[SyxRecord]:
        """Hidden rows of ``kind`` holding exactly this sound, in id order."""
        key = (kind, sound_digest(record, kind))
        return sorted(self._by_sound.get(key, ()), key=lambda row: row.id)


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
        self._ensure_digest_scheme()

    def _ensure_digest_scheme(self) -> None:
        """Re-index once when the stored digests predate the FX tier.

        Only the library's own FX-tier codec is migrated; a caller-supplied
        codec keeps whatever digests it computes.  The marker lives in
        ``library_meta`` through the store's connection (guarded, like
        :meth:`clear_records`); where that is not reachable, or the file is
        read-only, the library is left as it is.
        """
        if not getattr(self.codec, "fx_tier", False):
            return
        connection = getattr(self._store, "_db", None)
        if connection is None or not callable(getattr(connection, "execute", None)):
            return
        try:
            row = connection.execute(
                "SELECT value FROM library_meta WHERE key = ?",
                (_DIGEST_SCHEME_KEY,),
            ).fetchone()
            if row is not None and str(row[0]) == _DIGEST_SCHEME:
                return
            if self._store.count(inactive=True):
                self.reindex()
            with self._store.transaction():
                connection.execute(
                    "INSERT OR REPLACE INTO library_meta (key, value) "
                    "VALUES (?, ?)",
                    (_DIGEST_SCHEME_KEY, _DIGEST_SCHEME),
                )
        except sqlite3.Error:
            return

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
        """Recompute every row's digests after a codec mask change.

        The shared schema did not move, so opening the file cannot tell that
        a mask changed.  This walks every row through ``set_record``, which
        recomputes the name, both digests and the full digest in one
        transaction.  Returns the number of rows visited.
        """
        rows = self._store.list_records(order="id", inactive=True)
        with self._store.transaction():
            for row in rows:
                self._store.set_record(row.id, row.record, kind=row.kind)
        return len(rows)

    def clear_records(self) -> int:
        """Delete every row from the library and return how many went.

        Active and inactive rows are all removed in one transaction. The
        shared store offers no bulk delete, so when its locked connection
        is reachable this runs the one ``DELETE`` on it inside its
        transaction; only the ``records`` table is emptied, leaving the
        schema and its indexes and the unrelated ``library_meta`` state
        intact. When the store exposes no usable ``_db`` connection --
        the private attribute is guarded rather than assumed -- it falls
        back to listing every row, inactive ones included, and discarding
        each one under the store's transaction, reaching the same end
        state through the public surface only.
        """
        connection = getattr(self._store, "_db", None)
        if connection is not None and callable(
            getattr(connection, "execute", None)
        ):
            with self._store.transaction():
                result = connection.execute("DELETE FROM records")
            return int(result.rowcount)
        rows = list(self._store.list_records(inactive=True))
        transaction = getattr(self._store, "transaction", None)
        context = (
            transaction()
            if callable(transaction)
            else contextlib.nullcontext()
        )
        with context:
            for row in rows:
                self._store.discard(getattr(row, "id", row))
        return len(rows)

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

    def hide(self, record_id: int) -> None:
        """Hide one row from the normal views; nothing else changes."""
        self._store.set_active(record_id, False)

    def restore(self, record_id: int) -> None:
        """Show a hidden row again, with its id and annotations intact."""
        self._store.set_active(record_id, True)

    def list_hidden(self, *, kind: str | None = None) -> list[SyxRecord]:
        """Hidden rows only, in id order."""
        return [
            row
            for row in self._store.list_records(
                kind=kind, order="id", inactive=True
            )
            if not row.active
        ]

    def hidden_sounds(self, *, kind: str | None = None) -> HiddenSounds:
        """An index of the hidden rows, to ask "was this sound hidden?"."""
        return HiddenSounds(self.list_hidden(kind=kind))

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
    ) -> list[SyxRecord]:
        """Rows matching every given filter, in the requested order."""
        return self._store.list_records(
            kind=kind,
            search=search,
            favourites=favourites,
            rating_equal=rating_equal,
            rating_at_least=rating_at_least,
            order=order,
            inactive=inactive,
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
                names[row.id] = (
                    f"{row.name} #{rank}" if len(ordered) > 1 else row.name
                )
        return names
