from __future__ import annotations

from typing import Any

import pytest
from textual.app import App, ComposeResult
from textual.widgets import Static

from tg500ed.screens.import_progress import ImportProgressScreen


class _BareApp(App[None]):
    """Push one screen over a trivial home screen; no device, no MIDI."""

    _import_running = True
    _library_wave_running = False

    def __init__(self, screen: ImportProgressScreen) -> None:
        super().__init__()
        self._screen = screen

    def compose(self) -> ComposeResult:
        yield Static("home", id="home")

    def on_mount(self) -> None:
        self.push_screen(self._screen)


class _IdleApp(_BareApp):
    """A bare app with no worker running behind the progress dialog."""

    _import_running = False


def _text(screen: ImportProgressScreen, selector: str) -> str:
    return str(screen.query_one(selector, Static).render())


def _phases(screen: ImportProgressScreen) -> str:
    return _text(screen, "#import-progress-phases")


@pytest.mark.asyncio
async def test_phase_counters_persist_across_phases() -> None:
    screen = ImportProgressScreen(total=4)
    app = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.screen is screen

        screen.set_phase("reading", 4, 4)
        await pilot.pause()
        assert _phases(screen) == "read 4/4 · 0 failed"

        screen.set_phase("backup", 2, 4)
        await pilot.pause()
        # The finished reading phase stays visible.
        assert _phases(screen) == "read 4/4 · backed up 2/4 · 0 failed"

        screen.set_phase("samples", 1, 3)
        await pilot.pause()
        assert _phases(screen) == "read 4/4 · backed up 2/4 · samples 1/3 · 0 failed"

        screen.set_phase("writing", 1, 4)
        await pilot.pause()
        assert _phases(screen) == (
            "read 4/4 · backed up 2/4 · samples 1/3 · written 1/4 · 0 failed"
        )
        assert screen.phase_counts == {
            "reading": (4, 4),
            "backup": (2, 4),
            "samples": (1, 3),
            "writing": (1, 4),
        }


@pytest.mark.asyncio
async def test_only_reported_phases_are_shown() -> None:
    screen = ImportProgressScreen(total=2)
    app = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen.set_phase("samples", 1, 2)
        await pilot.pause()
        text = _phases(screen)
        assert text == "samples 1/2 · 0 failed"
        assert "read " not in text
        assert "backed up" not in text
        assert "written" not in text


@pytest.mark.asyncio
async def test_unknown_phase_is_ignored() -> None:
    screen = ImportProgressScreen(total=2)
    app = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen.set_phase("polishing", 1, 2)
        await pilot.pause()
        assert _phases(screen) == "0 failed"
        assert screen.phase_counts == {}


@pytest.mark.asyncio
async def test_set_progress_still_feeds_the_writing_phase() -> None:
    screen = ImportProgressScreen(total=4)
    app = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen.set_phase("reading", 4, 4)
        screen.set_phase("backup", 4, 4)
        screen.set_progress(2, 4, slot=3, name="Alpha", failures=1)
        await pilot.pause()

        assert _phases(screen) == "read 4/4 · backed up 4/4 · written 2/4 · 1 failed"
        # The pre-phase display keeps working exactly as before.
        assert _text(screen, "#import-progress-title") == "importing 2/4"
        assert _text(screen, "#import-progress-current") == "03 Alpha"
        assert "1 failure(s)" in _text(screen, "#import-progress-status")
        assert screen.done == 2
        assert screen.total == 4
        assert screen.failures == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["escape", "q"])
async def test_stop_key_shows_stopping_text_and_stays_mounted(
    key: str,
) -> None:
    stops: list[bool] = []
    screen = ImportProgressScreen(total=4, on_stop=lambda: stops.append(True))
    app = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press(key)
        await pilot.pause()

        assert stops == [True]
        assert screen.should_stop
        assert app.screen is screen
        status = _text(screen, "#import-progress-status")
        assert "stopping after the current record ..." in status

        # The watcher must not dismiss the dialog while the worker runs,
        # so let it fire at least once.
        await pilot.pause(0.5)
        assert app.screen is screen

        # Once the worker is done, the watcher dismisses it as before.
        app._import_running = False
        screen._watch_worker()
        await pilot.pause()
        assert app.screen is not screen


@pytest.mark.asyncio
async def test_stop_with_no_worker_still_dismisses_without_on_stop() -> None:
    stops: list[bool] = []
    screen = ImportProgressScreen(total=4, on_stop=lambda: stops.append(True))
    app = _IdleApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is not screen
        assert stops == []


@pytest.mark.asyncio
async def test_set_phase_before_mount_is_shown_on_mount() -> None:
    screen = ImportProgressScreen(total=4)
    screen.set_phase("reading", 1, 4)
    app: App[Any] = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert _phases(screen) == "read 1/4 · 0 failed"
