# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""CLI ``library-assets`` and ``db-import`` sample capture."""

from __future__ import annotations

from pathlib import Path

import pytest

from tg500 import dumps, messages, sds, syxdb, waveassets, wvall
from tg500ed import cli, libraryassets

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
    assert base % 256 == 0
    raw[6:8] = (base >> 8).to_bytes(2, "big")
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


def _voice_payload() -> bytes:
    length = dumps.FORMATS[dumps.FMT_VOICE][1]
    assert length is not None
    payload = bytearray(length)
    payload[119] = 3
    payload[dumps.NAME_OFFSET : dumps.NAME_OFFSET + dumps.NAME_LENGTH] = b"TestName"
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


def _source(tmp_path: Path) -> Path:
    """A .G01-style image with a voice frame and a sibling Samples/ dir."""
    source = tmp_path / "Disk1" / "set.G01"
    source.parent.mkdir(parents=True, exist_ok=True)
    frame = messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, _voice_payload())
    source.write_bytes(frame + _image())
    _sds_file(source.parent / "Samples" / "sample00.syx", number=0, words=(11, 12))
    _sds_file(source.parent / "Samples" / "sample01.syx", number=1, words=(13, 14))
    return source


def _stats(db: Path, capsys: pytest.CaptureFixture[str]) -> str:
    assert cli.main(["library-assets", "stats", "--db", str(db)]) == 0
    return capsys.readouterr().out


def test_db_import_captures_and_links(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _source(tmp_path)
    db = tmp_path / "lib.db"
    assert cli.main(["db-import", str(source), "--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert "imported 1 record(s)" in out
    assert "linked sample assets to 1 record(s)" in out
    sidecar = Path(libraryassets.asset_path_for(str(db)))
    assert sidecar.is_file()

    out = _stats(db, capsys)
    assert "sets 1" in out
    assert "links 1" in out
    assert str(sidecar) in out


def test_db_import_no_samples_creates_no_sidecar(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _source(tmp_path)
    db = tmp_path / "lib.db"
    assert cli.main(["db-import", str(source), "--db", str(db), "--no-samples"]) == 0
    assert "imported 1 record(s)" in capsys.readouterr().out
    assert not (tmp_path / "wave_assets.sqlite").exists()


def test_capture_links_and_is_idempotent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _source(tmp_path)
    db = tmp_path / "lib.db"
    assert cli.main(["db-import", str(source), "--db", str(db), "--no-samples"]) == 0
    capsys.readouterr()

    assert cli.main(["library-assets", "capture", str(source), "--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert "samples 2" in out
    assert "waves 1" in out
    assert "keymaps 2" in out
    assert "linked 1 record(s)" in out
    first = _stats(db, capsys)
    with waveassets.WaveAssetStore(libraryassets.asset_path_for(str(db))) as store:
        before = store.stats()

    assert cli.main(["library-assets", "capture", str(source), "--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert "linked 0 record(s)" in out
    assert _stats(db, capsys) == first
    with waveassets.WaveAssetStore(libraryassets.asset_path_for(str(db))) as store:
        assert store.stats() == before


def test_link_is_capture_alias(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _source(tmp_path)
    db = tmp_path / "lib.db"
    assert cli.main(["db-import", str(source), "--db", str(db), "--no-samples"]) == 0
    capsys.readouterr()

    assert cli.main(["library-assets", "link", str(source), "--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert "linked 1 record(s)" in out


def test_capture_plain_syx_reports_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    with syxdb.SyxLibrary(str(db)):
        pass
    plain = tmp_path / "plain.syx"
    plain.write_bytes(messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, _voice_payload()))

    assert cli.main(["library-assets", "capture", str(plain), "--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert "no sample assets captured" in out
    assert str(plain) in out


def test_stats_without_sidecar_reports_zeros(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    with syxdb.SyxLibrary(str(db)):
        pass

    out = _stats(db, capsys)
    assert "samples 0, keymaps 0, sets 0, links 0" in out
    assert "wave_assets.sqlite" in out


def test_sets_lists_sets_and_empty_library(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    with syxdb.SyxLibrary(str(db)):
        pass
    assert cli.main(["library-assets", "sets", "--db", str(db)]) == 0
    assert "no wave sets" in capsys.readouterr().out

    source = _source(tmp_path)
    assert cli.main(["db-import", str(source), "--db", str(db)]) == 0
    capsys.readouterr()

    assert cli.main(["library-assets", "sets", "--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("set 1 ")
    assert "samples=2" in out
    assert "waves=1" in out
    assert "links=1" in out
    assert "syx" in out
    assert str(source) in out


def test_backup_copies_files_and_refuses_non_empty(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _source(tmp_path)
    db = tmp_path / "lib.db"
    assert cli.main(["db-import", str(source), "--db", str(db)]) == 0
    capsys.readouterr()
    (tmp_path / "wave_device_state.json").write_text("{}", encoding="utf-8")
    destination = tmp_path / "backup"

    code = cli.main(["library-assets", "backup", str(destination), "--db", str(db)])
    assert code == 0
    out = capsys.readouterr().out
    for name in ("lib.db", "wave_assets.sqlite", "wave_device_state.json"):
        assert (destination / name).is_file()
        assert name in out

    code = cli.main(["library-assets", "backup", str(destination), "--db", str(db)])
    assert code == 2
    assert "not empty" in capsys.readouterr().err

    code = cli.main(
        ["library-assets", "backup", str(destination), "--db", str(db), "--force"]
    )
    assert code == 0


def test_backup_skips_missing_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    with syxdb.SyxLibrary(str(db)):
        pass
    destination = tmp_path / "backup"

    code = cli.main(["library-assets", "backup", str(destination), "--db", str(db)])
    assert code == 0
    out = capsys.readouterr().out
    assert (destination / "lib.db").is_file()
    assert "skipped" in out


def test_backup_copies_wal_content(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    payload = _voice_payload()
    with syxdb.SyxLibrary(str(db)) as lib:
        lib.insert_record(payload, kind=dumps.VOICE, source_path="x.syx")
        wal = tmp_path / "lib.db-wal"
        assert wal.exists()

        destination = tmp_path / "backup"
        code = cli.main(["library-assets", "backup", str(destination), "--db", str(db)])
        assert code == 0
        capsys.readouterr()

    with syxdb.SyxLibrary(str(destination / "lib.db")) as copy:
        rows = copy.list_records()
    assert len(rows) == 1
    assert rows[0].source_path == "x.syx"
    assert rows[0].record == payload


def test_library_assets_requires_a_subcommand() -> None:
    with pytest.raises(SystemExit):
        cli.main(["library-assets"])
