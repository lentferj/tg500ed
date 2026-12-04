from __future__ import annotations

from pathlib import Path

import pytest

from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from vinsynlib.ui.library import LibraryScreen


def _make_app(tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=DemoDevice(),
        demo=True,
        library_path=str(tmp_path / "library.db"),
    )


@pytest.mark.asyncio
async def test_library_binding_opens_library(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("L")
        await pilot.pause()
        assert isinstance(app.screen, LibraryScreen)
        assert str(app.screen._library.path) == str(tmp_path / "library.db")


@pytest.mark.asyncio
async def test_library_has_import_and_capture_sources(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        assert getattr(screen, "_import_source", None) is not None
        assert getattr(screen, "_capture_source", None) is not None


@pytest.mark.asyncio
async def test_library_import_key_opens_prompt(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        await pilot.press("I")
        await pilot.pause()
        from vinsynlib.ui.prompt import PromptScreen

        assert isinstance(app.screen, PromptScreen)


@pytest.mark.asyncio
async def test_demo_library_default_is_memory_only(tmp_path: Path) -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        assert isinstance(app.screen, LibraryScreen)
        assert app.screen._library.path == ":memory:"


@pytest.mark.asyncio
async def test_capture_source_uses_the_visible_slot(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        from vinsynlib.ui.library import LibraryScreen

        assert isinstance(app.screen, LibraryScreen)
        source = app.screen._capture_source  # type: ignore[attr-defined]
        assert source is not None
        app.query_one("#slot-table").move_cursor(row=2)  # type: ignore[attr-defined]
        await pilot.pause()
        items = source.items()
        assert len(items) == 1
        assert items[0].slot == 2
        assert items[0].name == "Demo Voice 3"
        assert items[0].kind == "voice"
        assert len(items[0].record) == 206
