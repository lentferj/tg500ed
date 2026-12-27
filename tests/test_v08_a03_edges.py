# SPDX-License-Identifier: GPL-2.0-or-later
"""Backup guards, failures and in-memory/alternate-library boundaries."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import Static

from tg500 import dumps, syxdb
from tg500ed import libraryassets
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.syxdbui import Tg500LibraryScreen
from vinsynlib import syxdb as shared_syxdb


def _voice(name: str) -> bytes:
    data = bytearray([0x22] * 206)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def _status(screen: object) -> str:
    return str(screen.query_one("#library-status", Static).render())  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_B_refuses_while_busy_without_calling_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = Tg500edApp(
        device=DemoDevice(), demo=True, library_path=str(tmp_path / "library.db")
    )
    async with app.run_test() as pilot:
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, Tg500LibraryScreen)
        called = []

        def forbidden() -> Path:
            called.append(True)
            raise AssertionError("busy backup must not allocate a directory")

        screen._backup_dir = forbidden
        screen._chain_live = True
        await pilot.press("B")
        await pilot.pause()
        assert called == []
        assert "busy" in _status(screen)


@pytest.mark.asyncio
async def test_failed_backup_reports_error_and_releases_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "safety"
    destination.mkdir()
    monkeypatch.setattr("tg500ed.safety.new_safety_dir", lambda prefix: destination)

    def fail(self, target, *, companions=(), force=False):
        raise OSError("invented backup failure")

    monkeypatch.setattr(shared_syxdb.SyxLibrary, "backup_to", fail)
    app = Tg500edApp(
        device=DemoDevice(), demo=True, library_path=str(tmp_path / "library.db")
    )
    async with app.run_test() as pilot:
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, Tg500LibraryScreen)
        await pilot.press("B")
        await pilot.pause()
        assert "library backup failed: invented backup failure" in _status(screen)
        assert screen.chain_live is False


@pytest.mark.asyncio
async def test_memory_backup_copies_nothing_and_does_not_touch_prompt_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "safety"
    destination.mkdir()
    monkeypatch.setattr("tg500ed.safety.new_safety_dir", lambda prefix: destination)
    with syxdb.SyxLibrary(":memory:") as library:
        screen = Tg500LibraryScreen(library)
        assert screen._backup_companions == ()
        app = Tg500edApp(device=DemoDevice(), demo=True)
        async with app.run_test() as pilot:
            await pilot.app.push_screen(screen)
            await pilot.pause()
            await pilot.press("B")
            await pilot.pause()
            assert list(destination.iterdir()) == []
            assert "nothing to copy (in-memory library)" in _status(screen)


def test_companions_follow_alternate_library_path(tmp_path: Path) -> None:
    chosen = tmp_path / "alternate" / "library.db"
    chosen.parent.mkdir()
    sidecar = Path(libraryassets.asset_path_for(str(chosen)))
    with syxdb.SyxLibrary(str(chosen)) as library:
        screen = Tg500LibraryScreen(library)
    assert screen._backup_companions == (
        str(sidecar),
        str(sidecar.with_name("wave_device_state.json")),
    )
    assert screen._backup_dir not in (None, "")
