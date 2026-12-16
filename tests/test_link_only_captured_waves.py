# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Only rows whose wave is in the captured set are linked to it.

A disk's voices may reference waves that live on another disk; capture
leaves them out of the stored set, so linking them would make the later
write fail with "no waveform".  Such rows stay unlinked, and a stale link
is removed.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from tests.test_libraryassets import (
    _capturable_source,
    _image,
    _Library,
    _sds_file,
    _voice_payload,
)
from tg500 import dumps, messages, waveassets
from tg500ed import libraryassets

_PRESENT = _voice_payload(bank=3, number=0)
_ABSENT = _voice_payload(bank=3, number=5)


def _two_voice_source(tmp_path: Path) -> Path:
    source = tmp_path / "Disk1" / "set.G01"
    source.parent.mkdir(parents=True)
    frames = messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, _PRESENT)
    frames += messages.bulk_dump(0, dumps.FMT_VOICE, 0, 1, _ABSENT)
    source.write_bytes(frames + _image())
    _sds_file(source.parent / "Samples" / "sample00.syx", number=0, words=(11, 12))
    _sds_file(source.parent / "Samples" / "sample01.syx", number=1, words=(13, 14))
    return source


def _row(row_id: int, source: Path, payload: bytes) -> SimpleNamespace:
    return SimpleNamespace(
        id=row_id,
        source_path=str(source),
        kind=dumps.VOICE,
        record=payload,
        raw=payload,
    )


def test_only_the_row_with_its_wave_present_is_linked(tmp_path: Path) -> None:
    source = _two_voice_source(tmp_path)
    present, absent = _row(1, source, _PRESENT), _row(2, source, _ABSENT)
    library = _Library([present, absent])
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        assert libraryassets.capture_and_link(store, library, str(source)) == 1
        stored = store.set_for_record(1)
        assert stored is not None
        assert store.set_for_record(2) is None
        assert libraryassets.wave_in_set(present, stored)
        assert not libraryassets.wave_in_set(absent, stored)
        # idempotent
        assert libraryassets.capture_and_link(store, library, str(source)) == 0
        assert store.set_for_record(2) is None
        # the absent-wave row is deliberately unlinked, not "missing"
        rows = [present, absent]
        assert libraryassets.unlinked_rows(store, {1}, rows) == 0
        assert libraryassets.unlinked_rows(store, None, rows) == 0
        assert libraryassets.unlinked_rows(store, set(), rows) == 2


def test_stale_link_of_an_absent_wave_row_is_removed(tmp_path: Path) -> None:
    source = _two_voice_source(tmp_path)
    present, absent = _row(1, source, _PRESENT), _row(2, source, _ABSENT)
    library = _Library([present, absent])
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        libraryassets.capture_and_link(store, library, str(source))
        stored = store.set_for_record(1)
        assert stored is not None
        store.link_record(2, stored.id, "root")  # an earlier broad link
        assert store.set_for_record(2) is not None
        assert libraryassets.capture_and_link(store, library, str(source)) == 0
        assert store.set_for_record(2) is None
        assert store.set_for_record(1) is not None


def test_all_present_rows_are_still_linked(tmp_path: Path) -> None:
    source = _capturable_source(tmp_path)
    rows = [_row(1, source, _PRESENT), _row(2, source, _PRESENT)]
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        assert libraryassets.capture_and_link(store, _Library(rows), str(source)) == 2
        assert libraryassets.needs_assets(rows[0])
