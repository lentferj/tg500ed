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

"""Corrupt-PCM capture failures are handled, never raw WVALL errors.

The synthetic image below parses cleanly, but its second sample claims far
more frames than the image holds, so reading its PCM overruns the data --
the shape that used to crash ``libraryassets.reconcile`` on a real library.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from tg500 import dumps, messages, sampleconvert, waveassets, wvall
from tg500ed import libraryassets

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
    pitch = wvall.key_code(org) + 125
    raw[4:6] = pitch.to_bytes(2, "big")
    assert base % 256 == 0
    raw[6:8] = (base >> 8).to_bytes(2, "big")
    raw[8:11] = _hml(base + loop_start - 1)
    raw[11:14] = _mlh(base + loop_end)
    raw[14:17] = _hml(base + frames - 1)
    raw[17:29] = bytes.fromhex("0200013f000000283f3fff00")
    return bytes(raw)


def _image(*, second_frames: int = 4) -> bytes:
    """One waveform, two samples; sample 1 may claim frames past the end."""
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
        _record(72, base=0x100, loop_start=1, loop_end=3, frames=second_frames),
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
    payload[119] = 3  # user-RAM bank
    return bytes(payload)


def _source(path: Path, *, corrupt: bool) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, _voice_payload())
    image = _image(second_frames=0x100 if corrupt else 4)
    path.write_bytes(frame + image)
    return path


class _Library:
    def __init__(self, rows: list[SimpleNamespace]) -> None:
        self.rows = list(rows)

    def list_records(self, **_kwargs: object) -> list[SimpleNamespace]:
        return list(self.rows)


def test_pcm_overrun_is_sample_convert_error_not_wvall_error() -> None:
    image = _image(second_frames=0x100)
    # The healthy first sample of the same image still converts.
    good = sampleconvert.to_sds_sample(image, 0, period_ns=22675)
    assert good.words == _WORDS[:4]

    with pytest.raises(sampleconvert.SampleConvertError, match="outside"):
        sampleconvert.to_sds_sample(image, 1, period_ns=22675)


def test_capture_source_corrupt_pcm_is_wave_asset_error(tmp_path: Path) -> None:
    source = _source(tmp_path / "corrupt" / "set.G01", corrupt=True)
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        # No raw WvallError escapes: the documented capture failure is a
        # WaveAssetError, and no partial set is stored.
        with pytest.raises(waveassets.WaveAssetError, match="cannot convert sample"):
            store.capture_source(source)
        assert store.stats()["sets"] == 0


def test_capture_and_link_corrupt_pcm_quiet_zero(
    tmp_path: Path,
) -> None:
    source = _source(tmp_path / "corrupt" / "set.G01", corrupt=True)
    library = _Library([SimpleNamespace(id=1, source_path=str(source))])
    failures: list[str] = []
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        linked = libraryassets.capture_and_link(
            store, library, str(source), failures=failures
        )
        assert linked == 0
        assert failures == [str(source)]


def test_reconcile_counts_corrupt_pcm_and_continues(tmp_path: Path) -> None:
    corrupt = _source(tmp_path / "corrupt" / "set.G01", corrupt=True)
    good = _source(tmp_path / "good" / "set.G01", corrupt=False)
    payload = _voice_payload()
    rows = [
        SimpleNamespace(id=1, source_path=str(corrupt), kind="voice", record=payload),
        SimpleNamespace(id=2, source_path=str(good), kind="voice", record=payload),
    ]
    library = _Library(rows)
    failures: list[str] = []
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        links = libraryassets.reconcile(
            store, library, [str(corrupt), str(good)], failures=failures
        )
        # The corrupt path contributes no links and one recorded failure;
        # the good path after it is still captured and linked.
        assert links == 1
        assert failures == [str(corrupt)]
        assert store.stats()["sets"] == 1
        assert libraryassets.record_has_assets(store, rows[1]) is True


def test_reconcile_catches_wvall_error_escaping_capture_and_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    corrupt = _source(tmp_path / "corrupt" / "set.G01", corrupt=True)
    good = _source(tmp_path / "good" / "set.G01", corrupt=False)

    def fake_capture(
        _store: object, _library: object, path: str, **_kwargs: object
    ) -> int:
        if path == str(corrupt):
            raise wvall.WvallError("synthetic PCM overrun")
        return 3

    monkeypatch.setattr(libraryassets, "capture_and_link", fake_capture)
    failures: list[str] = []
    library = _Library([])
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        links = libraryassets.reconcile(
            store, library, [str(corrupt), str(good)], failures=failures
        )
    assert links == 3
    assert failures == [str(corrupt)]
