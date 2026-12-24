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
#
# You should have received a copy of the GNU General Public License along
# with tg500ed.  If not, see <https://www.gnu.org/licenses/>.

"""Only user-wave voices are linked to a captured wave set.

A source file may carry a performance, preset/card voices and a
user-RAM (bank 3) voice side by side.  Capturing it stores one wave set,
but only the bank-3 voice needs samples, so only that row is linked --
and a stale root link on a matching performance/preset row is removed.
Archive ``.syx`` members are not auto-discovered as wave sources during
a scan, yet a direct :func:`capture_and_link` still materialises one.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from tg500 import archiveimport, dumps, messages, sampleplan, sds, waveassets, wvall
from tg500ed import libraryassets

# Two samples in one waveform: the first PCM words at base 0, the second at
# base 0x100 (a base low byte is shared with the loop field, so it is 0).
_WORDS: tuple[int, ...] = (100, -100, 200, -200) + (0,) * 252 + (300, -300, 400, -400)


class _Library:
    """The one method the asset helpers ask a library for."""

    def __init__(self, rows: list[Any]) -> None:
        self.rows = list(rows)

    def list_records(self, **_kwargs: Any) -> list[Any]:
        return list(self.rows)


def _hml(value: int) -> bytes:
    return bytes(((value >> 16) & 0x7F, (value >> 8) & 0xFF, value & 0xFF))


def _mlh(value: int) -> bytes:
    return bytes(((value >> 8) & 0xFF, value & 0xFF, (value >> 16) & 0x7F))


def _sample_record(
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
    data[wvall.WAVE_NAME_OFFSET : wvall.WAVE_NAME_OFFSET + 8] = b"Scope   "
    data[wvall.SAMPLE_FLAG_OFFSET : wvall.SAMPLE_FLAG_OFFSET + 2] = b"\x01\x01"
    runtime = wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET
    data[wvall.WAVE_TABLE_OFFSET : wvall.WAVE_TABLE_OFFSET + 2] = runtime.to_bytes(
        2, "big"
    )
    records = (
        _sample_record(48, base=0x000, loop_start=1, loop_end=3, frames=4),
        _sample_record(72, base=0x100, loop_start=5, loop_end=7, frames=4),
    )
    for index, record in enumerate(records):
        start = wvall.SAMPLE_TABLE_OFFSET + index * wvall.SAMPLE_RECORD_LENGTH
        data[start : start + wvall.SAMPLE_RECORD_LENGTH] = record
    pcm = b"".join(word.to_bytes(2, "big", signed=True) for word in _WORDS)
    return bytes(data) + pcm


def _voice_payload(*, bank: int, number: int = 0) -> bytes:
    length = dumps.FORMATS[dumps.FMT_VOICE][1]
    assert length is not None
    payload = bytearray(length)
    payload[dumps.NAME_SLICE] = dumps.encode_name(f"Scope{number}")
    payload[sampleplan.VOICE_WAVE_BANK_OFFSET] = bank
    payload[120] = (number >> 7) & 0x7F
    payload[121] = number & 0x7F
    return bytes(payload)


def _performance_payload() -> bytes:
    length = dumps.FORMATS[dumps.FMT_PERF][1]
    assert length is not None
    payload = bytearray(length)
    payload[dumps.NAME_SLICE] = dumps.encode_name("ScopePer")
    # Byte 119 reads 3, but a performance is never a voice: it must not
    # be linked however the bank byte happens to fall.
    payload[sampleplan.VOICE_WAVE_BANK_OFFSET] = sampleplan.VOICE_WAVE_USER_BANK
    return bytes(payload)


def _row(record_id: int, source_path: str, kind: str, payload: bytes) -> Any:
    """A library-shaped row: payload in both ``raw`` and ``record`` spellings."""
    return SimpleNamespace(
        id=record_id,
        source_path=source_path,
        kind=kind,
        raw=payload,
        record=payload,
    )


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


def _sds_bytes(number: int, words: tuple[int, ...]) -> bytes:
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
    return sds.build_file(sds.SdsSample(header=header, words=words))


def _capturable_source(tmp_path: Path) -> Path:
    """A .G01-style image: a user voice frame, a WVALL image, sibling Samples/."""
    source = tmp_path / "Disk1" / "set.G01"
    source.parent.mkdir(parents=True, exist_ok=True)
    frame = messages.bulk_dump(
        0, dumps.FMT_VOICE, 0, 0, _voice_payload(bank=sampleplan.VOICE_WAVE_USER_BANK)
    )
    source.write_bytes(frame + _image())
    _sds_file(source.parent / "Samples" / "sample00.syx", number=0, words=(11, 12))
    _sds_file(source.parent / "Samples" / "sample01.syx", number=1, words=(13, 14))
    return source


def _write_zip(path: Path, members: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


def test_only_the_user_wave_voice_is_linked(tmp_path: Path) -> None:
    source = _capturable_source(tmp_path)
    user_bank = sampleplan.VOICE_WAVE_USER_BANK
    performance = _row(1, str(source), dumps.PERFORMANCE, _performance_payload())
    preset = _row(2, str(source), dumps.VOICE, _voice_payload(bank=0))
    card = _row(3, str(source), dumps.VOICE, _voice_payload(bank=2, number=2))
    user = _row(4, str(source), dumps.VOICE, _voice_payload(bank=user_bank))
    other_source = _row(
        5,
        str(tmp_path / "other.G01"),
        dumps.VOICE,
        _voice_payload(bank=user_bank, number=9),
    )
    rows = [performance, preset, card, user, other_source]
    library = _Library(rows)

    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        # Stale broad links on the non-needing rows: a performance and a
        # preset voice carrying a root link from an earlier capture.
        stale = store.capture_source(source)
        assert stale is not None
        store.link_record(performance.id, stale.id, "root")
        store.link_record(preset.id, stale.id, "root")
        assert libraryassets.asset_marker(store, performance) == "(s)"
        assert libraryassets.asset_marker(store, preset) == "(s)"

        # Only the user-wave voice is linked; the stale links go.
        assert libraryassets.capture_and_link(store, library, str(source)) == 1
        assert libraryassets.asset_marker(store, performance) == ""
        assert libraryassets.asset_marker(store, preset) == ""
        assert libraryassets.asset_marker(store, card) == ""
        assert libraryassets.asset_marker(store, user) == "(s)"
        assert libraryassets.asset_marker(store, other_source) == "(s!)"
        assert libraryassets.record_has_assets(store, user) is True
        assert libraryassets.record_has_assets(store, performance) is False
        assert libraryassets.record_has_assets(store, preset) is False
        assert libraryassets.record_has_assets(store, card) is False
        linked = store.set_for_record(user.id)
        assert linked is not None
        assert linked.id == stale.id
        assert store.record_ids(stale.id) == [user.id]
        assert libraryassets.asset_counts(store, rows) == (1, len(linked.samples))

        # Recapture is idempotent: no new links, markers unchanged.
        assert libraryassets.capture_and_link(store, library, str(source)) == 0
        assert libraryassets.asset_marker(store, user) == "(s)"
        assert libraryassets.asset_marker(store, performance) == ""
        assert libraryassets.asset_marker(store, preset) == ""


def test_archive_syx_provenance_is_not_auto_discovered(tmp_path: Path) -> None:
    def provenance(member: str) -> str:
        return archiveimport.encode_archive_provenance(
            tmp_path / "pack.zip", (member,)
        )

    rows = [
        SimpleNamespace(source_path=provenance("Disk1/set.G01")),
        SimpleNamespace(source_path=provenance("Disk2/set.g02")),
        SimpleNamespace(source_path=provenance("Disk1/voice.syx")),
        SimpleNamespace(source_path=provenance("Disk1/notes.txt")),
    ]
    assert libraryassets.wave_source_paths(rows) == [
        provenance("Disk1/set.G01"),
        provenance("Disk2/set.g02"),
    ]


def test_direct_capture_still_materialises_syx_archive_provenance(
    tmp_path: Path,
) -> None:
    user_bank = sampleplan.VOICE_WAVE_USER_BANK
    frame = messages.bulk_dump(
        0, dumps.FMT_VOICE, 0, 0, _voice_payload(bank=user_bank)
    )
    zip_path = _write_zip(
        tmp_path / "pack.zip",
        {
            "Disk1/voice.syx": frame + _image(),
            "Disk1/Samples/sample00.syx": _sds_bytes(0, (11, 12)),
            "Disk1/Samples/sample01.syx": _sds_bytes(1, (13, 14)),
        },
    )
    provenance = archiveimport.encode_archive_provenance(
        zip_path, ("Disk1/voice.syx",)
    )
    performance = _row(1, provenance, dumps.PERFORMANCE, _performance_payload())
    user = _row(2, provenance, dumps.VOICE, _voice_payload(bank=user_bank))
    rows = [performance, user]
    library = _Library(rows)

    # Not auto-discovered by a scan...
    assert libraryassets.wave_source_paths(rows) == []

    # ...but a direct capture materialises it and links only the user voice.
    failures: list[str] = []
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        assert (
            libraryassets.capture_and_link(
                store, library, provenance, failures=failures
            )
            == 1
        )
        assert failures == []
        stored = store.set_for_record(user.id)
        assert stored is not None
        assert stored.source_path == provenance
        assert "tg500-materialize-" not in stored.source_path
        assert libraryassets.asset_marker(store, user) == "(s)"
        assert libraryassets.asset_marker(store, performance) == ""
        assert libraryassets.capture_and_link(store, library, provenance) == 0
