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

"""Durable archive provenance for captured sample assets.

A library row imported from inside an archive carries an ``archive-v1:``
provenance string, not a path into a staging directory that may already be
gone.  Capturing such a row materialises the member (with its sibling
``Disk2``/``Samples`` layout intact), stores the provenance verbatim on the
wave set, and replaces a stale root link instead of leaving the record
preferring an old set.
"""

from __future__ import annotations

import sqlite3
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from tg500 import archiveimport, dumps, messages, sds, waveassets, wvall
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


def _record(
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
        _record(48, base=0x000, loop_start=1, loop_end=3, frames=4),
        _record(72, base=0x100, loop_start=5, loop_end=7, frames=4),
    )
    for index, record in enumerate(records):
        start = wvall.SAMPLE_TABLE_OFFSET + index * wvall.SAMPLE_RECORD_LENGTH
        data[start : start + wvall.SAMPLE_RECORD_LENGTH] = record
    pcm = b"".join(word.to_bytes(2, "big", signed=True) for word in _WORDS)
    return bytes(data) + pcm


def _disk1_image() -> bytes:
    """A directory image whose single sample spans into a Disk2 PCM tail."""
    data = bytearray(wvall.PCM_OFFSET)
    data[:9] = b"SY85WVALL"
    data[wvall.WAVE_NAME_OFFSET : wvall.WAVE_NAME_OFFSET + 8] = b"TwoDisk "
    data[wvall.SAMPLE_FLAG_OFFSET] = 1
    runtime = wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET
    data[wvall.WAVE_TABLE_OFFSET : wvall.WAVE_TABLE_OFFSET + 2] = runtime.to_bytes(
        2, "big"
    )
    record = _record(48, base=0x100, loop_start=1, loop_end=3, frames=4)
    data[wvall.SAMPLE_TABLE_OFFSET : wvall.SAMPLE_TABLE_OFFSET + 30] = record
    data += b"".join(word.to_bytes(2, "big", signed=True) for word in (11, 12))
    return bytes(data)


def _wave_only_disk() -> bytes:
    """Disk2: a compact header followed by PCM, with no waveform directory."""
    data = bytearray(wvall.PCM_OFFSET)
    data[:9] = b"SY85WVALL"
    words = [((index * 337) % 24000) - 12000 for index in range(0x0E00)]
    data[wvall.WAVE_DISK_PCM_OFFSET :] = b"".join(
        word.to_bytes(2, "big", signed=True) for word in words
    )
    data[wvall.WAVE_DISK_PCM_OFFSET : wvall.WAVE_DISK_PCM_OFFSET + 4] = b"".join(
        word.to_bytes(2, "big", signed=True) for word in (13, 14)
    )
    return bytes(data)


def _voice_payload() -> bytes:
    length = dumps.FORMATS[dumps.FMT_VOICE][1]
    assert length is not None
    payload = bytearray(length)
    payload[119] = 3  # user wave bank, so the voice references wave samples
    return bytes(payload)


def _disk_bytes(image: bytes) -> bytes:
    """A voice bulk frame followed by a WVALL image."""
    frame = messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, _voice_payload())
    return frame + image


def _source(path: Path, *, image: bytes | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_disk_bytes(_image() if image is None else image))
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


def _write_zip(path: Path, members: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


def _provenance_for(zip_path: Path, member: str) -> str:
    """Stage ``zip_path`` just long enough to learn a member's provenance."""
    with archiveimport.stage_import_source(zip_path) as staged:
        for item in staged.files:
            if item.display_path.endswith(f"!{member}"):
                return item.provenance
    raise AssertionError(f"no staged file for {member!r} in {zip_path}")


def _root_link_count(store: waveassets.WaveAssetStore, record_id: int) -> int:
    connection = sqlite3.connect(store.path)
    try:
        row = connection.execute(
            "SELECT COUNT(*) FROM record_wave_set "
            "WHERE record_id = ? AND role = 'root'",
            (record_id,),
        ).fetchone()
        return int(row[0])
    finally:
        connection.close()


def test_capture_with_provenance_override_stores_exact_provenance(
    tmp_path: Path,
) -> None:
    source = _source(tmp_path / "Disk1" / "set.G01")
    provenance = archiveimport.encode_archive_provenance(
        tmp_path / "pack.zip", ("Disk1/set.G01",)
    )
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        captured = store.capture_source(
            source, period_ns=22675, provenance=provenance
        )
        assert captured is not None
        assert captured.source_path == provenance

        # Without provenance the plain importer path is stored, as before.
        plain = store.capture_source(
            _source(tmp_path / "other" / "set.G01", image=_image(name=b"Other   ")),
            period_ns=22675,
        )
        assert plain is not None
        assert plain.source_path != provenance
        assert plain.source_path.endswith("other/set.G01")


def test_zip_disk1_disk2_layout_captures_with_archive_provenance(
    tmp_path: Path,
) -> None:
    zip_path = _write_zip(
        tmp_path / "pack.zip",
        {
            "Disk1/set.G01": _disk_bytes(_disk1_image()),
            "Disk2/set.G01": _wave_only_disk(),
        },
    )
    provenance = _provenance_for(zip_path, "Disk1/set.G01")
    assert provenance.startswith("archive-v1:")

    row = SimpleNamespace(
        id=1,
        source_path=provenance,
        kind=dumps.VOICE,
        record=_voice_payload(),
        raw=_voice_payload(),
    )
    library = _Library([row])
    failures: list[str] = []
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        # The staging directory from _provenance_for is already gone; the
        # capture materialises from the durable provenance alone.
        linked = libraryassets.capture_and_link(
            store, library, provenance, failures=failures
        )
        assert linked == 1
        assert failures == []

        stored = store.set_for_record(1)
        assert stored is not None
        assert stored.source_path == provenance
        assert "tg500-materialize-" not in stored.source_path
        assert "tg500-import-" not in stored.source_path
        sample = stored.sample(0)
        assert sample is not None
        # Words 13/14 only exist in the sibling Disk2 member.
        assert sample.to_sds().words == (11, 12, 13, 14)


def test_sibling_samples_inside_archive_resolve(tmp_path: Path) -> None:
    zip_path = _write_zip(
        tmp_path / "pack.zip",
        {
            "Disk1/set.G01": _disk_bytes(_image()),
            "Disk1/Samples/sample00.syx": _sds_bytes(0, (11, 12)),
            "Disk1/Samples/sample01.syx": _sds_bytes(1, (13, 14)),
        },
    )
    provenance = _provenance_for(zip_path, "Disk1/set.G01")
    row = SimpleNamespace(
        id=1,
        source_path=provenance,
        kind=dumps.VOICE,
        record=_voice_payload(),
        raw=_voice_payload(),
    )
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        assert libraryassets.capture_and_link(store, _Library([row]), provenance) == 1
        stored = store.set_for_record(1)
        assert stored is not None
        assert stored.source_path == provenance
        first = stored.sample(0)
        assert first is not None
        assert first.rate_source == "sds"
        assert first.period_ns == 45351
        assert first.frames == 2
        assert first.to_sds().words[:2] == (11, 12)


def test_explicit_sds_dir_still_works_for_archive_source(tmp_path: Path) -> None:
    zip_path = _write_zip(
        tmp_path / "pack.zip", {"Disk1/set.G01": _disk_bytes(_image())}
    )
    provenance = _provenance_for(zip_path, "Disk1/set.G01")
    # The SDS files live outside the archive this time.
    sds_dir = tmp_path / "captured"
    sds_dir.mkdir()
    (sds_dir / "sample00.syx").write_bytes(_sds_bytes(0, (21, 22)))
    (sds_dir / "sample01.syx").write_bytes(_sds_bytes(1, (23, 24)))

    row = SimpleNamespace(
        id=1,
        source_path=provenance,
        kind=dumps.VOICE,
        record=_voice_payload(),
        raw=_voice_payload(),
    )
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        linked = libraryassets.capture_and_link(
            store, _Library([row]), provenance, sds_dir=sds_dir
        )
        assert linked == 1
        stored = store.set_for_record(1)
        assert stored is not None
        assert stored.source_path == provenance
        first = stored.sample(0)
        assert first is not None
        assert first.rate_source == "sds"
        assert first.frames == 2
        assert first.to_sds().words[:2] == (21, 22)


def test_recapture_after_staged_temp_deleted(tmp_path: Path) -> None:
    zip_path = _write_zip(
        tmp_path / "pack.zip", {"Disk1/set.G01": _disk_bytes(_image())}
    )
    rows = [
        SimpleNamespace(
            id=1,
            source_path="",
            kind=dumps.VOICE,
            record=_voice_payload(),
            raw=_voice_payload(),
        ),
        SimpleNamespace(
            id=2,
            source_path="",
            kind=dumps.VOICE,
            record=_voice_payload(),
            raw=_voice_payload(),
        ),
    ]
    library = _Library(rows)
    failures: list[str] = []
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        with archiveimport.stage_import_source(zip_path) as staged:
            assert staged.root is not None
            staged_root = staged.root
            member = next(
                item
                for item in staged.files
                if item.display_path.endswith("!Disk1/set.G01")
            )
            provenance = member.provenance
            staged_path = member.local_path
            for row in rows:
                row.source_path = provenance
            assert staged_path.is_file()
            assert (
                libraryassets.capture_and_link(
                    store, library, provenance, failures=failures
                )
                == 2
            )
        # The staging temp is gone; recapture must come from the zip named
        # by the durable provenance.  A fresh row proves the materialised
        # capture really ran again, rather than merely being idempotent.
        assert not staged_path.exists()
        assert not staged_root.exists()
        library.rows.append(
            SimpleNamespace(
                id=3,
                source_path=provenance,
                kind=dumps.VOICE,
                record=_voice_payload(),
                raw=_voice_payload(),
            )
        )
        assert (
            libraryassets.capture_and_link(
                store, library, provenance, failures=failures
            )
            == 1
        )
        assert failures == []
        stored = store.set_for_record(3)
        assert stored is not None
        assert stored.source_path == provenance


def test_reconcile_recaptures_archive_provenance(tmp_path: Path) -> None:
    zip_path = _write_zip(
        tmp_path / "pack.zip", {"Disk1/set.G01": _disk_bytes(_image())}
    )
    provenance = _provenance_for(zip_path, "Disk1/set.G01")
    row = SimpleNamespace(
        id=1,
        source_path=provenance,
        kind=dumps.VOICE,
        record=_voice_payload(),
        raw=_voice_payload(),
    )
    failures: list[str] = []
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        assert libraryassets.wave_source_paths([row]) == [provenance]
        assert libraryassets.reconcile(store, _Library([row]), failures=failures) == 1
        assert failures == []
        stored = store.set_for_record(1)
        assert stored is not None
        assert stored.source_path == provenance


def test_wave_source_paths_archive_member_suffixes(tmp_path: Path) -> None:
    def provenance(member: str) -> str:
        return archiveimport.encode_archive_provenance(
            tmp_path / "pack.zip", (member,)
        )

    rows = [
        SimpleNamespace(source_path=provenance("Disk1/set.G01")),
        SimpleNamespace(source_path=provenance("Disk2/set.g02")),
        # A .syx member is not auto-discovered during a scan, even though
        # it may embed a wave image: direct capture_and_link calls still
        # capture such members when handed the provenance.
        SimpleNamespace(source_path=provenance("Disk1/voice.syx")),
        # Other members are not auto-discovered during a scan either.
        SimpleNamespace(source_path=provenance("Disk1/notes.txt")),
        SimpleNamespace(source_path="archive-v1:not-json"),
        SimpleNamespace(source_path=provenance("Disk1/set.G01")),
    ]
    assert libraryassets.wave_source_paths(rows) == [
        provenance("Disk1/set.G01"),
        provenance("Disk2/set.g02"),
    ]


def test_old_root_link_is_replaced(tmp_path: Path) -> None:
    old_source = _source(tmp_path / "old" / "set.G01")
    new_source = _source(
        tmp_path / "new" / "set.G01", image=_image(name=b"Other   ")
    )
    row = SimpleNamespace(
        id=1,
        source_path=str(old_source),
        kind=dumps.VOICE,
        record=_voice_payload(),
        raw=_voice_payload(),
    )
    library = _Library([row])
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        old = store.capture_source(old_source)
        assert old is not None
        store.link_record(1, old.id, "root")
        assert _root_link_count(store, 1) == 1
        linked = store.set_for_record(1)
        assert linked is not None
        assert linked.id == old.id

        # The row now resolves to a different set: its stale root link is
        # removed and replaced, counting as one written link.
        row.source_path = str(new_source)
        assert libraryassets.capture_and_link(store, library, str(new_source)) == 1

        replaced = store.set_for_record(1)
        assert replaced is not None
        assert replaced.id != old.id
        assert replaced.source_path == str(new_source)
        assert _root_link_count(store, 1) == 1
        assert store.record_ids(old.id) == []
        assert store.record_ids(replaced.id) == [1]

        # Idempotent: the same set again writes nothing.
        assert libraryassets.capture_and_link(store, library, str(new_source)) == 0
        assert _root_link_count(store, 1) == 1
        assert store.set_for_record(1) == replaced


def test_malformed_archive_records_failure_without_raising(tmp_path: Path) -> None:
    corrupt = tmp_path / "bad.zip"
    corrupt.write_bytes(b"not a zip")
    provenances = [
        "archive-v1:not-json",
        archiveimport.encode_archive_provenance(corrupt, ("Disk1/set.G01",)),
        archiveimport.encode_archive_provenance(
            tmp_path / "missing.zip", ("Disk1/set.G01",)
        ),
    ]
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        for provenance in provenances:
            row = SimpleNamespace(
                id=1,
                source_path=provenance,
                kind=dumps.VOICE,
                record=_voice_payload(),
                raw=_voice_payload(),
            )
            failures: list[str] = []
            linked = libraryassets.capture_and_link(
                store, _Library([row]), provenance, failures=failures
            )
            assert linked == 0
            assert failures == [provenance]
            assert store.set_for_record(1) is None
        assert store.stats()["sets"] == 0

        # Reconcile over a malformed provenance counts the failure too,
        # instead of raising or silently treating it as a missing path.
        failures = []
        malformed = provenances[0]
        row = SimpleNamespace(id=1, source_path=malformed)
        assert (
            libraryassets.reconcile(
                store, _Library([row]), [malformed], failures=failures
            )
            == 0
        )
        assert failures == [malformed]
