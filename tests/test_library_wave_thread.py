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
# WARRANTY; without even the implied warranty of MERCHANTABILITY OR FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""Thread safety: no SQLite connection crosses into the send worker."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from tg500 import sds, waveassets
from tg500ed import librarywavesend
from tg500ed.app import Tg500edApp


@dataclass
class Row:
    id: int
    kind: str
    record: bytes
    name: str = "Piano"
    slot: int = 0


def make_set() -> waveassets.StoredWaveSet:
    """Create a real StoredWaveSet with one waveform and two samples."""
    sample_a = waveassets.StoredSample(
        digest="digest-a",
        number=4,
        bits=16,
        period_ns=22676,
        frames=3,
        loop_start=0,
        loop_end=0,
        loop_type=sds.LOOP_OFF,
        pcm=b"\x00\x0a\x00\x14\x00\x1e",
    )
    sample_b = waveassets.StoredSample(
        digest="digest-b",
        number=5,
        bits=16,
        period_ns=22676,
        frames=4,
        loop_start=1,
        loop_end=3,
        loop_type=sds.LOOP_OFF,
        pcm=b"\x00\x28\x00\x32\x00\x3c\x00\x46",
    )
    waveform = waveassets.StoredWaveform(
        number=2, name="ProPiano", samples=(4, 5), from_sample=4, to_sample=13
    )
    keymap_a = waveassets.StoredKeymap(digest="keymap-a", payload=b"K" * 24)
    keymap_b = waveassets.StoredKeymap(digest="keymap-b", payload=b"M" * 24)
    return waveassets.StoredWaveSet(
        id=1,
        set_digest="set-digest-1-abcdef",
        source_container="Disk1",
        source_path="/path/to/Disk1.G01",
        panel_assignment="unknown",
        samples=(sample_a, sample_b),
        keymaps={4: keymap_a, 5: keymap_b},
        waveforms=(waveform,),
    )


def make_app(tmp_path: Path) -> SimpleNamespace:
    gate = SimpleNamespace(armed=True)
    return SimpleNamespace(
        device=SimpleNamespace(transport=object(), channel=0),
        channel=0,
        library_path=str(tmp_path / "library.sqlite"),
        _import_timeout=2.0,
        port="x",
        demo=False,
        gate=gate,
    )


def voice_payload(bank: int, wave: int) -> bytes:
    payload = bytearray(206)
    payload[119] = bank
    payload[120] = (wave >> 7) & 0x7F
    payload[121] = wave & 0x7F
    return bytes(payload)


class FakeStore:
    """A fake store that tracks whether it was closed and on which thread."""

    def __init__(
        self, sets: list[waveassets.StoredWaveSet], path: str = ":memory:"
    ) -> None:
        self._sets = sets
        self.path = path
        self.closed = False
        self.closed_on_thread: str | None = None
        self.calls: list[tuple[list[int], str]] = []

    def sets_for_records(self, ids: list[int]) -> list[waveassets.StoredWaveSet]:
        import threading

        self.calls.append((list(ids), threading.current_thread().name))
        return list(self._sets)

    def close(self) -> None:
        import threading

        self.closed = True
        self.closed_on_thread = threading.current_thread().name


def test_real_file_backed_store_no_sqlite_thread_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real file-backed store is never used from the worker thread.

    The UI thread resolves and closes the store, then the worker sends the
    pre-resolved sets, so no sqlite3.ProgrammingError can occur.
    """
    # Create a real WaveAssetStore with a file-backed database
    db_path = tmp_path / "wave_assets.sqlite"
    store = waveassets.WaveAssetStore(str(db_path))

    # Capture a source to create a real set
    # We'll use the fake store pattern but with a real store for this test
    wave_set = make_set()

    # Manually insert the set into the real store by using _store_set
    # First we need to create the set in the store
    stored_set = store._store_set(
        wave_set.set_digest,
        SimpleNamespace(
            path=wave_set.source_path,
            container=wave_set.source_container,
            records=[],
        ),  # type: ignore[arg-type]
        list(wave_set.samples),
        dict(wave_set.keymaps),
        wave_set.waveforms,
    )

    # Link a record to this set
    store.link_record(42, stored_set.id, role="root")

    # Verify we can read it back on the UI thread
    sets_ui = store.sets_for_records([42])
    assert len(sets_ui) == 1
    assert sets_ui[0].set_digest == wave_set.set_digest

    # Test the worker path: send_selection with store=None and pre-resolved
    # sets in a real worker thread (ThreadPoolExecutor).
    app = make_app(tmp_path)
    row = Row(42, "voice", voice_payload(3, 2))

    # All slots free so samples go to contiguous slots.
    slots = [
        SimpleNamespace(number=0, occupied=False, frames=0),
        SimpleNamespace(number=1, occupied=False, frames=0),
        SimpleNamespace(number=2, occupied=False, frames=0),
    ]

    captured: dict[str, Any] = {}

    def fake_execute(  # noqa: PLR0913
        plan,
        *,
        device,
        backup_dir,
        samples,
        keymaps,
        record_plan,
        record_writer,
        panel_assignment_confirmed,
    ):
        captured["plan"] = plan
        captured["samples"] = samples
        captured["keymaps"] = keymaps
        captured["backup_dir"] = str(backup_dir)
        captured["panel_assignment_confirmed"] = panel_assignment_confirmed
        record_writer(None)
        return SimpleNamespace(failed=False, record_written=True, summary="ok")

    monkeypatch.setattr("tg500.sampleplan.inventory", lambda *a, **k: slots)
    monkeypatch.setattr("tg500.wavedevice.target_sample_digests", lambda *a, **k: {})
    monkeypatch.setattr("tg500.sampleexec.execute_sample_import", fake_execute)
    monkeypatch.setattr("tg500.sampleexec.sample_ram_error", lambda *a, **k: None)

    written: dict[str, Any] = {}

    def fake_write_rows(_app_obj, rows, *, payloads=None):
        written["rows"] = rows
        written["payloads"] = payloads
        return {"label": "Voice1"}

    monkeypatch.setattr("tg500ed.screens.library_send._write_rows", fake_write_rows)

    # Get the pre-resolved sets on the UI thread
    resolved_sets = store.sets_for_records([42])

    # Close the store on the UI thread (as the fix does)
    store.close()
    # WaveAssetStore doesn't have a 'closed' attribute; verify by trying to use it
    with pytest.raises(sqlite3.ProgrammingError):
        store.sets_for_records([42])

    # Now run send_selection in a worker thread with store=None and pre-resolved sets
    # This should NOT raise sqlite3.ProgrammingError
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            librarywavesend.send_selection,
            app,
            None,  # store is None - the key fix
            [row],
            verify="full",
            cancel=None,
            on_status=None,
            ids=[42],
            sets=resolved_sets,  # pre-resolved sets passed explicitly
        )
        result = future.result()

    # Verify the result
    assert result.sent_samples == 2  # both samples were missing and sent
    assert result.reused_samples == 0
    assert len(result.panel) == 1
    assert result.panel[0][1] == "ProPiano"


def test_send_selection_with_store_none_and_pre_resolved_sets_reaches_record_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pre-resolved sets reach record writing with store=None.

    Monkeypatch execute_sample_import and _write_rows as in
    tests/test_librarywavesend.py.
    """
    app = make_app(tmp_path)
    wave_set = make_set()
    row = Row(7, "voice", voice_payload(3, 2))

    # All slots free - both samples will be planned contiguously starting at slot 0
    slots = [
        SimpleNamespace(number=0, occupied=False, frames=0),
        SimpleNamespace(number=1, occupied=False, frames=0),
        SimpleNamespace(number=2, occupied=False, frames=0),
    ]

    # No samples present on device
    captured: dict[str, Any] = {}

    def fake_execute(  # noqa: PLR0913
        plan,
        *,
        device,
        backup_dir,
        samples,
        keymaps,
        record_plan,
        record_writer,
        panel_assignment_confirmed,
    ):
        captured["plan"] = plan
        captured["samples"] = samples
        captured["keymaps"] = keymaps
        captured["backup_dir"] = str(backup_dir)
        captured["panel_assignment_confirmed"] = panel_assignment_confirmed
        record_writer(None)
        return SimpleNamespace(failed=False, record_written=True, summary="ok")

    monkeypatch.setattr("tg500.sampleplan.inventory", lambda *a, **k: slots)
    monkeypatch.setattr("tg500.wavedevice.target_sample_digests", lambda *a, **k: {})
    monkeypatch.setattr("tg500.sampleexec.execute_sample_import", fake_execute)
    monkeypatch.setattr("tg500.sampleexec.sample_ram_error", lambda *a, **k: None)

    written: dict[str, Any] = {}

    def fake_write_rows(_app_obj, rows, *, payloads=None):
        written["rows"] = rows
        written["payloads"] = payloads
        return {"label": "Voice1"}

    monkeypatch.setattr("tg500ed.screens.library_send._write_rows", fake_write_rows)

    # Call send_selection with store=None and pre-resolved sets
    result = librarywavesend.send_selection(
        app,
        store=None,
        rows=[row],
        verify="full",
        cancel=None,
        on_status=None,
        ids=[7],
        sets=[wave_set],
    )

    # Verify execution reached record writing
    assert written["rows"] == [row]
    assert written["payloads"] is not None
    assert result.sent_samples == 2  # both samples were missing and sent
    assert result.reused_samples == 0
    # Panel should have contiguous slots 0-1 for the two samples
    assert result.panel == ((0, "ProPiano", 0, 1),)


def test_ui_thread_store_closed_after_resolve_worker_receives_same_sets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The UI-thread store is closed after start_library_wave_send resolves sets,
    and the worker receives the same set objects.
    """
    app = Tg500edApp(
        device=cast(Any, SimpleNamespace(transport=object(), channel=0)),
        demo=False,
        port="fake",
        library_path=str(tmp_path / "library.db"),
        config_path=str(tmp_path / "config.toml"),
    )

    wave_set = make_set()

    class TrackingStore:
        def __init__(self) -> None:
            self.closed = False
            self.closed_on_thread: str | None = None
            self.calls: list[tuple[list[int], str]] = []

        def sets_for_records(self, ids: list[int]) -> list[waveassets.StoredWaveSet]:
            import threading

            self.calls.append((list(ids), threading.current_thread().name))
            return [wave_set]

        def close(self) -> None:
            import threading

            self.closed = True
            self.closed_on_thread = threading.current_thread().name

    store = TrackingStore()

    # Track what the worker receives
    worker_received: dict[str, Any] = {}

    def mock_worker(
        rows: list[Any],
        ids: list[int] | None = None,
        sets: list[Any] | None = None,
        row_set_digests: list[str] | None = None,
    ) -> None:
        import threading

        worker_received["thread"] = threading.current_thread().name
        worker_received["rows"] = rows
        worker_received["ids"] = ids
        worker_received["sets"] = sets
        worker_received["row_set_digests"] = row_set_digests
        worker_received["sets_identity"] = [id(s) for s in sets] if sets else None

    monkeypatch.setattr("tg500ed.librarywavesend.asset_store_for", lambda _app: store)
    monkeypatch.setattr(
        "tg500ed.librarywavesend.resolve_record_ids", lambda _app, _rows, **_kw: [1]
    )
    monkeypatch.setattr(app, "_library_wave_worker", mock_worker)
    monkeypatch.setattr(app, "_cancel_import", lambda: None)

    async def run_test():
        async with app.run_test() as pilot:
            await pilot.pause()
            app._import_running = False
            result = app.start_library_wave_send([Row(1, "voice", b"x")])
            assert result is True

    import asyncio

    asyncio.run(run_test())

    # Verify the store was closed on the UI thread
    assert store.closed is True
    assert store.closed_on_thread == "MainThread"
    assert len(store.calls) == 1
    assert store.calls[0][1] == "MainThread"

    # Verify the worker received the same set objects
    assert worker_received["sets"] is not None
    assert len(worker_received["sets"]) == 1
    assert worker_received["sets"][0] is wave_set  # Same object identity
    assert worker_received["ids"] == [1]
    # Note: In test environment, @work(thread=True) runs synchronously on MainThread.
    # The important assertion is that the store was closed on the UI thread before
    # the worker was called, and the worker receives the pre-resolved sets.


def test_send_selection_raises_clear_error_when_no_store_and_no_sets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """send_selection raises a clear error when neither store nor sets are provided."""
    app = make_app(tmp_path)
    row = Row(1, "voice", voice_payload(3, 2))

    with pytest.raises(
        ValueError, match="plan_for_rows requires either store or pre-resolved sets"
    ):
        librarywavesend.send_selection(
            app,
            store=None,
            rows=[row],
            verify="full",
            cancel=None,
            on_status=None,
            ids=[1],
            sets=None,
        )


def test_plan_for_rows_raises_clear_error_when_no_store_and_no_sets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """plan_for_rows raises a clear error when neither store nor sets are provided."""
    app = make_app(tmp_path)
    row = Row(1, "voice", voice_payload(3, 2))

    with pytest.raises(
        ValueError, match="plan_for_rows requires either store or pre-resolved sets"
    ):
        librarywavesend.plan_for_rows(app, store=None, rows=[row], ids=[1], sets=None)
