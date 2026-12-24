# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The library screen's three-step clear-library confirmation.

Every case seeds a real ``SyxLibrary`` and ``WaveAssetStore`` pair in
``tmp_path`` (plus a device manifest beside the sidecar), then drives the
real ``Tg500edApp`` library screen: ``C`` opens the scope confirmation,
a second confirmation states the consequence, and only the exact phrase
``CLEAR LIBRARY`` in the text prompt runs the clear.  Cancelling at any
step -- Esc included -- and any other phrase must leave the records and
assets untouched.  No MIDI port is opened.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from textual.widgets import DataTable, Input, Static

from tg500 import dumps, syxdb, waveassets
from tg500ed import libraryassets
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.libraryclear import LibraryClearError
from tg500ed.syxdbui import LIBRARY_KEY_HINTS, Tg500LibraryScreen
from vinsynlib import syxdb as shared_syxdb
from vinsynlib.ui.confirm import ConfirmScreen
from vinsynlib.ui.prompt import PromptScreen

_EXPECTED_ASSETS = {"samples": 1, "keymaps": 1, "sets": 1, "links": 1}
_ZERO_ASSETS = {"samples": 0, "keymaps": 0, "sets": 0, "links": 0}
_DEVICE_BYTES = b'{"device": "keep-me"}'
_RECORDS = 3


def _library_record(name: str) -> bytes:
    """A synthetic voice record carrying an invented name."""
    length = dumps.FORMATS[dumps.FMT_VOICE][1]
    assert length is not None
    data = bytearray((index * 7 + 3) & 0x7F for index in range(length))
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def _seed_assets(sidecar: Path, record_id: int) -> None:
    """One sample, keymap, set, waveform and link in the sidecar."""
    connection = sqlite3.connect(sidecar)
    try:
        connection.execute(
            "INSERT INTO sample_data"
            " (digest, bits, period_ns, frames, loop_start, loop_end,"
            " loop_type, pcm)"
            " VALUES ('sample-digest', 16, 22675, 4, 1, 3, 0, ?)",
            (b"\x00\x01\x00\x02",),
        )
        connection.execute(
            "INSERT INTO sample_keymap (digest, payload) VALUES ('keymap-digest', ?)",
            (b"\x00",),
        )
        connection.execute(
            "INSERT INTO wave_set"
            " (id, set_digest, source_path, source_container,"
            " panel_assignment)"
            " VALUES (1, 'set-digest', 'source.G01', 'G01', 'CD')"
        )
        connection.execute(
            "INSERT INTO wave_set_sample"
            " (set_id, position, source_number, sample_digest,"
            " keymap_digest)"
            " VALUES (1, 0, 1, 'sample-digest', 'keymap-digest')"
        )
        connection.execute(
            "INSERT INTO wave_set_waveform"
            " (set_id, source_wave, name, from_sample, to_sample,"
            " sample_digests_json)"
            " VALUES (1, 0, 'Test', 1, 1, '[\"sample-digest\"]')"
        )
        connection.execute(
            "INSERT INTO record_wave_set (record_id, set_id, role)"
            " VALUES (?, 1, 'root')",
            (record_id,),
        )
        connection.commit()
    finally:
        connection.close()


def _seed(tmp_path: Path, stem: str) -> tuple[Path, Path, Path]:
    """A seeded library, its sidecar and a device manifest."""
    directory = tmp_path / stem
    directory.mkdir(parents=True, exist_ok=True)
    library_path = directory / "library.db"
    sidecar = Path(libraryassets.asset_path_for(str(library_path)))
    device_state = sidecar.with_name("wave_device_state.json")
    device_state.write_bytes(_DEVICE_BYTES)
    with (
        syxdb.SyxLibrary(str(library_path)) as library,
        waveassets.WaveAssetStore(sidecar) as store,
    ):
        ids = [
            library.insert_record(_library_record(name), kind=syxdb.VOICE)
            for name in ("Alpha", "Beta", "Gamma")
        ]
        assert library.count(inactive=True) == _RECORDS
        _seed_assets(sidecar, ids[0])
        assert store.stats() == _EXPECTED_ASSETS
    return library_path, sidecar, device_state


def _device_snapshot(path: Path) -> tuple[bytes, int]:
    """A manifest's bytes and mtime, for unchanged assertions."""
    return path.read_bytes(), path.stat().st_mtime_ns


def _make_app(library_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=DemoDevice(),
        demo=True,
        library_path=str(library_path),
    )


def _status(screen: Any) -> str:
    return str(screen.query_one("#library-status", Static).render())


def _assert_unchanged(screen: Any) -> None:
    assert screen._library.count(inactive=True) == _RECORDS
    assert screen._asset_store.stats() == _EXPECTED_ASSETS


async def _open_clear(pilot: Any) -> Any:
    """Press ``C`` and return the scope confirmation screen."""
    await pilot.press("C")
    await pilot.pause()
    assert isinstance(pilot.app.screen, ConfirmScreen)
    return pilot.app.screen


async def _confirm(pilot: Any) -> None:
    """Affirm the current confirmation with ``y``."""
    assert isinstance(pilot.app.screen, ConfirmScreen)
    await pilot.press("y")
    await pilot.pause()


async def _type_phrase(pilot: Any, text: str) -> None:
    """Submit ``text`` at the phrase prompt."""
    assert isinstance(pilot.app.screen, PromptScreen)
    pilot.app.screen.query_one(Input).value = text
    await pilot.press("enter")
    await pilot.pause()


def test_clear_binding_and_legend_hint() -> None:
    assert "C clear" in LIBRARY_KEY_HINTS
    bindings = {(b.key, b.action) for b in Tg500LibraryScreen.BINDINGS}  # type: ignore[attr-defined]
    assert ("C", "clear_library") in bindings


@pytest.mark.asyncio
async def test_cancel_at_scope_step_leaves_library_unchanged(
    tmp_path: Path,
) -> None:
    library_path, _sidecar, device_state = _seed(tmp_path, "scope")
    before = _device_snapshot(device_state)
    app = _make_app(library_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, Tg500LibraryScreen)

        confirm = await _open_clear(pilot)
        # Step 1 names the scope: path, counts, removal and what remains.
        prompt = confirm.prompt_text
        assert str(library_path) in prompt
        assert f"{_RECORDS} record" in prompt
        assert "samples 1" in prompt
        assert "metadata" in prompt and "links will be removed" in prompt
        assert "backups" in prompt and "device state" in prompt

        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is screen
        _assert_unchanged(screen)
    assert _device_snapshot(device_state) == before


@pytest.mark.asyncio
async def test_cancel_at_consequence_step_leaves_library_unchanged(
    tmp_path: Path,
) -> None:
    library_path, _sidecar, device_state = _seed(tmp_path, "consequence")
    before = _device_snapshot(device_state)
    app = _make_app(library_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen

        await _open_clear(pilot)
        await _confirm(pilot)
        assert isinstance(app.screen, ConfirmScreen)  # second confirmation
        assert "cannot be undone from this library" in app.screen.prompt_text

        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is screen
        _assert_unchanged(screen)
    assert _device_snapshot(device_state) == before


@pytest.mark.asyncio
async def test_cancel_at_phrase_step_leaves_library_unchanged(
    tmp_path: Path,
) -> None:
    library_path, _sidecar, _state = _seed(tmp_path, "phrase-cancel")
    app = _make_app(library_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen

        await _open_clear(pilot)
        await _confirm(pilot)
        await _confirm(pilot)
        assert isinstance(app.screen, PromptScreen)  # phrase prompt
        assert "CLEAR LIBRARY" in app.screen._prompt_text

        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is screen
        _assert_unchanged(screen)


@pytest.mark.asyncio
async def test_wrong_phrase_leaves_library_unchanged(tmp_path: Path) -> None:
    library_path, _sidecar, _state = _seed(tmp_path, "wrong-phrase")
    app = _make_app(library_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen

        await _open_clear(pilot)
        await _confirm(pilot)
        await _confirm(pilot)
        # Case-sensitive: the lowercase spelling is not the phrase.
        await _type_phrase(pilot, "clear library")
        await pilot.pause()
        assert app.screen is screen
        status = _status(screen)
        assert "refused" in status
        assert "CLEAR LIBRARY" in status
        _assert_unchanged(screen)


@pytest.mark.asyncio
async def test_exact_phrase_clears_library_and_names_backup(
    tmp_path: Path,
) -> None:
    library_path, _sidecar, device_state = _seed(tmp_path, "success")
    before = _device_snapshot(device_state)
    app = _make_app(library_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert len(screen._rows) == _RECORDS
        app._pending_library_assets = ["/pending/source.G01"]

        await _open_clear(pilot)
        await _confirm(pilot)
        await _confirm(pilot)
        await _type_phrase(pilot, "CLEAR LIBRARY")
        await pilot.pause()

        assert app.screen is screen
        assert screen._library.count(inactive=True) == 0
        assert screen._asset_store.stats() == _ZERO_ASSETS
        assert screen._rows == []
        assert screen.query_one(DataTable).row_count == 0
        assert app._pending_library_assets == []

        backups = sorted((tmp_path / "safety").glob("library-clear-*"))
        assert len(backups) == 1
        status = _status(screen)
        assert "library cleared" in status
        assert str(backups[0]) in status
        with syxdb.SyxLibrary(str(backups[0] / "library.db")) as backed_up:
            assert backed_up.count(inactive=True) == _RECORDS
    assert _device_snapshot(device_state) == before


@pytest.mark.asyncio
async def test_backup_failure_refuses_and_leaves_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library_path, _sidecar, device_state = _seed(tmp_path, "backup-fail")
    before = _device_snapshot(device_state)

    def fake_backup(*args: Any, **kwargs: Any) -> list[tuple[Path, Path]]:
        raise OSError("disk full")

    monkeypatch.setattr(shared_syxdb.SyxLibrary, "backup_to", fake_backup)
    app = _make_app(library_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen

        await _open_clear(pilot)
        await _confirm(pilot)
        await _confirm(pilot)
        await _type_phrase(pilot, "CLEAR LIBRARY")
        await pilot.pause()

        assert app.screen is screen
        status = _status(screen)
        assert "refused" in status
        _assert_unchanged(screen)
    assert _device_snapshot(device_state) == before


@pytest.mark.asyncio
async def test_clear_failure_refuses_and_leaves_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library_path, _sidecar, _state = _seed(tmp_path, "clear-fail")

    def fake_clear(library: Any, store: Any = None, **kwargs: Any) -> Any:
        raise LibraryClearError("clear refused by test")

    monkeypatch.setattr("tg500ed.syxdbui.clear_library", fake_clear)
    app = _make_app(library_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen

        await _open_clear(pilot)
        await _confirm(pilot)
        await _confirm(pilot)
        await _type_phrase(pilot, "CLEAR LIBRARY")
        await pilot.pause()

        assert app.screen is screen
        status = _status(screen)
        assert "refused" in status
        assert "clear refused by test" in status
        _assert_unchanged(screen)


@pytest.mark.asyncio
async def test_clear_refuses_while_busy(tmp_path: Path) -> None:
    library_path, _sidecar, _state = _seed(tmp_path, "busy")
    app = _make_app(library_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        screen._chain_live = True
        await pilot.press("C")
        await pilot.pause()
        assert app.screen is screen
        assert not isinstance(app.screen, ConfirmScreen)
        assert "busy" in _status(screen)
        _assert_unchanged(screen)
