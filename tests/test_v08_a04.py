# SPDX-License-Identifier: GPL-2.0-or-later
"""TG500 adapters for the shared dedupe screen, using invented records."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from tg500 import dumps, waveassets
from tg500ed import libraryassets
from tg500ed.screens import library_dedupe as adapters


def _row(ident: int, *, level: int, slot: int = 2) -> SimpleNamespace:
    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name(f"Test {ident}")
    data[117] = level
    data[119] = 3
    data[121] = slot
    return SimpleNamespace(
        id=ident,
        kind="voice",
        record=bytes(data),
        name=f"Test {ident}",
        sound_digest=f"invented-{ident}",
    )


def test_provider_opens_in_worker_resolves_content_and_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "assets.db"
    with waveassets.WaveAssetStore(path):
        pass
    calls = []

    class TrackedStore(waveassets.WaveAssetStore):
        def __init__(self, path):
            calls.append(("open", threading.get_ident(), str(path)))
            super().__init__(path)

        def waveform_signature(self, record_id, wave_number):
            calls.append(("wave", threading.get_ident(), record_id, wave_number))
            return ("same invented sample", "keymap", "pitch")

        def close(self):
            calls.append(("close", threading.get_ident()))
            super().close()

    monkeypatch.setattr(waveassets, "WaveAssetStore", TrackedStore)
    provider = adapters.make_similar_provider(path)
    assert calls == []
    reports = []
    errors = []

    def run():
        try:
            reports.append(
                provider(
                    (_row(1, level=127), _row(2, level=105, slot=9)),
                    lambda: False,
                    lambda done, total: None,
                )
            )
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert errors == []
    assert len(reports[0].pairs) == 1
    assert calls[0][0] == "open" and calls[-1][0] == "close"
    assert all(call[1] == thread.ident for call in calls)
    assert [call[2:] for call in calls if call[0] == "wave"] == [(1, 2), (2, 9)]
    lines = "\n".join(adapters.compare_pair_lines(reports[0].pairs[0]))
    assert "Both voices play the same waveform." in lines
    assert "voice total level" in lines and "127" in lines and "105" in lines


@pytest.mark.parametrize("existing", [False, True])
def test_missing_or_unreadable_wave_data_stays_unverified(
    tmp_path: Path, existing: bool
) -> None:
    path = tmp_path / "unavailable.db"
    if existing:
        path.write_text("not a database")
    report = adapters.make_similar_provider(path)(
        (_row(1, level=127), _row(2, level=105)),
        lambda: False,
        lambda done, total: None,
    )
    assert report.unverified == 2 and report.pairs == ()
    assert path.exists() is existing


def test_provider_propagates_cancellation() -> None:
    rows = (_row(1, level=127), _row(2, level=105))
    for row in rows:
        data = bytearray(row.record)
        data[119] = 0
        row.record = bytes(data)
    report = adapters.make_similar_provider(None)(
        rows,
        lambda: True,
        lambda done, total: None,
    )
    assert report.cancelled


def test_guard_is_live_and_never_creates_absent_sidecar(tmp_path: Path) -> None:
    library = tmp_path / "library.db"
    path = Path(libraryassets.asset_path_for(str(library)))
    row = _row(17, level=127)
    guard = adapters.make_asset_guard(library)
    assert guard(row) is None
    assert not path.exists()
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE record_wave_set(record_id INTEGER)")
    assert guard(row) is None
    with sqlite3.connect(path) as connection:
        connection.execute("INSERT INTO record_wave_set VALUES (?)", (row.id,))
    reason = guard(row)
    assert isinstance(reason, str) and "H" in reason
    with sqlite3.connect(path) as connection:
        connection.execute("DELETE FROM record_wave_set")
    assert guard(row) is None


def test_existing_corrupt_sidecar_refuses(tmp_path: Path) -> None:
    library = tmp_path / "library.db"
    path = Path(libraryassets.asset_path_for(str(library)))
    path.write_text("invented damaged database")
    before = path.read_bytes()
    reason = adapters.make_asset_guard(library)(_row(1, level=127))
    assert isinstance(reason, str) and reason
    assert path.read_bytes() == before


def test_alternate_library_ignores_wrong_store(tmp_path: Path) -> None:
    default_dir, alternate_dir = tmp_path / "default", tmp_path / "alternate"
    default_dir.mkdir()
    alternate_dir.mkdir()
    alternate = alternate_dir / "library.db"
    path = Path(libraryassets.asset_path_for(str(alternate)))
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE record_wave_set(record_id INTEGER)")
        connection.execute("INSERT INTO record_wave_set VALUES (1)")
    default_path = libraryassets.asset_path_for(str(default_dir / "library.db"))
    with waveassets.WaveAssetStore(default_path) as default_store:
        guard = adapters.make_asset_guard(alternate, asset_store=default_store)
        assert guard(_row(1, level=127)) is not None
        assert guard(_row(2, level=127)) is None


def test_memory_guard_uses_injected_store_without_owning_it() -> None:
    with waveassets.WaveAssetStore(":memory:") as store:
        guard = adapters.make_asset_guard(":memory:", asset_store=store)
        assert guard(_row(1, level=127)) is None
        assert store.has_link(1) is False
    assert guard(_row(1, level=127)) is not None
