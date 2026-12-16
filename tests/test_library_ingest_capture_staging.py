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

"""Ingest sample capture uses the already-staged file, not the archive.

During :func:`tg500ed.libraryingest.import_path` each archive member is
already extracted in the staging tree (sibling ``Disk2``/``Samples``
included), so capture must not decode the archive again through
``archiveimport.materialize_source``.  The stored wave set still carries
the durable ``archive-v1:`` provenance.  Without a usable staged path,
capture materialises the archive exactly as before.
"""

from __future__ import annotations

import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tg500 import archiveimport, dumps, messages, syxdb, waveassets, wvall
from tg500ed import libraryassets
from tg500ed.libraryingest import import_path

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


def _image(
    *, name: bytes = b"Test 1  ", second_frames: int = 4
) -> bytes:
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
        _record(72, base=0x100, loop_start=5, loop_end=7, frames=second_frames),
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


def _voice_payload(*, bank: int = 3) -> bytes:
    length = dumps.FORMATS[dumps.FMT_VOICE][1]
    assert length is not None
    payload = bytearray(length)
    payload[dumps.NAME_SLICE] = dumps.encode_name("Staged")
    payload[119] = bank  # user wave bank 3 references wave samples
    return bytes(payload)


def _performance_payload() -> bytes:
    length = dumps.FORMATS[dumps.FMT_PERF][1]
    assert length is not None
    payload = bytearray(length)
    payload[dumps.NAME_SLICE] = dumps.encode_name("StagedPf")
    payload[119] = 3
    return bytes(payload)


def _disk_bytes(image: bytes) -> bytes:
    """A voice bulk frame followed by a WVALL image."""
    frame = messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, _voice_payload())
    return frame + image


def _source(path: Path, *, image: bytes | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_disk_bytes(_image() if image is None else image))
    return path


def _row(record_id: int, source_path: str, kind: str, payload: bytes) -> Any:
    return SimpleNamespace(
        id=record_id,
        source_path=source_path,
        kind=kind,
        raw=payload,
        record=payload,
    )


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


def _spy_on_materialize(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Count ``archiveimport.materialize_source`` calls, delegating."""
    calls: list[str] = []
    original = archiveimport.materialize_source

    @contextmanager
    def counting(provenance: str, **kwargs: Any) -> Iterator[Path]:
        calls.append(provenance)
        with original(provenance, **kwargs) as staged:
            yield staged

    monkeypatch.setattr(archiveimport, "materialize_source", counting)
    return calls


# --- ingest: staged capture, no re-extraction ---------------------------------


def test_ingest_zip_capture_uses_staged_path_without_materializing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    zip_path = _write_zip(
        tmp_path / "pack.zip",
        {
            "Disk1/set.G01": _disk_bytes(_disk1_image()),
            "Disk2/set.G01": _wave_only_disk(),
        },
    )
    calls = _spy_on_materialize(monkeypatch)
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
            summary = import_path(zip_path, library, store=store)
            rows = library.list_records()
        assert summary.imported == 1
        assert summary.linked == 1
        assert summary.issues == ()
        assert calls == []
        assert len(rows) == 1
        stored = store.set_for_record(rows[0].id)
        assert stored is not None
        assert stored.source_path == rows[0].source_path
        assert stored.source_path.startswith("archive-v1:")
        assert "tg500-import-" not in stored.source_path
        assert "tg500-materialize-" not in stored.source_path
        sample = stored.sample(0)
        assert sample is not None
        # Words 13/14 only exist in the sibling Disk2 member, which is
        # available beside the staged Disk1 file.
        assert sample.to_sds().words == (11, 12, 13, 14)


def test_ingest_capture_failure_is_issue_and_staging_is_cleaned_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    zip_path = _write_zip(
        tmp_path / "pack.zip",
        {"Disk1/set.G01": _disk_bytes(_image(second_frames=0x100))},
    )
    calls = _spy_on_materialize(monkeypatch)
    seen: list[tuple[Path | None, bool]] = []
    original_capture = libraryassets.capture_and_link

    def recording_capture(  # noqa: PLR0913 -- mirrors capture_and_link
        store: Any,
        library: Any,
        source_path: str,
        *,
        period_ns: int | None = None,
        sds_dir: Any = None,
        failures: list[str] | None = None,
        local_path: Any = None,
    ) -> int:
        staged = Path(local_path) if local_path is not None else None
        seen.append((staged, staged.is_file() if staged is not None else False))
        return original_capture(
            store,
            library,
            source_path,
            period_ns=period_ns,
            sds_dir=sds_dir,
            failures=failures,
            local_path=local_path,
        )

    monkeypatch.setattr(libraryassets, "capture_and_link", recording_capture)
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
            summary = import_path(zip_path, library, store=store)
            rows = library.list_records()
        assert summary.imported == 1
        assert summary.linked == 0
        assert len(summary.issues) == 1
        assert "sample capture failed" in summary.issues[0].reason
        assert summary.issues[0].path.endswith("Disk1/set.G01")
        assert calls == []
        assert store.stats()["sets"] == 0
        assert len(rows) == 1
        assert store.set_for_record(rows[0].id) is None
    # The staged member existed during capture and is gone afterwards:
    # import still owns, and cleans up, the staging tree on failure.
    assert len(seen) == 1
    assert seen[0][1] is True
    assert seen[0][0] is not None
    assert not seen[0][0].exists()


# --- direct capture_and_link ----------------------------------------------------


def test_capture_without_local_path_still_materializes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    zip_path = _write_zip(
        tmp_path / "pack.zip", {"Disk1/set.G01": _disk_bytes(_image())}
    )
    provenance = _provenance_for(zip_path, "Disk1/set.G01")
    calls = _spy_on_materialize(monkeypatch)
    row = _row(1, provenance, dumps.VOICE, _voice_payload())
    failures: list[str] = []
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        linked = libraryassets.capture_and_link(
            store, _Library([row]), provenance, failures=failures
        )
        assert linked == 1
        assert failures == []
        assert calls == [provenance]
        stored = store.set_for_record(1)
        assert stored is not None
        assert stored.source_path == provenance


def test_capture_with_local_path_avoids_materializing_missing_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staged = _source(tmp_path / "staged" / "Disk1" / "set.G01")
    provenance = archiveimport.encode_archive_provenance(
        tmp_path / "missing.zip", ("Disk1/set.G01",)
    )
    calls = _spy_on_materialize(monkeypatch)
    row = _row(1, provenance, dumps.VOICE, _voice_payload())
    failures: list[str] = []
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        linked = libraryassets.capture_and_link(
            store,
            _Library([row]),
            provenance,
            failures=failures,
            local_path=staged,
        )
        assert linked == 1
        assert failures == []
        assert calls == []
        stored = store.set_for_record(1)
        assert stored is not None
        assert stored.source_path == provenance
        assert "tg500-materialize-" not in stored.source_path
    # The caller's staged file is not consumed or deleted by capture.
    assert staged.is_file()


def test_malformed_provenance_with_local_path_captures_directly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staged = _source(tmp_path / "staged" / "set.G01")
    provenance = "archive-v1:not-json"
    calls = _spy_on_materialize(monkeypatch)
    row = _row(1, provenance, dumps.VOICE, _voice_payload())
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        linked = libraryassets.capture_and_link(
            store,
            _Library([row]),
            provenance,
            local_path=str(staged),
        )
        assert linked == 1
        assert calls == []
        stored = store.set_for_record(1)
        assert stored is not None
        assert stored.source_path == provenance


@pytest.mark.parametrize("kind", ["missing", "directory"])
def test_unusable_local_path_falls_back_to_materialize(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    zip_path = _write_zip(
        tmp_path / "pack.zip", {"Disk1/set.G01": _disk_bytes(_image())}
    )
    provenance = _provenance_for(zip_path, "Disk1/set.G01")
    local_path = tmp_path / "nope.G01" if kind == "missing" else tmp_path
    calls = _spy_on_materialize(monkeypatch)
    row = _row(1, provenance, dumps.VOICE, _voice_payload())
    failures: list[str] = []
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        linked = libraryassets.capture_and_link(
            store,
            _Library([row]),
            provenance,
            failures=failures,
            local_path=local_path,
        )
        assert linked == 1
        assert failures == []
        assert calls == [provenance]
        stored = store.set_for_record(1)
        assert stored is not None
        assert stored.source_path == provenance


def test_unusable_local_path_with_missing_archive_records_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provenance = archiveimport.encode_archive_provenance(
        tmp_path / "missing.zip", ("Disk1/set.G01",)
    )
    calls = _spy_on_materialize(monkeypatch)
    row = _row(1, provenance, dumps.VOICE, _voice_payload())
    failures: list[str] = []
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        linked = libraryassets.capture_and_link(
            store,
            _Library([row]),
            provenance,
            failures=failures,
            local_path=tmp_path / "nope.G01",
        )
        assert linked == 0
        assert failures == [provenance]
        assert calls == [provenance]
        assert store.set_for_record(1) is None
        assert store.stats()["sets"] == 0


def test_plain_path_ignores_local_path(tmp_path: Path) -> None:
    plain = _source(tmp_path / "plain" / "set.G01")
    decoy = _source(
        tmp_path / "decoy" / "set.G01", image=_image(name=b"Other   ")
    )
    row = _row(1, str(plain), dumps.VOICE, _voice_payload())
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        linked = libraryassets.capture_and_link(
            store, _Library([row]), str(plain), local_path=decoy
        )
        assert linked == 1
        stored = store.set_for_record(1)
        assert stored is not None
        # Plain handling is unchanged: the plain file itself is captured
        # and its own path stored, not the decoy staged file.
        assert stored.source_path == str(plain)
        assert "Test 1" in stored.waveforms[0].name


def test_staged_capture_only_links_user_wave_voice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staged = _source(tmp_path / "staged" / "Disk1" / "set.G01")
    provenance = archiveimport.encode_archive_provenance(
        tmp_path / "missing.zip", ("Disk1/set.G01",)
    )
    calls = _spy_on_materialize(monkeypatch)
    performance = _row(1, provenance, dumps.PERFORMANCE, _performance_payload())
    user = _row(2, provenance, dumps.VOICE, _voice_payload(bank=3))
    preset = _row(3, provenance, dumps.VOICE, _voice_payload(bank=0))
    rows = [performance, user, preset]
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        linked = libraryassets.capture_and_link(
            store,
            _Library(rows),
            provenance,
            local_path=staged,
        )
        assert linked == 1
        assert calls == []
        assert libraryassets.asset_marker(store, user) == "(s)"
        assert libraryassets.asset_marker(store, performance) == ""
        assert libraryassets.asset_marker(store, preset) == ""
        stored = store.set_for_record(user.id)
        assert stored is not None
        assert stored.source_path == provenance
