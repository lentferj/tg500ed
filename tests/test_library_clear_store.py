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
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for
# more details.
#
# You should have received a copy of the GNU General Public License along
# with this program. If not, see <https://www.gnu.org/licenses/>.

"""Clear and unlink primitives on the library and wave-asset stores.

Clearing empties a store's rows and reports how many went, unlinking
removes only one record's links (optionally only one role's), and both
leave the database reopenable and every file outside it untouched.
Every store is an explicit temporary file; no device or MIDI port is
involved.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from tg500 import dumps, messages, syxdb, waveassets, wvall

_ZERO_ASSET_STATS = {"samples": 0, "keymaps": 0, "sets": 0, "links": 0}

_ZERO_WAVE_TABLES = {
    "sample_data": 0,
    "sample_keymap": 0,
    "wave_set": 0,
    "wave_set_sample": 0,
    "wave_set_waveform": 0,
    "record_wave_set": 0,
}


# --- synthetic library records ------------------------------------------------


def _record_width(kind: str) -> int:
    """The dump table's payload width for ``kind``."""
    for candidate, length in dumps.FORMATS.values():
        if candidate == kind and length is not None:
            return length
    raise AssertionError(f"no width for {kind!r}")


def _library_record(kind: str = "voice", name: str = "Alpha") -> bytes:
    """A synthetic record of ``kind`` carrying an invented name."""
    data = bytearray((index * 7 + 3) & 0x7F for index in range(_record_width(kind)))
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


# --- synthetic wave sources ---------------------------------------------------
#
# Trimmed copies of the builders in tests/test_waveassets.py: a small
# SY85WVALL image with one waveform holding two samples, behind a voice
# bulk frame that references user RAM.

_WORDS: tuple[int, ...] = (100, -100, 200, -200) + (0,) * 252 + (300, -300, 400, -400)


def _hml(value: int) -> bytes:
    return bytes(((value >> 16) & 0x7F, (value >> 8) & 0xFF, value & 0xFF))


def _mlh(value: int) -> bytes:
    return bytes(((value >> 8) & 0xFF, value & 0xFF, (value >> 16) & 0x7F))


def _wave_sample_record(
    org: int,
    *,
    base: int,
    loop_start: int,
    loop_end: int,
    frames: int,
) -> bytes:
    raw = bytearray(wvall.SAMPLE_RECORD_LENGTH)
    raw[0] = 0x17
    raw[1] = 0x55
    raw[2] = org
    pitch = wvall.key_code(org) + 125
    raw[4:6] = pitch.to_bytes(2, "big")
    assert base % 256 == 0
    raw[6:8] = (base >> 8).to_bytes(2, "big")
    raw[8:11] = _hml(base + loop_start - 1)
    raw[11:14] = _mlh(base + loop_end)
    raw[14:17] = _hml(base + frames - 1)
    raw[17:29] = bytes.fromhex("0200013f000000283f3fff00")
    return bytes(raw)


def _image(*, name: bytes = b"Test 1  ") -> bytes:
    """A small SY85WVALL image with one waveform holding two samples."""
    data = bytearray(wvall.PCM_OFFSET)
    data[:9] = b"SY85WVALL"
    data[wvall.WAVE_NAME_OFFSET : wvall.WAVE_NAME_OFFSET + 8] = name
    data[wvall.SAMPLE_FLAG_OFFSET : wvall.SAMPLE_FLAG_OFFSET + 2] = b"\x01\x01"
    runtime = wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET
    data[wvall.WAVE_TABLE_OFFSET : wvall.WAVE_TABLE_OFFSET + 2] = runtime.to_bytes(
        2, "big"
    )
    records = (
        _wave_sample_record(48, base=0x000, loop_start=1, loop_end=3, frames=4),
        _wave_sample_record(72, base=0x100, loop_start=5, loop_end=7, frames=4),
    )
    for index, record in enumerate(records):
        start = wvall.SAMPLE_TABLE_OFFSET + index * wvall.SAMPLE_RECORD_LENGTH
        data[start : start + wvall.SAMPLE_RECORD_LENGTH] = record
    pcm = b"".join(word.to_bytes(2, "big", signed=True) for word in _WORDS)
    return bytes(data) + pcm


def _voice_payload() -> bytes:
    length = dumps.FORMATS[dumps.FMT_VOICE][1]
    assert length is not None
    payload = bytearray(length)
    payload[119] = 3  # the user-RAM wave bank
    return bytes(payload)


def _source(path: Path, *, image: bytes | None = None) -> Path:
    """Write a voice bulk frame, followed by an optional WVALL image."""
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, _voice_payload())
    path.write_bytes(frame + (_image() if image is None else image))
    return path


def _capture_two_sets(
    store: waveassets.WaveAssetStore, tmp_path: Path
) -> tuple[waveassets.StoredWaveSet, waveassets.StoredWaveSet, Path, Path]:
    """Capture two distinct sets (same payloads, different waveform name)."""
    first = _source(tmp_path / "one" / "set.G01")
    other = _source(tmp_path / "two" / "set.G01", image=_image(name=b"Other   "))
    captured = store.capture_source(first, period_ns=22675)
    renamed = store.capture_source(other, period_ns=22675)
    assert captured is not None and renamed is not None
    assert renamed.id != captured.id
    return captured, renamed, first, other


def _wave_table_counts(path: Path) -> dict[str, int]:
    """Row counts of every wave-asset table, read through a fresh connection."""
    queries = {
        "sample_data": "SELECT COUNT(*) FROM sample_data",
        "sample_keymap": "SELECT COUNT(*) FROM sample_keymap",
        "wave_set": "SELECT COUNT(*) FROM wave_set",
        "wave_set_sample": "SELECT COUNT(*) FROM wave_set_sample",
        "wave_set_waveform": "SELECT COUNT(*) FROM wave_set_waveform",
        "record_wave_set": "SELECT COUNT(*) FROM record_wave_set",
    }
    connection = sqlite3.connect(path)
    try:
        return {
            table: int(connection.execute(query).fetchone()[0])
            for table, query in queries.items()
        }
    finally:
        connection.close()


# --- SyxLibrary.clear_records -------------------------------------------------


def test_clear_records_removes_active_and_inactive_and_reports_count(
    tmp_path: Path,
) -> None:
    path = tmp_path / "library.db"
    with syxdb.SyxLibrary(str(path)) as library:
        first = library.insert_record(_library_record(name="Alpha"), kind=syxdb.VOICE)
        second = library.insert_record(
            _library_record(name="Beta"), kind=syxdb.VOICE
        )
        hidden = library.insert_record(_library_record(name="Gamma"), kind=syxdb.VOICE)
        library.set_active(hidden, False)
        assert library.count(inactive=True) == 3

        assert library.clear_records() == 3

        assert library.count() == 0
        assert library.count(inactive=True) == 0
        assert library.list_records(inactive=True) == []
        for record_id in (first, second, hidden):
            assert library.get(record_id) is None
        # Clearing an already empty library is a zero, not an error.
        assert library.clear_records() == 0


def test_clear_records_on_an_empty_store_is_zero(tmp_path: Path) -> None:
    with syxdb.SyxLibrary(str(tmp_path / "empty.db")) as library:
        assert library.clear_records() == 0
        assert library.count(inactive=True) == 0


def test_clear_records_keeps_schema_and_library_meta_and_reopens(
    tmp_path: Path,
) -> None:
    path = tmp_path / "library.db"
    with syxdb.SyxLibrary(str(path)) as library:
        library.insert_record(_library_record(name="Alpha"), kind=syxdb.VOICE)
        library.insert_record(_library_record(name="Beta"), kind=syxdb.VOICE)

    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "INSERT INTO library_meta (key, value) VALUES (?, ?)",
            ("sentinel", "keep-me"),
        )
        connection.commit()
    finally:
        connection.close()

    with syxdb.SyxLibrary(str(path)) as library:
        assert library.clear_records() == 2
        # The schema survived: the store still accepts and reads back a row.
        survivor_data = _library_record(name="Survivor")
        survivor_id = library.insert_record(survivor_data, kind=syxdb.VOICE)
        row = library.get(survivor_id)
        assert row is not None
        assert row.record == survivor_data
        assert library.count() == 1

    connection = sqlite3.connect(path)
    try:
        meta = connection.execute(
            "SELECT value FROM library_meta WHERE key = 'sentinel'"
        ).fetchone()
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(records)")
        }
    finally:
        connection.close()
    assert meta is not None and str(meta[0]) == "keep-me"
    assert {"id", "kind", "record", "name"} <= columns

    # Reopening still works and sees the row written after the clear.
    with syxdb.SyxLibrary(str(path)) as reopened:
        assert reopened.count() == 1
        assert reopened.get(survivor_id) is not None


# --- WaveAssetStore.clear_assets ----------------------------------------------


def test_clear_assets_removes_every_table_and_reports_pre_clear_stats(
    tmp_path: Path,
) -> None:
    database = tmp_path / "assets.sqlite"
    # A device-state-like file beside the database: clear must not touch it
    # or the captured source files.
    sentinel = tmp_path / "device-state.json"
    sentinel.write_bytes(b'{"device": "keep-me"}')
    sentinel_bytes = sentinel.read_bytes()
    sentinel_mtime_ns = sentinel.stat().st_mtime_ns

    with waveassets.WaveAssetStore(database) as store:
        first_set, other_set, first_source, other_source = _capture_two_sets(
            store, tmp_path
        )
        source_bytes = (first_source.read_bytes(), other_source.read_bytes())
        store.link_record(7, first_set.id)
        store.link_record(7, other_set.id, role="dependency")
        store.link_record(8, first_set.id)
        pre_clear = store.stats()
        # The two sets share their sample and keymap payloads.
        assert pre_clear == {"samples": 2, "keymaps": 2, "sets": 2, "links": 3}

        assert store.clear_assets() == pre_clear

        assert store.stats() == _ZERO_ASSET_STATS
        assert store.list_sets() == []
        assert store.set_for_record(7) is None
        assert store.set_for_record(8) is None
        # Clearing an already empty store is all zeros, not an error.
        assert store.clear_assets() == _ZERO_ASSET_STATS

    # The join tables stats() does not count are empty too.
    assert _wave_table_counts(database) == _ZERO_WAVE_TABLES
    # Nothing outside the database moved.
    assert sentinel.read_bytes() == sentinel_bytes
    assert sentinel.stat().st_mtime_ns == sentinel_mtime_ns
    assert (first_source.read_bytes(), other_source.read_bytes()) == source_bytes

    # Reopening still works, and the cleared store captures afresh.
    with waveassets.WaveAssetStore(database) as reopened:
        assert reopened.stats() == _ZERO_ASSET_STATS
        captured = reopened.capture_source(first_source, period_ns=22675)
        assert captured is not None
        assert reopened.stats() == {
            "samples": 2,
            "keymaps": 2,
            "sets": 1,
            "links": 0,
        }


def test_clear_assets_on_an_empty_store_is_zero(tmp_path: Path) -> None:
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        assert store.clear_assets() == _ZERO_ASSET_STATS
        assert store.stats() == _ZERO_ASSET_STATS
        assert store.list_sets() == []


# --- WaveAssetStore.unlink_record ---------------------------------------------


def test_unlink_record_removes_only_the_matching_record_and_role(
    tmp_path: Path,
) -> None:
    database = tmp_path / "assets.sqlite"
    with waveassets.WaveAssetStore(database) as store:
        first_set, other_set, _first_source, _other_source = _capture_two_sets(
            store, tmp_path
        )
        store.link_record(7, first_set.id)
        store.link_record(7, other_set.id, role="dependency")
        store.link_record(8, first_set.id)
        store.link_record(8, other_set.id, role="dependency")
        assert store.stats()["links"] == 4

        # Role-filtered: only record 7's dependency link goes.
        assert store.unlink_record(7, role="dependency") == 1
        assert store.record_ids(other_set.id) == [8]
        assert store.record_ids(first_set.id) == [7, 8]
        assert store.set_for_record(7) == first_set
        assert store.stats()["links"] == 3
        # The same unlink again, and an unknown record, remove nothing.
        assert store.unlink_record(7, role="dependency") == 0
        assert store.unlink_record(999) == 0
        assert store.unlink_record(999, role="root") == 0

        # Unfiltered: record 7's remaining link goes, record 8 keeps both.
        assert store.unlink_record(7) == 1
        assert store.set_for_record(7) is None
        assert [item.id for item in store.sets_for_records([7, 8])] == [
            first_set.id,
            other_set.id,
        ]
        assert store.stats()["links"] == 2

        # A root-filtered unlink leaves the other role in place.
        assert store.unlink_record(8, role="root") == 1
        assert store.record_ids(first_set.id) == []
        assert store.record_ids(other_set.id) == [8]
        assert store.set_for_record(8) == other_set

        # Unlinking removes links only: the sets and payloads survive.
        assert [item.id for item in store.list_sets()] == [
            first_set.id,
            other_set.id,
        ]
        assert store.stats() == {"samples": 2, "keymaps": 2, "sets": 2, "links": 1}

    # The surviving link is still there after a reopen.
    with waveassets.WaveAssetStore(database) as reopened:
        assert reopened.set_for_record(7) is None
        assert reopened.set_for_record(8) == other_set
        assert reopened.stats()["links"] == 1
