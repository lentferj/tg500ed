from __future__ import annotations

from typing import Any

import pytest
from textual.app import App, ComposeResult
from textual.widgets import ProgressBar, Static

from tg500ed.screens.library_ingest_progress import LibraryIngestProgressScreen


class _BareApp(App[None]):
    """Push one screen over a trivial home screen; no device, no MIDI.

    Deliberately defines no app running flags: the ingest progress screen
    must work (and stay mounted) without consulting any of them.
    """

    def __init__(self, screen: LibraryIngestProgressScreen) -> None:
        super().__init__()
        self._screen = screen

    def compose(self) -> ComposeResult:
        yield Static("home", id="home")

    def on_mount(self) -> None:
        self.push_screen(self._screen)


def _text(screen: LibraryIngestProgressScreen, selector: str) -> str:
    return str(screen.query_one(selector, Static).render())


def _status(screen: LibraryIngestProgressScreen) -> str:
    return _text(screen, "#library-ingest-progress-status")


@pytest.mark.asyncio
async def test_progress_updates_counters_current_path_and_status() -> None:
    screen = LibraryIngestProgressScreen()
    app: App[Any] = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.screen is screen
        assert not screen.should_stop
        assert _text(screen, "#library-ingest-progress-title") == "importing 0/0"
        assert _text(screen, "#library-ingest-progress-current") == "preparing ..."

        screen.set_progress(2, 5, "/music/kits/alpha.wav")
        screen.set_status("reading alpha.wav")
        await pilot.pause()

        assert screen.done == 2
        assert screen.total == 5
        assert screen.current == "/music/kits/alpha.wav"
        assert screen.current_path == "/music/kits/alpha.wav"
        assert screen.current_name == "/music/kits/alpha.wav"
        assert _text(screen, "#library-ingest-progress-title") == "importing 2/5"
        assert (
            _text(screen, "#library-ingest-progress-current")
            == "/music/kits/alpha.wav"
        )
        assert _status(screen) == "reading alpha.wav"
        bar = screen.query_one("#library-ingest-progress-bar", ProgressBar)
        assert bar.total == 5
        assert bar.progress == 2


@pytest.mark.asyncio
async def test_custom_verb_and_progress_before_mount() -> None:
    screen = LibraryIngestProgressScreen(verb="scanning library")
    screen.set_progress(1, 3, "beta.wav")
    app: App[Any] = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.screen is screen
        assert (
            _text(screen, "#library-ingest-progress-title")
            == "scanning library 1/3"
        )
        assert _text(screen, "#library-ingest-progress-current") == "beta.wav"


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["escape", "q"])
async def test_stop_key_calls_on_stop_once_and_shows_stopping(key: str) -> None:
    stops: list[bool] = []
    screen = LibraryIngestProgressScreen(on_stop=lambda: stops.append(True))
    app: App[Any] = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press(key)
        await pilot.pause()

        assert stops == [True]
        assert screen.should_stop
        # The caller owns dismissal: esc/q alone must not pop the screen.
        assert app.screen is screen
        assert "stopping" in _status(screen)

        # A second press is a no-op: on_stop still fired exactly once.
        await pilot.press(key)
        await pilot.pause()
        assert stops == [True]
        assert screen.should_stop
        assert app.screen is screen
        assert "stopping" in _status(screen)


@pytest.mark.asyncio
async def test_request_stop_without_on_stop_and_raising_on_stop() -> None:
    def _boom() -> None:
        raise RuntimeError("worker callback failed")

    screen = LibraryIngestProgressScreen(on_stop=_boom)
    app: App[Any] = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        # The action entry point (esc/q binding target) must not raise
        # even when the callback does.
        screen.action_request_stop()
        await pilot.pause()
        assert screen.should_stop
        assert app.screen is screen
        assert "stopping" in _status(screen)

        # The plain request_stop alias is likewise a one-shot no-op now.
        screen.request_stop()
        await pilot.pause()
        assert "stopping" in _status(screen)


@pytest.mark.asyncio
async def test_safe_updates_and_dismiss_after_removed() -> None:
    screen = LibraryIngestProgressScreen()
    app: App[Any] = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.screen is screen

        assert screen.dismiss_if_present()
        await pilot.pause()
        assert app.screen is not screen

        # Late worker posts after removal: none of these may raise, and a
        # repeated dismiss must not pop the home screen underneath.
        screen.set_progress(4, 5, "/music/kits/late.wav")
        screen.set_status("reading late.wav")
        await pilot.pause()
        assert screen.done == 4
        assert screen.total == 5
        assert screen.current == "/music/kits/late.wav"
        assert not screen.dismiss_if_present()
        await pilot.pause()
        assert app.screen is not screen
        assert _text(app.screen, "#home") == "home"
