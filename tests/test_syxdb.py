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

"""The bound store: insert, search, duplicate tiers, annotations, refusal.

:mod:`tg500.syxdb` is a thin binding, so these tests spend most of their
effort on the facts the binding owns -- the application name, the default
path, the four kinds and the codec that answers for them -- and on the
behaviour call sites rely on: a row that round-trips, a name-derived label,
duplicate tiers computed without a codec argument, and a file this build
must refuse rather than migrate by guesswork.

Every store is an explicit temporary file. The real application data
directory, the unit and MIDI are never touched, and every name is invented.
"""

from __future__ import annotations

import contextlib
import hashlib
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from tg500 import dumps, syxdb
from tg500.codec import Tg500Codec
from vinsynlib import syxdb as shared

ALL_KINDS = ("voice", "drum", "performance", "multi")


def width(kind: str) -> int:
    """The dump table's payload width for ``kind``."""
    for candidate, length in dumps.FORMATS.values():
        if candidate == kind and length is not None:
            return length
    raise AssertionError(f"no width for {kind!r}")


def record(kind: str = "voice", name: str = "Alpha") -> bytes:
    """A synthetic record of ``kind`` carrying an invented name."""
    data = bytearray((index * 7 + 3) & 0x7F for index in range(width(kind)))
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def changed(data: bytes, index: int = 0) -> bytes:
    """The same record with one bit toggled outside the name field."""
    variant = bytearray(data)
    variant[index] ^= 0x01
    return bytes(variant)


def row_of(library: syxdb.SyxLibrary, record_id: int) -> syxdb.SyxRecord:
    """One row that the test has just written, refusing a ``None``."""
    row = library.get(record_id)
    assert row is not None
    return row


@pytest.fixture
def library(tmp_path: Path) -> Iterator[syxdb.SyxLibrary]:
    store = syxdb.SyxLibrary(str(tmp_path / "library.db"))
    try:
        yield store
    finally:
        store.close()


# --- binding facts -----------------------------------------------------------


def test_application_name_is_the_console_script_name() -> None:
    assert syxdb.APP_NAME == "tg500ed"


def test_default_path_is_the_shared_store_beside_favourites() -> None:
    assert syxdb.default_path() == shared.default_path("tg500ed")
    assert syxdb.default_path().endswith(shared.DB_NAME)


def test_kind_vocabulary_is_the_dump_layer_vocabulary() -> None:
    assert syxdb.VOICE == dumps.VOICE
    assert syxdb.DRUM == dumps.DRUM
    assert syxdb.PERFORMANCE == dumps.PERFORMANCE
    assert syxdb.MULTI == dumps.MULTI
    assert (syxdb.VOICE, syxdb.DRUM, syxdb.PERFORMANCE, syxdb.MULTI) == ALL_KINDS


def test_name_mask_is_pinned_from_the_dump_layer() -> None:
    assert syxdb.NAME_MASK_START == dumps.NAME_OFFSET
    assert syxdb.NAME_MASK_BYTES == dumps.NAME_LENGTH
    assert (syxdb.NAME_MASK_START, syxdb.NAME_MASK_BYTES) == (73, 8)


def test_the_store_uses_the_project_codec(library: syxdb.SyxLibrary) -> None:
    assert isinstance(library.codec, Tg500Codec)
    assert library.path.endswith("library.db")


# --- insert and read ---------------------------------------------------------


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_a_record_round_trips(library: syxdb.SyxLibrary, kind: str) -> None:
    data = record(kind)
    record_id = library.insert_record(data, kind=kind)
    row = library.get(record_id)
    assert row is not None
    assert row.kind == kind
    assert row.record == data


def test_the_name_is_derived_from_the_record(library: syxdb.SyxLibrary) -> None:
    record_id = library.insert_record(record(name="Zebra"), kind=syxdb.VOICE)
    row = library.get(record_id)
    assert row is not None
    assert row.name == "Zebra"
    assert row.name_key == "zebra"


def test_a_derived_name_keeps_its_leading_centring(
    library: syxdb.SyxLibrary,
) -> None:
    record_id = library.insert_record(record(name="  OX"), kind=syxdb.VOICE)
    row = library.get(record_id)
    assert row is not None
    assert row.name == "  OX"


def test_a_supplied_name_is_stripped_at_both_ends(
    library: syxdb.SyxLibrary,
) -> None:
    record_id = library.insert_record(record(), kind=syxdb.VOICE, name="  Given  ")
    row = library.get(record_id)
    assert row is not None
    assert row.name == "Given"


def test_provenance_and_initial_annotations_are_kept(
    library: syxdb.SyxLibrary,
) -> None:
    record_id = library.insert_record(
        record(),
        kind=syxdb.VOICE,
        source_kind="file",
        source_path="/invented/library.syx",
        source_slot=3,
        source_label="invented bank",
        favourite=True,
        rating=4,
        tags="warm",
        note="invented note",
    )
    row = library.get(record_id)
    assert row is not None
    assert (row.source_kind, row.source_path, row.source_slot) == (
        "file",
        "/invented/library.syx",
        3,
    )
    assert row.source_label == "invented bank"
    assert (row.favourite, row.rating, row.tags, row.note) == (
        True,
        4,
        "warm",
        "invented note",
    )


def test_an_unknown_id_reads_as_none(library: syxdb.SyxLibrary) -> None:
    assert library.get(999) is None


def test_digests_are_the_bound_codec_digests(library: syxdb.SyxLibrary) -> None:
    data = record()
    record_id = library.insert_record(data, kind=syxdb.VOICE)
    row = library.get(record_id)
    assert row is not None
    assert row.sound_digest == syxdb.library_sound_digest(data, syxdb.VOICE)
    assert row.full_digest == syxdb.full_digest(data)
    assert row.extra_digest == ""


def test_sound_digest_refuses_a_wrong_width() -> None:
    with pytest.raises(ValueError, match="a voice record is 206 bytes"):
        syxdb.sound_digest(record()[:-1], syxdb.VOICE)


def test_masked_sound_refuses_setup_as_a_library_kind() -> None:
    with pytest.raises(ValueError, match="unknown record kind 'setup'"):
        syxdb.masked_sound(bytes(288), dumps.SETUP)


def test_full_digest_hashes_every_byte() -> None:
    data = record()
    assert syxdb.full_digest(data) == hashlib.sha256(data).hexdigest()


def test_the_store_is_a_context_manager(tmp_path: Path) -> None:
    path = str(tmp_path / "context.db")
    with syxdb.SyxLibrary(path) as store:
        store.insert_record(record(), kind=syxdb.VOICE)
        assert store.count() == 1
    # Closing is explicit and idempotent after the block.
    store.close()
    store.close()


def test_the_transaction_helper_wraps_one_commit(tmp_path: Path) -> None:
    store = syxdb.SyxLibrary(str(tmp_path / "transaction.db"))
    try:
        with store.transaction():
            store.insert_record(record(), kind=syxdb.VOICE)
        assert store.count() == 1
        with pytest.raises(RuntimeError, match="boom"), store.transaction():
            raise RuntimeError("boom")
        assert store.count() == 1
    finally:
        store.close()


def test_insert_refuses_a_wrong_width(library: syxdb.SyxLibrary) -> None:
    with pytest.raises(ValueError, match="a voice record is 206 bytes"):
        library.insert_record(record()[:-1], kind=syxdb.VOICE)


def test_insert_refuses_setup_as_a_library_kind(library: syxdb.SyxLibrary) -> None:
    setup = bytes(288)
    with pytest.raises(ValueError, match="unknown record kind 'setup'"):
        library.insert_record(setup, kind=dumps.SETUP)


def test_an_unknown_kind_is_refused(library: syxdb.SyxLibrary) -> None:
    with pytest.raises(ValueError, match="unknown record kind"):
        library.insert_record(record(), kind="not-a-kind")


def test_a_bad_rating_on_insert_changes_nothing(library: syxdb.SyxLibrary) -> None:
    with pytest.raises(ValueError, match="outside 0-5"):
        library.insert_record(record(), kind=syxdb.VOICE, rating=6)
    assert library.count() == 0


# --- search and filters ------------------------------------------------------


def test_search_is_case_insensitive(library: syxdb.SyxLibrary) -> None:
    library.insert_record(record(name="Alpha"), kind=syxdb.VOICE)
    library.insert_record(record(name="Beta"), kind=syxdb.VOICE)
    rows = library.search("alp")
    assert [row.name for row in rows] == ["Alpha"]


def test_search_reads_the_real_name_not_the_annotations(
    library: syxdb.SyxLibrary,
) -> None:
    record_id = library.insert_record(record(name="Alpha"), kind=syxdb.VOICE)
    library.set_tags(record_id, "beta")
    library.set_note(record_id, "beta")
    assert library.search("beta") == []


def test_search_refuses_an_invalid_expression(library: syxdb.SyxLibrary) -> None:
    with pytest.raises(ValueError, match="not a valid regular expression"):
        library.search("[")


def test_list_filters_by_kind(library: syxdb.SyxLibrary) -> None:
    library.insert_record(record("voice", "Alpha"), kind=syxdb.VOICE)
    library.insert_record(record("drum", "Alpha"), kind=syxdb.DRUM)
    assert library.count(kind=syxdb.VOICE) == 1
    assert [row.kind for row in library.list_records(kind=syxdb.DRUM)] == [syxdb.DRUM]


def test_list_filters_by_favourite_and_rating(library: syxdb.SyxLibrary) -> None:
    first = library.insert_record(record(name="Alpha"), kind=syxdb.VOICE)
    second = library.insert_record(record(name="Beta"), kind=syxdb.VOICE)
    library.set_favourite(first)
    library.set_rating(second, 5)
    assert [row.id for row in library.list_records(favourites=True)] == [first]
    assert [row.id for row in library.list_records(rating_at_least=4)] == [second]
    assert [row.id for row in library.list_records(rating_equal=0)] == [first]


def test_list_orders_are_the_shared_store_orders(library: syxdb.SyxLibrary) -> None:
    library.insert_record(record(name="Alpha"), kind=syxdb.VOICE)
    library.insert_record(record(name="Beta"), kind=syxdb.VOICE)
    assert [row.name for row in library.list_records(order="name")] == [
        "Alpha",
        "Beta",
    ]
    with pytest.raises(ValueError, match="is not an order"):
        library.list_records(order="sideways")


# --- annotations -------------------------------------------------------------


def test_favourite_and_toggle(library: syxdb.SyxLibrary) -> None:
    record_id = library.insert_record(record(), kind=syxdb.VOICE)
    library.set_favourite(record_id)
    assert row_of(library, record_id).favourite is True
    assert library.toggle_favourite(record_id) is False
    assert row_of(library, record_id).favourite is False


def test_rating_and_its_bounds(library: syxdb.SyxLibrary) -> None:
    record_id = library.insert_record(record(), kind=syxdb.VOICE)
    library.set_rating(record_id, 4)
    assert row_of(library, record_id).rating == 4
    for bad in (-1, 6):
        with pytest.raises(ValueError, match="outside 0-5"):
            library.set_rating(record_id, bad)
    assert row_of(library, record_id).rating == 4


def test_tags_and_note_are_independent(library: syxdb.SyxLibrary) -> None:
    record_id = library.insert_record(record(), kind=syxdb.VOICE)
    library.set_tags(record_id, "warm")
    library.set_note(record_id, "invented")
    row = row_of(library, record_id)
    assert (row.tags, row.note) == ("warm", "invented")


def test_hiding_a_row_filters_lists_but_keeps_it_readable(
    library: syxdb.SyxLibrary,
) -> None:
    record_id = library.insert_record(record(), kind=syxdb.VOICE)
    library.set_active(record_id, False)
    assert library.count() == 0
    assert library.list_records() == []
    assert [row.id for row in library.list_records(inactive=True)] == [record_id]
    assert row_of(library, record_id).active is False


def test_discard_removes_the_row(library: syxdb.SyxLibrary) -> None:
    record_id = library.insert_record(record(), kind=syxdb.VOICE)
    library.discard(record_id)
    assert library.count() == 0
    assert library.get(record_id) is None


def test_discard_refuses_a_missing_row(library: syxdb.SyxLibrary) -> None:
    with pytest.raises(KeyError):
        library.discard(999)


def test_discard_can_merge_annotations_into_a_survivor(
    library: syxdb.SyxLibrary,
) -> None:
    survivor = library.insert_record(record(name="Keep"), kind=syxdb.VOICE)
    doomed = library.insert_record(record(name="Drop"), kind=syxdb.VOICE)
    library.set_rating(survivor, 2)
    library.set_rating(doomed, 5)
    library.set_favourite(doomed)
    library.set_tags(doomed, "warm")
    library.set_note(doomed, "invented")
    library.discard(doomed, merge_into=survivor)
    row = row_of(library, survivor)
    assert (row.rating, row.favourite, row.tags, row.note) == (
        5,
        True,
        "warm",
        "invented",
    )
    assert library.get(doomed) is None


def test_display_names_suffixes_only_duplicates(library: syxdb.SyxLibrary) -> None:
    first = library.insert_record(record(name="Dup"), kind=syxdb.VOICE)
    second = library.insert_record(record(name="Dup"), kind=syxdb.VOICE)
    solo = library.insert_record(record(name="Solo"), kind=syxdb.VOICE)
    rows = library.list_records()
    names = library.display_names(rows)
    assert names[first] == "Dup #1"
    assert names[second] == "Dup #2"
    assert names[solo] == "Solo"
    # The suffix is a render-time view; the stored name never changes.
    assert row_of(library, second).name == "Dup"


def test_display_names_treat_case_variants_as_distinct(
    library: syxdb.SyxLibrary,
) -> None:
    upper_first = library.insert_record(record(name="2600 B"), kind=syxdb.VOICE)
    lower = library.insert_record(record(name="2600 b"), kind=syxdb.VOICE)
    upper_second = library.insert_record(record(name="2600 B"), kind=syxdb.VOICE)

    names = library.display_names(library.list_records())

    assert names[upper_first] == "2600 B #1"
    assert names[upper_second] == "2600 B #2"
    assert names[lower] == "2600 b"


# --- duplicates --------------------------------------------------------------


def test_find_matches_treats_a_rename_as_the_same_sound(
    library: syxdb.SyxLibrary,
) -> None:
    first = library.insert_record(record(name="Alpha"), kind=syxdb.VOICE)
    second = library.insert_record(record(name="Beta"), kind=syxdb.VOICE)
    matches = library.find_matches(record(name="Gamma"), kind=syxdb.VOICE)
    assert [match.row.id for match in matches] == [first, second]
    assert [match.tier for match in matches] == ["full", "full"]
    assert all(match.names_differ for match in matches)


def test_find_matches_reports_an_equal_name(library: syxdb.SyxLibrary) -> None:
    library.insert_record(record(name="Alpha"), kind=syxdb.VOICE)
    matches = library.find_matches(record(name="Alpha"), kind=syxdb.VOICE)
    assert [match.names_differ for match in matches] == [False]


def test_find_matches_ignores_a_real_edit(library: syxdb.SyxLibrary) -> None:
    library.insert_record(record(), kind=syxdb.VOICE)
    assert library.find_matches(changed(record()), kind=syxdb.VOICE) == []


def test_find_matches_refuses_a_wrong_kind(library: syxdb.SyxLibrary) -> None:
    with pytest.raises(ValueError, match="a drum record is 675 bytes"):
        library.find_matches(record(), kind=syxdb.DRUM)


def test_a_duplicate_group_prefers_the_highest_rating(
    library: syxdb.SyxLibrary,
) -> None:
    first = library.insert_record(record(name="Alpha"), kind=syxdb.VOICE)
    second = library.insert_record(record(name="Beta"), kind=syxdb.VOICE)
    third = library.insert_record(record(name="Gamma"), kind=syxdb.VOICE)
    library.set_rating(second, 5)
    groups = library.duplicate_groups()
    assert len(groups) == 1
    group = groups[0]
    assert group.kind == syxdb.VOICE
    assert group.best.id == second
    assert {row.id for row in group.others} == {first, third}


def test_group_tiers_default_to_the_project_codec(
    library: syxdb.SyxLibrary,
) -> None:
    library.insert_record(record(name="Alpha"), kind=syxdb.VOICE)
    library.insert_record(record(name="Beta"), kind=syxdb.VOICE)
    group = library.duplicate_groups()[0]
    assert [tier for _row, tier in group.with_tiers()] == ["full", "full"]


def test_a_single_row_is_not_a_group(library: syxdb.SyxLibrary) -> None:
    library.insert_record(record(), kind=syxdb.VOICE)
    assert library.duplicate_groups() == []


def test_group_can_be_restricted_to_a_kind(library: syxdb.SyxLibrary) -> None:
    library.insert_record(record("voice"), kind=syxdb.VOICE)
    library.insert_record(record("voice"), kind=syxdb.VOICE)
    library.insert_record(record("drum"), kind=syxdb.DRUM)
    library.insert_record(record("drum"), kind=syxdb.DRUM)
    groups = library.duplicate_groups(kind=syxdb.DRUM)
    assert [group.kind for group in groups] == [syxdb.DRUM]


# --- schema fence ------------------------------------------------------------


@contextlib.contextmanager
def _database(path: Path) -> Iterator[sqlite3.Connection]:
    """A connection that commits on success and is always closed.

    ``sqlite3.Connection`` as a context manager commits but does not close,
    and a still-open handle keeps a temporary file from being replaced on
    Windows, where the test matrix also runs.
    """
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


#: The shared columns an adopter's v1 store carried, without ``extra_digest``.
_V1_RECORDS = (
    "CREATE TABLE records ("
    "id INTEGER PRIMARY KEY, kind TEXT NOT NULL, record BLOB NOT NULL, "
    "name TEXT NOT NULL DEFAULT '', name_key TEXT NOT NULL DEFAULT '', "
    "sound_digest TEXT NOT NULL DEFAULT '', "
    "full_digest TEXT NOT NULL DEFAULT '', "
    "source_kind TEXT NOT NULL DEFAULT '', "
    "source_path TEXT NOT NULL DEFAULT '', source_slot INTEGER, "
    "source_label TEXT NOT NULL DEFAULT '', "
    "imported_at REAL NOT NULL DEFAULT 0, "
    "favourite INTEGER NOT NULL DEFAULT 0, "
    "rating INTEGER NOT NULL DEFAULT 0, "
    "tags TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', "
    "active INTEGER NOT NULL DEFAULT 1)"
)


def _columns(path: Path) -> set[str]:
    with _database(path) as connection:
        return {row["name"] for row in connection.execute("PRAGMA table_info(records)")}


def _user_version(path: Path) -> int:
    with _database(path) as connection:
        return int(connection.execute("PRAGMA user_version").fetchone()[0])


def test_a_newer_schema_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "newer.db"
    with _database(path) as connection:
        connection.execute("PRAGMA user_version = 2")
        connection.execute("CREATE TABLE records (id INTEGER PRIMARY KEY)")
    with pytest.raises(RuntimeError, match="written by a newer sysex library"):
        syxdb.SyxLibrary(str(path))


def test_a_versionless_foreign_table_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "foreign.db"
    with _database(path) as connection:
        connection.execute(
            "CREATE TABLE records (id INTEGER PRIMARY KEY, kind TEXT, name TEXT)"
        )
    with pytest.raises(RuntimeError, match="no schema stamp"):
        syxdb.SyxLibrary(str(path))


def test_an_adopter_v1_store_is_migrated_with_the_codec(tmp_path: Path) -> None:
    path = tmp_path / "v1.db"
    data = record(name="Alpha")
    with _database(path) as connection:
        connection.execute(_V1_RECORDS)
        connection.execute(
            "INSERT INTO records "
            "(kind, record, name, name_key, sound_digest, full_digest) "
            "VALUES (?, ?, 'Alpha', 'alpha', 'stale', 'stale')",
            (syxdb.VOICE, data),
        )
        connection.execute("PRAGMA user_version = 1")
    store = syxdb.SyxLibrary(str(path))
    try:
        row = store.get(1)
    finally:
        store.close()
    assert row is not None
    assert row.sound_digest == syxdb.library_sound_digest(data, syxdb.VOICE)
    assert row.extra_digest == ""
    assert "extra_digest" in _columns(path)
    assert _user_version(path) == shared.SCHEMA_VERSION


def test_a_v1_store_with_an_undeclared_kind_is_refused_whole(
    tmp_path: Path,
) -> None:
    path = tmp_path / "v1-foreign-kind.db"
    with _database(path) as connection:
        connection.execute(_V1_RECORDS)
        connection.execute(
            "INSERT INTO records (kind, record) VALUES ('setup', ?)",
            (bytes(288),),
        )
        connection.execute("PRAGMA user_version = 1")
    with pytest.raises(RuntimeError, match="does not declare"):
        syxdb.SyxLibrary(str(path))
    # The refusal wrote nothing: the file is still the v1 shape.
    assert "extra_digest" not in _columns(path)
    assert _user_version(path) == 1


# --- effects-only duplicates (the library's FX tier) ------------------------

#: An effect1 parameter byte of a voice (inside the effect block), and a
#: reserved byte that is not an effect setting.
_FX_BYTE = 17
_RESERVED_BYTE = 0


def _fx_variant(data: bytes) -> bytes:
    return changed(data, _FX_BYTE)


def test_a_record_differing_only_in_effects_is_an_fx_only_match(
    library: syxdb.SyxLibrary,
) -> None:
    stored = record("voice", "Vespa")
    row_id = library.insert_record(stored, kind="voice")
    matches = library.find_matches(_fx_variant(stored), kind="voice")
    assert [(m.row.id, m.tier) for m in matches] == [(row_id, "fx-only")]


def test_an_effects_variant_that_is_also_renamed_is_still_fx_only(
    library: syxdb.SyxLibrary,
) -> None:
    stored = record("voice", "Vespa")
    library.insert_record(stored, kind="voice")
    variant = bytearray(_fx_variant(stored))
    variant[dumps.NAME_SLICE] = dumps.encode_name("Vespa 2")
    (match,) = library.find_matches(bytes(variant), kind="voice")
    assert (match.tier, match.names_differ) == ("fx-only", True)


def test_a_change_outside_the_effects_is_not_a_duplicate(
    library: syxdb.SyxLibrary,
) -> None:
    stored = record("voice", "Vespa")
    library.insert_record(stored, kind="voice")
    # Reserved bytes are not effect settings: still a different sound.
    assert library.find_matches(changed(stored, _RESERVED_BYTE), kind="voice") == []
    # ... as is a real parameter outside the effect block (bulk 81).
    assert library.find_matches(changed(stored, 81), kind="voice") == []


def test_policies_decide_an_effects_only_variant(library: syxdb.SyxLibrary) -> None:
    from vinsynlib.syxdb import Ask, DuplicatePolicy, Insert, Skip, apply_policy

    stored = record("voice", "Vespa")
    library.insert_record(stored, kind="voice")
    matches = library.find_matches(_fx_variant(stored), kind="voice")

    # "Skip all duplicates of the same sound" refuses the variant ...
    assert isinstance(apply_policy(matches, DuplicatePolicy.DISCARD_SOUND), Skip)
    # ... "Skip 100% duplicates" and "without checking" keep it, and the
    # per-duplicate policy asks, showing the fx-only tier.
    assert isinstance(apply_policy(matches, DuplicatePolicy.DISCARD_FULL), Insert)
    assert isinstance(apply_policy(matches, DuplicatePolicy.BYPASS), Insert)
    assert isinstance(apply_policy(matches, DuplicatePolicy.PER_HIT), Ask)


def test_duplicate_groups_tier_an_effects_variant_as_fx_only(
    library: syxdb.SyxLibrary,
) -> None:
    stored = record("voice", "Vespa")
    first = library.insert_record(stored, kind="voice")
    second = library.insert_record(_fx_variant(stored), kind="voice")
    (group,) = library.duplicate_groups()
    assert {row.id for row, _tier in group.with_tiers()} == {first, second}
    assert sorted(tier for _row, tier in group.with_tiers()) == ["full", "fx-only"]


def test_the_planner_digest_stays_exact_about_effects() -> None:
    """The planner decides which slot already holds a sound; effects count."""
    stored = record("voice", "Vespa")
    variant = _fx_variant(stored)
    assert syxdb.sound_digest(stored, "voice") != syxdb.sound_digest(variant, "voice")
    assert syxdb.library_sound_digest(stored, "voice") == syxdb.library_sound_digest(
        variant, "voice"
    )


def test_a_library_from_before_the_fx_tier_is_reindexed_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = str(tmp_path / "old.db")
    stored = record("voice", "Vespa")
    variant = _fx_variant(stored)
    # Written under the exact (pre-FX-tier) codec: no migration marker.
    with syxdb.SyxLibrary(path, codec=Tg500Codec()) as old:
        first = old.insert_record(stored, kind="voice")
        second = old.insert_record(variant, kind="voice")
        assert row_of(old, first).sound_digest != row_of(old, second).sound_digest

    calls: list[int] = []
    original = syxdb.SyxLibrary.reindex

    def counting(self: syxdb.SyxLibrary) -> int:
        count = original(self)
        calls.append(count)
        return count

    monkeypatch.setattr(syxdb.SyxLibrary, "reindex", counting)
    with syxdb.SyxLibrary(path) as migrated:
        assert calls == [2]
        assert row_of(migrated, first).sound_digest == row_of(
            migrated, second
        ).sound_digest
        assert [m.tier for m in migrated.find_matches(variant, kind="voice")] == [
            "fx-only",
            "full",
        ]
    # A second open finds the marker and leaves the digests alone.
    with syxdb.SyxLibrary(path) as again:
        assert len(again.list_records()) == 2
    assert calls == [2]


def test_a_fresh_library_is_marked_without_a_reindex(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    monkeypatch.setattr(
        syxdb.SyxLibrary, "reindex", lambda self: calls.append(1) or 0
    )
    path = str(tmp_path / "fresh.db")
    with syxdb.SyxLibrary(path):
        pass
    with syxdb.SyxLibrary(path):
        pass
    assert calls == []
