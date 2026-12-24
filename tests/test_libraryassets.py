# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Sample assets linked to sysex-library rows."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tg500 import dumps, messages, sds, syxdb, waveassets, wvall
from tg500ed import libraryassets

_WORDS: tuple[int, ...] = (100, -100, 200, -200) + (0,) * 252 + (300, -300, 400, -400)


class _Library:
    """The two methods the asset helpers ask a library for."""

    def __init__(self, rows: list[Any]) -> None:
        self.rows = list(rows)
        self.calls: list[dict[str, Any]] = []

    def list_records(self, **kwargs: Any) -> list[Any]:
        self.calls.append(kwargs)
        return list(self.rows)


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


def _voice_payload(*, bank: int = 3, number: int = 0) -> bytes:
    length = dumps.FORMATS[dumps.FMT_VOICE][1]
    assert length is not None
    payload = bytearray(length)
    payload[119] = bank
    payload[120] = (number >> 7) & 0x7F
    payload[121] = number & 0x7F
    return bytes(payload)


def _source(path: Path) -> Path:
    """Write a voice bulk frame followed by a WVALL image."""
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = messages.bulk_dump(
        0, dumps.FMT_VOICE, 0, 0, _voice_payload(bank=3, number=0)
    )
    path.write_bytes(frame + _image())
    return path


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
    source = _source(tmp_path / "Disk1" / "set.G01")
    _sds_file(source.parent / "Samples" / "sample00.syx", number=0, words=(11, 12))
    _sds_file(source.parent / "Samples" / "sample01.syx", number=1, words=(13, 14))
    return source


def test_asset_path_for_follows_the_library(tmp_path: Path, monkeypatch: Any) -> None:
    from tg500 import syxdb

    library = tmp_path / "library.db"
    assert libraryassets.asset_path_for(str(library)) == str(
        tmp_path / "wave_assets.sqlite"
    )
    assert libraryassets.asset_path_for(":memory:") == ":memory:"

    monkeypatch.setattr(
        type(syxdb.Bound), "data_dir", lambda self: str(tmp_path / "data")
    )
    assert libraryassets.asset_path_for(None) == str(
        tmp_path / "data" / "wave_assets.sqlite"
    )


def test_open_asset_store_uses_memory_in_demo() -> None:
    app = SimpleNamespace(library_path=None, demo=True)
    store = libraryassets.open_asset_store(app)
    assert store is not None
    assert store.path == ":memory:"
    store.close()


def test_open_asset_store_follows_the_library_path(tmp_path: Path) -> None:
    app = SimpleNamespace(library_path=str(tmp_path / "library.db"), demo=False)
    store = libraryassets.open_asset_store(app)
    assert store is not None
    assert store.path == str(tmp_path / "wave_assets.sqlite")
    store.close()


def test_open_asset_store_failure_is_quiet(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory")
    app = SimpleNamespace(library_path=str(blocker / "library.db"), demo=False)
    assert libraryassets.open_asset_store(app) is None


def test_wave_source_paths_filters_and_dedups(tmp_path: Path) -> None:
    records = [
        SimpleNamespace(source_path=str(tmp_path / "a.G01")),
        SimpleNamespace(source_path=str(tmp_path / "a.G01")),
        SimpleNamespace(source_path=str(tmp_path / "b.syx")),
        SimpleNamespace(source_path=""),
        SimpleNamespace(source_path=None),
    ]
    assert libraryassets.wave_source_paths(records) == [str(tmp_path / "a.G01")]

    (tmp_path / "Samples").mkdir()
    assert libraryassets.wave_source_paths(records) == [
        str(tmp_path / "a.G01"),
        str(tmp_path / "b.syx"),
    ]


def test_wave_source_paths_finds_an_embedded_image(tmp_path: Path) -> None:
    """A plain .syx with an embedded SY85WVALL tag is captured too."""
    plain = tmp_path / "records.syx"
    plain.write_bytes(b"\x00\x01records")
    assert (
        libraryassets.wave_source_paths([SimpleNamespace(source_path=str(plain))]) == []
    )
    plain.write_bytes(b"records" + b"SY85WVALL" + b"\x00" * 32)
    assert libraryassets.wave_source_paths(
        [SimpleNamespace(source_path=str(plain))]
    ) == [str(plain)]


def test_capture_and_link_marks_its_rows(tmp_path: Path) -> None:
    source = _capturable_source(tmp_path)
    user_payload = _voice_payload(bank=3)
    rows = [
        SimpleNamespace(
            id=1,
            source_path=str(source),
            kind=dumps.VOICE,
            record=user_payload,
            raw=user_payload,
        ),
        SimpleNamespace(
            id=2,
            source_path=str(source),
            kind=dumps.VOICE,
            record=user_payload,
            raw=user_payload,
        ),
        SimpleNamespace(
            id=3,
            source_path=str(tmp_path / "other.G01"),
            kind=dumps.VOICE,
            record=user_payload,
            raw=user_payload,
        ),
    ]
    library = _Library(rows)
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        assert libraryassets.capture_and_link(store, library, str(source)) == 2

        assert libraryassets.asset_marker(store, rows[0]) == "(s)"
        detail = libraryassets.asset_detail(store, rows[0])
        assert "samples 2" in detail
        assert "waves 1" in detail
        assert "set " in detail

        # Capturing again is content-addressed and link-idempotent.
        assert libraryassets.capture_and_link(store, library, str(source)) == 0

        assert libraryassets.record_has_assets(store, rows[1]) is True
        assert libraryassets.record_has_assets(store, rows[2]) is False
        assert libraryassets.asset_marker(store, rows[2]) == "(s!)"
        assert libraryassets.asset_detail(store, rows[2]) == ""
        # Two rows share one set; its samples are counted once.
        assert libraryassets.asset_counts(store, rows) == (1, 2)


def test_reconcile_skips_missing_paths(tmp_path: Path) -> None:
    library = _Library([])
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        missing = str(tmp_path / "missing.G01")
        assert libraryassets.reconcile(store, library, [missing]) == 0
        assert libraryassets.reconcile(store, library, [missing, ""]) == 0


def test_helpers_tolerate_no_store() -> None:
    row = SimpleNamespace(id=1, source_path="x.G01")
    library = _Library([row])
    assert libraryassets.asset_marker(None, row) == ""
    assert libraryassets.asset_detail(None, row) == ""
    assert libraryassets.record_has_assets(None, row) is False
    assert libraryassets.asset_counts(None, [row]) == (0, 0)
    assert libraryassets.capture_and_link(None, library, "x.G01") == 0
    assert libraryassets.reconcile(None, library) == 0


def test_backup_library_copies_the_library_and_sidecar(tmp_path: Path) -> None:
    library = tmp_path / "library.db"
    with syxdb.SyxLibrary(str(library)):
        pass
    sidecar = Path(libraryassets.asset_path_for(str(library)))
    with waveassets.WaveAssetStore(sidecar):
        pass
    state = sidecar.with_name("wave_device_state.json")
    state.write_text("{}", encoding="utf-8")

    destination = tmp_path / "backup"
    copied = libraryassets.backup_library(str(library), destination)
    assert {copy.name for _source, copy in copied} == {
        "library.db",
        "wave_assets.sqlite",
        "wave_device_state.json",
    }
    assert (destination / "library.db").is_file()

    with pytest.raises(waveassets.WaveAssetError):
        libraryassets.backup_library(str(library), destination)
    assert len(libraryassets.backup_library(str(library), destination, force=True)) == 3
    assert libraryassets.backup_library(":memory:", tmp_path / "memory") == []


def test_wave_source_paths_scans_a_bounded_prefix(tmp_path: Path) -> None:
    """The embedded-image test reads only a prefix, not the whole file."""
    plain = tmp_path / "disk.G01x"  # suffix is not a wave container
    assert plain.suffix.lower() not in {".g01", ".g02"}
    # Place the tag beyond the scan window and pad the rest of the file.
    plain.write_bytes(
        b"\x00" * (libraryassets._WVALL_SCAN_BYTES + 8) + b"SY85WVALL" + b"\x00" * 32
    )
    assert (
        libraryassets.wave_source_paths([SimpleNamespace(source_path=str(plain))]) == []
    )
    # A real container keeps its tag inside the first 128 KiB.
    real = tmp_path / "disk.G01x"
    real.write_bytes(b"\x00" * (128 * 1024) + b"SY85WVALL" + b"\x00" * 32)
    assert libraryassets.wave_source_paths(
        [SimpleNamespace(source_path=str(real))]
    ) == [str(real)]


def test_backup_library_copies_wal_sidecars(tmp_path: Path) -> None:
    """A WAL-mode database is backed up with its -wal and -shm files."""
    library = tmp_path / "library.db"
    with syxdb.SyxLibrary(str(library)):
        pass
    Path(f"{library}-wal").write_bytes(b"wal")
    Path(f"{library}-shm").write_bytes(b"shm")

    destination = tmp_path / "backup"
    copied = libraryassets.backup_library(str(library), destination)

    assert {copy.name for _source, copy in copied} >= {
        "library.db",
        "library.db-wal",
        "library.db-shm",
    }
    assert (destination / "library.db-wal").read_bytes() == b"wal"
    assert (destination / "library.db-shm").read_bytes() == b"shm"
