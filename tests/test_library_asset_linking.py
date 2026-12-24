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

"""Every imported row linked to its captured wave set, batch by batch.

The shared library screen refills progressively during an import (after
the first insert and every 25 rows) and once more at the end. A one-shot
reconcile therefore links only the first batch; these tests pin the
per-refill, cheap-guarded reconcile that links each batch, repairs rows
an earlier session left unlinked on open, and does not re-capture a path
whose row count has not changed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tg500 import dumps, messages, sds, syxdb, waveassets, wvall
from tg500ed import libraryassets
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from vinsynlib.syxdb import ImportRun
from vinsynlib.ui.library import LibraryScreen

# Two samples in one waveform: the first PCM words at base 0, the second at
# base 0x100 (a base low byte is shared with the loop field, so it is 0).
_WORDS: tuple[int, ...] = (100, -100, 200, -200) + (0,) * 252 + (300, -300, 400, -400)


def _hml(value: int) -> bytes:
    return bytes(((value >> 16) & 0x7F, (value >> 8) & 0xFF, value & 0xFF))


def _mlh(value: int) -> bytes:
    return bytes(((value >> 8) & 0xFF, value & 0xFF, (value >> 16) & 0x7F))


def _record(
    org: int, *, base: int, loop_start: int, loop_end: int, frames: int
) -> bytes:
    raw = bytearray(wvall.SAMPLE_RECORD_LENGTH)
    raw[0] = 0x17
    raw[1] = 0x55
    raw[2] = org
    raw[4] = 0x10
    raw[5] = 0x28
    raw[7:9] = base.to_bytes(2, "big")
    raw[8:11] = _hml(base + loop_start - 1)
    raw[11:14] = _mlh(base + loop_end)
    raw[14:17] = _hml(base + frames - 1)
    raw[17:29] = bytes.fromhex("0200013f000000283f3fff00")
    return bytes(raw)


def _image() -> bytes:
    """A small SY85WVALL image with one waveform holding two samples."""
    data = bytearray(wvall.PCM_OFFSET)
    data[:9] = b"SY85WVALL"
    data[wvall.WAVE_NAME_OFFSET : wvall.WAVE_NAME_OFFSET + 8] = b"Test 1  "
    data[wvall.SAMPLE_FLAG_OFFSET : wvall.SAMPLE_FLAG_OFFSET + 2] = b"\x01\x01"
    runtime = wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET
    data[wvall.WAVE_TABLE_OFFSET : wvall.WAVE_TABLE_OFFSET + 2] = runtime.to_bytes(
        2, "big"
    )
    records = (
        _record(48, base=0x000, loop_start=1, loop_end=3, frames=4),
        _record(72, base=0x100, loop_start=5, loop_end=7, frames=4),
    )
    for index, record in enumerate(records):
        start = wvall.SAMPLE_TABLE_OFFSET + index * wvall.SAMPLE_RECORD_LENGTH
        data[start : start + wvall.SAMPLE_RECORD_LENGTH] = record
    pcm = b"".join(word.to_bytes(2, "big", signed=True) for word in _WORDS)
    return bytes(data) + pcm


def _voice_payload(number: int) -> bytes:
    length = dumps.FORMATS[dumps.FMT_VOICE][1]
    assert length is not None
    payload = bytearray(length)
    payload[dumps.NAME_SLICE] = dumps.encode_name(f"Link{number}")
    payload[119] = 3  # user wave bank, so the voice references wave samples
    # Every voice plays wave 0, the one waveform the fixture image holds;
    # ``number`` only distinguishes the names.
    payload[120] = 0
    payload[121] = 0
    return bytes(payload)


def _sds_file(path: Path, *, number: int, words: tuple[int, ...]) -> Path:
    header = sds.SampleHeader(
        channel=0,
        number=number,
        bits=16,
        period_ns=45351,
        frames=len(words),
        loop_start=0,
        loop_end=len(words),
        loop_type=sds.LOOP_FORWARD,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(sds.build_file(sds.SdsSample(header=header, words=words)))
    return path


def _capturable_source(tmp_path: Path) -> Path:
    """A .G01-style image: a voice frame, a WVALL image, sibling Samples/."""
    source = tmp_path / "Disk1" / "set.G01"
    source.parent.mkdir(parents=True, exist_ok=True)
    frame = messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, _voice_payload(0))
    source.write_bytes(frame + _image())
    _sds_file(source.parent / "Samples" / "sample00.syx", number=0, words=(11, 12))
    _sds_file(source.parent / "Samples" / "sample01.syx", number=1, words=(13, 14))
    return source


def _make_app(tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=DemoDevice(),
        demo=True,
        library_path=str(tmp_path / "library.db"),
    )


def _insert(screen: Any, source: Path, number: int) -> int:
    return screen._library.insert_record(
        _voice_payload(number),
        kind=dumps.VOICE,
        source_path=str(source),
    )


def _marker(screen: Any, record_id: int) -> str:
    record = screen._library.get(record_id)
    assert record is not None
    return libraryassets.asset_marker(screen._asset_store, record)


def _counting_capture(
    monkeypatch: pytest.MonkeyPatch,
) -> list[str]:
    """Wrap the real capture, recording every path the screen attempts."""
    attempts: list[str] = []
    original = libraryassets.capture_and_link

    def counting(
        store: Any, library: Any, path: str, **kwargs: Any
    ) -> int:
        attempts.append(str(path))
        return original(store, library, path, **kwargs)

    monkeypatch.setattr(libraryassets, "capture_and_link", counting)
    return attempts


@pytest.mark.asyncio
async def test_two_batches_end_fully_linked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(1) A refill after each batch links that batch and the next one too."""
    source = _capturable_source(tmp_path)
    attempts = _counting_capture(monkeypatch)
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        assert screen._asset_store is not None

        # First batch, then the progressive refill an import would do.
        first = _insert(screen, source, 0)
        screen._refill_keeping_place()
        await pilot.pause()
        assert _marker(screen, first) == "(s)"

        # Second batch: the earlier one-shot flag would have skipped this.
        rest = [_insert(screen, source, 1), _insert(screen, source, 2)]
        screen._refill_keeping_place()
        await pilot.pause()
        for record_id in [first, *rest]:
            assert _marker(screen, record_id) == "(s)"

        # One capture per batch row count, and none once all rows link.
        assert attempts == [str(source), str(source)]
        screen._refill_keeping_place()
        await pilot.pause()
        assert attempts == [str(source), str(source)]


@pytest.mark.asyncio
async def test_open_links_preexisting_unlinked_rows(tmp_path: Path) -> None:
    """(2) Rows imported by an earlier session are repaired on first refill."""
    source = _capturable_source(tmp_path)
    db = tmp_path / "library.db"
    with syxdb.SyxLibrary(str(db)) as library:
        ids = [
            library.insert_record(
                _voice_payload(number),
                kind=dumps.VOICE,
                source_path=str(source),
            )
            for number in (0, 1)
        ]
    with waveassets.WaveAssetStore(libraryassets.asset_path_for(str(db))) as store:
        assert all(store.set_for_record(record_id) is None for record_id in ids)

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        for record_id in ids:
            assert _marker(screen, record_id) == "(s)"


@pytest.mark.asyncio
async def test_uncapturable_path_attempted_once_per_row_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(3) A path with nothing capturable is not retried on every refill."""
    source = tmp_path / "Disk1" / "set.G01"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"not a wave disk")
    attempts = _counting_capture(monkeypatch)
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)

        first = _insert(screen, source, 0)
        for _ in range(3):
            screen._refill_keeping_place()
            await pilot.pause()
        assert attempts == [str(source)]
        # nothing could be linked, but the voice does need sample RAM
        assert _marker(screen, first) == "(s!)"

        # A new row grows the path's count, so one more attempt is due.
        _insert(screen, source, 1)
        screen._refill_keeping_place()
        await pilot.pause()
        assert attempts == [str(source), str(source)]
        screen._refill_keeping_place()
        await pilot.pause()
        assert attempts == [str(source), str(source)]


@pytest.mark.asyncio
async def test_store_failure_never_reaches_the_ui(tmp_path: Path) -> None:
    """(4) A broken asset store is swallowed; the refill still rebuilds."""
    source = _capturable_source(tmp_path)

    class BrokenStore:
        def set_for_record(self, record_id: int) -> Any:
            raise RuntimeError("store is broken")

        def capture_source(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("store is broken")

        def close(self) -> None:
            pass

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        screen._asset_store = BrokenStore()

        _insert(screen, source, 0)
        screen._refill_keeping_place()
        await pilot.pause()
        screen._refill_keeping_place()
        await pilot.pause()

        assert len(screen._rows) == 1


@pytest.mark.asyncio
async def test_report_import_run_runs_the_final_reconcile(tmp_path: Path) -> None:
    """The completion hook links rows inserted since the last refill."""
    source = _capturable_source(tmp_path)
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)

        ids = [_insert(screen, source, 0), _insert(screen, source, 1)]
        screen.report_import_run(
            ImportRun(), verb="imported", inserted=len(ids), stopped=False, tail=""
        )
        await pilot.pause()
        for record_id in ids:
            assert _marker(screen, record_id) == "(s)"
        assert len(screen._rows) == len(ids)


def _performance_payload() -> bytes:
    length = dumps.FORMATS[dumps.FMT_PERF][1]
    assert length is not None
    payload = bytearray(length)
    payload[dumps.NAME_SLICE] = dumps.encode_name("LinkPerf")
    return bytes(payload)


@pytest.mark.asyncio
async def test_file_with_unlinkable_rows_is_not_recaptured_on_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A performance beside a linked voice must not make the file look unlinked.

    Performances and preset voices are never linked, so counting them as
    "unlinked" re-captured the whole file every time the library opened.
    """
    source = _capturable_source(tmp_path)
    db = tmp_path / "library.db"
    with syxdb.SyxLibrary(str(db)) as library:
        library.insert_record(
            _voice_payload(0), kind=dumps.VOICE, source_path=str(source)
        )
        library.insert_record(
            _performance_payload(), kind=dumps.PERFORMANCE, source_path=str(source)
        )

    first = _make_app(tmp_path)
    async with first.run_test() as pilot:
        await pilot.pause()
        first._open_library()
        await pilot.pause()
        screen = first.screen
        assert isinstance(screen, LibraryScreen)
        assert screen._asset_store is not None
        with waveassets.WaveAssetStore(libraryassets.asset_path_for(str(db))) as store:
            assert store.stats()["links"] == 1

    attempts = _counting_capture(monkeypatch)
    second = _make_app(tmp_path)
    async with second.run_test() as pilot:
        await pilot.pause()
        second._open_library()
        await pilot.pause()
        assert isinstance(second.screen, LibraryScreen)
        assert attempts == []


def test_marker_uses_the_cheap_link_query(tmp_path: Path) -> None:
    """The S column must not load every row's whole wave set (and its PCM)."""
    source = _capturable_source(tmp_path)
    db = tmp_path / "library.db"
    with syxdb.SyxLibrary(str(db)) as library:
        linked = library.insert_record(
            _voice_payload(0), kind=dumps.VOICE, source_path=str(source)
        )
        unlinked = library.insert_record(
            _voice_payload(1), kind=dumps.VOICE, source_path=str(tmp_path / "x.syx")
        )
        with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
            assert libraryassets.capture_and_link(store, library, str(source)) >= 1

            def boom(_record_id: int) -> Any:
                raise AssertionError("set_for_record must not be used for markers")

            store.set_for_record = boom  # type: ignore[method-assign]
            assert store.has_link(linked) is True
            assert store.has_link(unlinked) is False
            row = library.get(linked)
            other = library.get(unlinked)
            assert row is not None and other is not None
            assert libraryassets.asset_marker(store, row) == "(s)"
            assert libraryassets.asset_marker(store, other) == "(s!)"  # needs, unlinked


def test_source_paths_are_normalised_once_per_distinct_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Many rows share a source file; resolving each row's path was the cost."""
    plain = tmp_path / "plain.syx"
    plain.write_bytes(b"not a wave source")
    db = tmp_path / "library.db"
    with syxdb.SyxLibrary(str(db)) as library:
        for number in range(40):
            library.insert_record(
                _voice_payload(number % 100),
                kind=dumps.VOICE,
                source_path=str(plain),
            )
        calls: list[Any] = []
        original = libraryassets._normalised_path

        def counting(value: Any) -> str:
            calls.append(value)
            return original(value)

        monkeypatch.setattr(libraryassets, "_normalised_path", counting)
        with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
            libraryassets.capture_and_link(store, library, str(plain))
        # One for the target and one for the single distinct row path, not
        # one per row.
        assert len(calls) <= 3
