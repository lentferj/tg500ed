from __future__ import annotations

import dataclasses
from collections.abc import Callable

import pytest
from textual.app import App, ComposeResult
from textual.containers import VerticalScroll
from textual.widgets import Static

from tg500ed.screens.import_report import ImportReport, ImportReportScreen


class _BareApp(App[None]):
    """Push one screen over a trivial home screen; no device, no MIDI."""

    def __init__(
        self,
        screen: ImportReportScreen,
        callback: Callable[[object], None] | None = None,
    ) -> None:
        super().__init__()
        self._screen = screen
        self._callback = callback

    def compose(self) -> ComposeResult:
        yield Static("home", id="home")

    def on_mount(self) -> None:
        if self._callback is None:
            self.push_screen(self._screen)
        else:
            self.push_screen(self._screen, callback=self._callback)


def _text(screen: ImportReportScreen, selector: str) -> str:
    return str(screen.query_one(selector, Static).render())


def _all_text(screen: ImportReportScreen) -> str:
    return "\n".join(str(widget.render()) for widget in screen.query(Static))


def _full_report() -> ImportReport:
    return ImportReport(
        title="Import complete",
        written=3,
        identical=1,
        failed=1,
        unattempted=2,
        in_flight="Int1 voice 04 [b]x[/b]",
        backup_dir="backups/tg500-backup-123",
        undo_lines=(
            "z undoes the last write this session",
            "tg500cli restore backups/tg500-backup-123"
            " --only-changed --allow-write --yes",
        ),
        notes=(
            "samples sent 2, reused 1",
            "panel step pending: assign waveforms",
            "sample RAM is not reverted by record undo",
        ),
        lines=(
            "01 [b]x[/b]: written",
            "02 Plain: identical",
        ),
    )


def test_report_defaults_and_frozen() -> None:
    report = ImportReport(title="Done", written=1, identical=0, failed=0, unattempted=0)
    assert report.in_flight == ""
    assert report.backup_dir == ""
    assert report.undo_lines == ()
    assert report.notes == ()
    assert report.lines == ()
    with pytest.raises(dataclasses.FrozenInstanceError):
        report.written = 9  # type: ignore[misc]


@pytest.mark.asyncio
async def test_report_shows_counts_in_flight_backup_and_detail() -> None:
    report = _full_report()
    screen = ImportReportScreen(report)
    app = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.screen is screen
        assert screen.report == report

        assert _text(screen, "#import-report-title") == "Import complete"
        assert _text(screen, "#import-report-summary") == (
            "written 3, identical 1, failed 1, unattempted 2"
        )
        assert _text(screen, "#import-report-in-flight") == (
            "slot in flight (may be partly written): Int1 voice 04 [b]x[/b]"
        )
        assert _text(screen, "#import-report-backup") == (
            "backup: backups/tg500-backup-123"
        )

        text = _all_text(screen)
        for expected in (
            "z undoes the last write this session",
            "tg500cli restore backups/tg500-backup-123"
            " --only-changed --allow-write --yes",
            "samples sent 2, reused 1",
            "panel step pending: assign waveforms",
            "sample RAM is not reverted by record undo",
            "01 [b]x[/b]: written",
            "02 Plain: identical",
        ):
            assert expected in text

        # Detail runs in (stage order) undo, notes, then the free lines,
        # all inside the scrollable pane.
        scroll = screen.query_one("#import-report-scroll", VerticalScroll)
        scroll_texts = [str(w.render()) for w in scroll.query(Static)]
        assert scroll_texts == [
            "z undoes the last write this session",
            "tg500cli restore backups/tg500-backup-123"
            " --only-changed --allow-write --yes",
            "samples sent 2, reused 1",
            "panel step pending: assign waveforms",
            "sample RAM is not reverted by record undo",
            "01 [b]x[/b]: written",
            "02 Plain: identical",
        ]


@pytest.mark.asyncio
async def test_markup_in_a_name_is_rendered_literally() -> None:
    report = ImportReport(
        title="[b]x[/b] finished",
        written=1,
        identical=0,
        failed=0,
        unattempted=0,
        lines=("[b]x[/b]",),
    )
    screen = ImportReportScreen(report)
    app = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert _text(screen, "#import-report-title") == "[b]x[/b] finished"
        scroll = screen.query_one("#import-report-scroll", VerticalScroll)
        assert [str(w.render()) for w in scroll.query(Static)] == ["[b]x[/b]"]


@pytest.mark.asyncio
async def test_minimal_report_omits_empty_sections() -> None:
    report = ImportReport(
        title="Import complete",
        written=0,
        identical=0,
        failed=0,
        unattempted=0,
    )
    screen = ImportReportScreen(report)
    app = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert _text(screen, "#import-report-summary") == (
            "written 0, identical 0, failed 0, unattempted 0"
        )
        assert list(screen.query("#import-report-in-flight")) == []
        assert list(screen.query("#import-report-backup")) == []
        assert "slot in flight" not in _all_text(screen)
        assert "backup:" not in _all_text(screen)


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["escape", "q", "enter"])
async def test_close_keys_dismiss_with_none(key: str) -> None:
    results: list[object] = []
    screen = ImportReportScreen(_full_report())
    app = _BareApp(screen, callback=results.append)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.screen is screen
        await pilot.press(key)
        await pilot.pause()
        assert app.screen is not screen
        assert results == [None]


@pytest.mark.asyncio
async def test_screen_accepts_report_fields_as_keywords() -> None:
    screen = ImportReportScreen(
        title="Import complete",
        written=1,
        identical=2,
        failed=0,
        unattempted=0,
        lines=("03 Keyword: written",),
    )
    app = _BareApp(screen)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert _text(screen, "#import-report-summary") == (
            "written 1, identical 2, failed 0, unattempted 0"
        )
        assert "03 Keyword: written" in _all_text(screen)
