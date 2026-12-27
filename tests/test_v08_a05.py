"""A05: public browser entry, ownership, keys, settings and write refusal."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from textual.widgets import DataTable, Static

from tg500 import config, dumps, syxdb
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens import library_send
from tg500ed.screens.library_send import Tg500LibraryPreviewer
from vinsynlib.ui.dedupe import DedupeScreen
from vinsynlib.ui.detail import RecordDetailScreen


@pytest.fixture
def library(tmp_path):
    with syxdb.SyxLibrary(str(tmp_path / "alternate.db")) as store:
        for name, rating in (("Survivor", 5), ("Other", 1)):
            data = bytearray([17] * 206)
            data[dumps.NAME_SLICE] = dumps.encode_name(name)
            store.insert_record(bytes(data), kind="voice", rating=rating)
        yield store


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["k", "b", "enter"])
async def test_real_browser_D_and_keep_best(key, tmp_path, library):
    app = Tg500edApp(demo=True, library_path=library.path)
    async with app.run_test() as pilot:
        await pilot.press("D")
        await pilot.pause()
        assert isinstance(app.screen, DedupeScreen)
        table = app.screen.query_one("#dedupe-table", DataTable)
        assert table.row_count == 2
        assert "Survivor" in str(table.get_row_at(0))
        await pilot.press(key)
        await pilot.pause()
        await pilot.press("y")
        await pilot.pause()
        assert [row.name for row in library.list_records()] == ["Survivor"]


@pytest.mark.asyncio
@pytest.mark.parametrize("injected", [False, True])
async def test_connection_ownership_on_close_and_shutdown(
    injected, monkeypatch, tmp_path, library
):
    close = Mock(wraps=library.close)
    monkeypatch.setattr(library, "close", close)
    monkeypatch.setattr(syxdb, "SyxLibrary", lambda *args, **kwargs: library)
    app = Tg500edApp(demo=True)
    async with app.run_test() as pilot:
        app._open_dedupe(library=library if injected else None)
        await pilot.pause()
        await pilot.press("q")
        await pilot.pause()
        assert close.call_count == (0 if injected else 1)
        if injected:
            assert library.count() == 2
    assert close.call_count == (0 if injected else 1)


@pytest.mark.asyncio
async def test_owned_connection_closed_on_app_shutdown(monkeypatch, library):
    close = Mock(wraps=library.close)
    monkeypatch.setattr(library, "close", close)
    monkeypatch.setattr(syxdb, "SyxLibrary", lambda *args, **kwargs: library)
    app = Tg500edApp(demo=True)
    async with app.run_test() as pilot:
        await pilot.press("D")
        await pilot.pause()
        assert isinstance(app.screen, DedupeScreen)
    close.assert_called_once()


@pytest.mark.asyncio
async def test_locked_preview_does_not_dispatch_or_send(monkeypatch, library):
    device = DemoDevice()
    send = Mock(side_effect=AssertionError("demo must not send"))
    monkeypatch.setattr(device, "send", send, raising=False)
    preview = Mock(wraps=Tg500LibraryPreviewer.preview)

    def call(adapter, *args, **kwargs):
        return preview(adapter, *args, **kwargs)

    monkeypatch.setattr(Tg500LibraryPreviewer, "preview", call)
    app = Tg500edApp(device=device, demo=True)
    async with app.run_test() as pilot:
        app._open_dedupe(library=library)
        await pilot.pause()
        await pilot.press("p", "l")
        await pilot.pause()
        preview.assert_not_called()
        text = str(app.screen.query_one("#dedupe-status", Static).render())
        assert "write gate" in text
        send.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("persistent", [False, True])
async def test_only_explicit_owner_config_persists(
    persistent, tmp_path, monkeypatch, library
):
    monkeypatch.chdir(tmp_path)
    path = str(tmp_path / "owner.toml")
    app = Tg500edApp(demo=True, config_path=path if persistent else None)
    async with app.run_test() as pilot:
        app._open_dedupe(library=library)
        await pilot.pause()
        await pilot.press("a", "p")
        if persistent:
            settings = config.settings()
            assert settings.load_ui_state("library.autopreview", path) is True
            assert settings.load_ui_state("library.autoplay", path) is True
        else:
            assert not Path(app._config_path).exists()


@pytest.mark.asyncio
async def test_arm_callback_and_synchronous_previewer_are_wired(monkeypatch, library):
    gate = SimpleNamespace(armed=False, describe=lambda: "test gate")
    monkeypatch.setattr(library_send, "AppWriteGate", lambda app: gate)
    app = Tg500edApp(demo=True)

    def arm(done):
        gate.armed = True
        done()

    armer = Mock(side_effect=arm)
    monkeypatch.setattr(app, "arm_write_with_popup", armer)
    original = Tg500LibraryPreviewer.preview
    preview = Mock(wraps=original)

    def call(adapter, *args, **kwargs):
        return preview(adapter, *args, **kwargs)

    monkeypatch.setattr(
        Tg500LibraryPreviewer,
        "preview",
        call,
    )
    async with app.run_test() as pilot:
        app._open_dedupe(library=library)
        await pilot.pause()
        await pilot.press("w", "p", "l")
        await pilot.pause()
        armer.assert_called_once()
        preview.assert_called_once()
        assert preview.call_args.kwargs["play"] is True
        # Even with a test UI gate armed, the real adapter refuses demo I/O.
        text = str(app.screen.query_one("#dedupe-status", Static).render())
        assert "no real MIDI port" in text


@pytest.mark.asyncio
async def test_real_D_similar_search_compare_side_and_hide(tmp_path):
    with syxdb.SyxLibrary(str(tmp_path / "similar.db")) as library:
        ids = []
        for name, level in (("Alpha", 127), ("Beta", 105)):
            data = bytearray(DemoDevice().voice)
            data[dumps.NAME_SLICE] = dumps.encode_name(name)
            data[119:122] = bytes((0, 0, 10))
            data[117] = level
            ids.append(library.insert_record(bytes(data), kind="voice"))
        app = Tg500edApp(demo=True, library_path=library.path)
        async with app.run_test() as pilot:
            await pilot.press("D", "s")
            await app.workers.wait_for_complete()
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, DedupeScreen)
            table = screen.query_one("#dedupe-table", DataTable)
            assert table.row_count == 1
            assert "Alpha" in str(table.get_row_at(0))
            assert "Beta" in str(table.get_row_at(0))
            await pilot.press("m", "d")
            assert library.count() == 2  # similar is review-only
            await pilot.press("slash", "b", "e", "t", "a", "enter")
            await pilot.pause()
            assert app.screen is screen
            assert table.row_count == 1  # matches the second side
            await pilot.press("r")
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert table.row_count == 1
            await pilot.press("enter")
            await pilot.pause()
            detail = app.screen
            assert isinstance(detail, RecordDetailScreen)
            text = "\n".join(detail.lines)
            assert "Both voices play the same waveform." in text
            assert "voice total level: 127 → 105" in text
            await pilot.press("escape", "right", "H")
            await pilot.pause()
            assert [row.id for row in library.list_hidden()] == [ids[1]]
            assert library.get(ids[0]).active is True
            assert table.row_count == 0
