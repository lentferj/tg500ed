# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Library import UI wiring: picker, ingest worker, progress, report."""

from __future__ import annotations

import threading
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from textual.widgets import Input, Static

from tg500 import dumps, importer, messages, sds, wvall
from tg500ed import libraryassets, libraryingest
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.libraryingest import IngestSummary
from tg500ed.screens.file_picker import FilePickerScreen
from tg500ed.screens.library_ingest_progress import LibraryIngestProgressScreen
from vinsynlib.ui.library import LibraryScreen
from vinsynlib.ui.modals import ChoiceScreen
from vinsynlib.ui.prompt import PromptScreen


def _make_app(tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=DemoDevice(),
        demo=True,
        library_path=str(tmp_path / "library.db"),
    )


def _syx_bytes(name: str, fill: int = 0x11, mn: int = 0) -> bytes:
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return messages.bulk_dump(0, dumps.FMT_VOICE, 0, mn, bytes(data))


def _write_voice(path: Path, name: str, fill: int = 0x11, mn: int = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_syx_bytes(name, fill, mn))
    return path


# Two samples in one waveform: the first PCM words at base 0, the second at
# base 0x100 (a base low byte is shared with the loop field, so it is 0).
_WAVE_WORDS: tuple[int, ...] = (
    (100, -100, 200, -200) + (0,) * 252 + (300, -300, 400, -400)
)


def _hml(value: int) -> bytes:
    return bytes(((value >> 16) & 0x7F, (value >> 8) & 0xFF, value & 0xFF))


def _mlh(value: int) -> bytes:
    return bytes(((value >> 8) & 0xFF, value & 0xFF, (value >> 16) & 0x7F))


def _wave_record(
    org: int, *, base: int, loop_start: int, loop_end: int, frames: int
) -> bytes:
    raw = bytearray(wvall.SAMPLE_RECORD_LENGTH)
    raw[0] = 0x17
    raw[1] = 0x55
    raw[2] = org
    raw[4] = 0x10
    raw[5] = 0x28
    assert base % 256 == 0
    raw[6:8] = (base >> 8).to_bytes(2, "big")
    raw[8:11] = _hml(base + loop_start - 1)
    raw[11:14] = _mlh(base + loop_end)
    raw[14:17] = _hml(base + frames - 1)
    raw[17:29] = bytes.fromhex("0200013f000000283f3fff00")
    return bytes(raw)


def _wave_image() -> bytes:
    """A small SY85WVALL image with one waveform holding two samples."""
    data = bytearray(wvall.PCM_OFFSET)
    data[:9] = b"SY85WVALL"
    data[wvall.WAVE_NAME_OFFSET : wvall.WAVE_NAME_OFFSET + 8] = b"Test 1  "
    data[wvall.SAMPLE_FLAG_OFFSET : wvall.SAMPLE_FLAG_OFFSET + 2] = b"\x01\x01"
    runtime = wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET
    data[wvall.WAVE_TABLE_OFFSET : wvall.WAVE_TABLE_OFFSET + 2] = runtime.to_bytes(
        2, "big"
    )
    records = (
        _wave_record(48, base=0x000, loop_start=1, loop_end=3, frames=4),
        _wave_record(72, base=0x100, loop_start=5, loop_end=7, frames=4),
    )
    for index, record in enumerate(records):
        start = wvall.SAMPLE_TABLE_OFFSET + index * wvall.SAMPLE_RECORD_LENGTH
        data[start : start + wvall.SAMPLE_RECORD_LENGTH] = record
    pcm = b"".join(word.to_bytes(2, "big", signed=True) for word in _WAVE_WORDS)
    return bytes(data) + pcm


def _wave_voice_payload() -> bytes:
    length = dumps.FORMATS[dumps.FMT_VOICE][1]
    assert length is not None
    payload = bytearray(length)
    payload[119] = 3  # user wave bank, so the voice references wave samples
    payload[dumps.NAME_OFFSET : dumps.NAME_OFFSET + dumps.NAME_LENGTH] = b"TestName"
    return bytes(payload)


def _wave_sds_file(path: Path, *, number: int, words: tuple[int, ...]) -> Path:
    header = sds.SampleHeader(
        channel=0,
        number=number,
        bits=16,
        period_ns=45351,
        frames=len(words),
        loop_start=0,
        loop_end=len(words),
        loop_type=sds.LOOP_FORWARD,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(sds.build_file(sds.SdsSample(header=header, words=words)))
    return path


def _wave_source(tmp_path: Path) -> Path:
    """A .G01-style image with a voice frame and a sibling Samples/ dir."""
    source = tmp_path / "Disk1" / "set.G01"
    source.parent.mkdir(parents=True, exist_ok=True)
    frame = messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, _wave_voice_payload())
    source.write_bytes(frame + _wave_image())
    _wave_sds_file(source.parent / "Samples" / "sample00.syx", number=0, words=(11, 12))
    _wave_sds_file(source.parent / "Samples" / "sample01.syx", number=1, words=(13, 14))
    return source


def _status(screen: Any) -> str:
    return str(screen.query_one("#library-status", Static).render())


def _progress_text(screen: Any) -> str:
    return str(screen.query_one("#ingest-progress-status", Static).render())


async def _wait_until(
    pilot: Any, predicate: Callable[[], bool], tries: int = 200
) -> bool:
    """Pause until ``predicate`` holds; bounded, never sleep-based."""
    for _ in range(tries):
        try:
            if predicate():
                return True
        except Exception:
            pass
        await pilot.pause()
    try:
        return bool(predicate())
    except Exception:
        return False


async def _open_library(pilot: Any, app: Tg500edApp) -> Any:
    app._open_library()
    await pilot.pause()
    screen = app.screen
    assert isinstance(screen, LibraryScreen)
    return screen


async def _wait_finished(
    pilot: Any,
    app: Tg500edApp,
    screen: Any,
    *,
    records: int | None = None,
    needle: str | None = None,
) -> bool:
    def done() -> bool:
        if app.screen is not screen or screen._chain_live:
            return False
        if records is not None and len(screen._library.list_records()) != records:
            return False
        return needle is None or needle in _status(screen)

    return await _wait_until(pilot, done)


def _choice_titled(app: Tg500edApp, title: str) -> bool:
    screen = app.screen
    return isinstance(screen, ChoiceScreen) and screen._title == title


async def _choose_policy(
    pilot: Any, app: Tg500edApp, downs: int = 0, similar_downs: int | None = 0
) -> None:
    """Answer the duplicate policy, then (unless ``None``) similar sounds."""
    assert await _wait_until(pilot, lambda: _choice_titled(app, "Duplicate policy"))
    for _ in range(downs):
        await pilot.press("down")
        await pilot.pause()
    await pilot.press("enter")
    await pilot.pause()
    if similar_downs is None:
        return
    assert await _wait_until(pilot, lambda: _choice_titled(app, "Similar sounds"))
    for _ in range(similar_downs):
        await pilot.press("down")
        await pilot.pause()
    await pilot.press("enter")
    await pilot.pause()


@pytest.mark.asyncio
async def test_directory_via_picker_ctrl_d_imports_all_with_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "src"
    _write_voice(src / "a.syx", "Alpha", 0x11)
    _write_voice(src / "sub" / "b.syx", "Beta", 0x22)
    _write_voice(src / "sub" / "deep" / "c.syx", "Gamma", 0x33)

    real_import = libraryingest.import_path
    started = threading.Event()
    release = threading.Event()

    def slow_import(path: Any, **kwargs: Any) -> Any:
        progress = kwargs.get("progress")
        if progress is not None:
            progress(1, 3, "a.syx")
        started.set()
        release.wait()
        return real_import(path, **kwargs)

    monkeypatch.setattr(libraryingest, "import_path", slow_import)

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = await _open_library(pilot, app)
        app._library_import_folder = str(src)
        await pilot.press("I")
        await pilot.pause()
        picker = app.screen
        assert isinstance(picker, FilePickerScreen)
        assert picker.allow_directories is True
        assert "library" in picker._title.lower()
        try:
            await pilot.press("ctrl+d")
            await pilot.pause()
            await _choose_policy(pilot, app)
            assert await _wait_until(pilot, started.is_set)
            assert await _wait_until(
                pilot,
                lambda: (
                    isinstance(app.screen, LibraryIngestProgressScreen)
                    and app.screen.done == 1
                ),
            )
            progress_screen = app.screen
            assert progress_screen.total == 3
            assert "a.syx" in progress_screen.current
        finally:
            release.set()
        assert await _wait_finished(pilot, app, screen, records=3, needle="imported 3")
        rows = screen._library.list_records()
        assert {row.name for row in rows} == {"Alpha", "Beta", "Gamma"}
        # Plain files keep their plain absolute provenance, never a
        # temporary staging path.
        assert {row.source_path for row in rows} == {
            str(src / "a.syx"),
            str(src / "sub" / "b.syx"),
            str(src / "sub" / "deep" / "c.syx"),
        }
        assert screen._chain_live is False
        assert len(screen.current_rows()) == 3
        # A folder answer remembers its parent, so a sibling folder is one
        # ``⏎`` away on the next open.
        assert app._library_import_folder == str(src.parent)


@pytest.mark.asyncio
async def test_zip_via_picker_imports_archive_records(tmp_path: Path) -> None:
    archive = tmp_path / "pack.zip"
    with zipfile.ZipFile(archive, "w") as pack:
        pack.writestr("Disk1/voice.syx", _syx_bytes("Zipvoice", 0x44, mn=7))

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = await _open_library(pilot, app)
        app._library_import_folder = str(tmp_path)
        await pilot.press("I")
        await pilot.pause()
        assert isinstance(app.screen, FilePickerScreen)
        assert app.screen.allow_directories is True
        for character in "pack":
            await pilot.press(character)
            await pilot.pause()
        await pilot.press("down")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await _choose_policy(pilot, app)
        assert await _wait_finished(pilot, app, screen, records=1, needle="imported 1")
        rows = screen._library.list_records()
        assert [row.name for row in rows] == ["Zipvoice"]
        assert rows[0].source_path.startswith("archive-v1:")
        assert "tg500-import-" not in rows[0].source_path
        assert screen._chain_live is False


@pytest.mark.asyncio
async def test_duplicate_policy_path_bypass_then_discard(tmp_path: Path) -> None:
    source = _write_voice(tmp_path / "voice.syx", "Alpha", 0x11)

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = await _open_library(pilot, app)

        screen.start_ingest(str(source))
        await pilot.pause()
        await _choose_policy(pilot, app, downs=1)  # insert without checking
        assert await _wait_finished(pilot, app, screen, records=1)

        screen.start_ingest(str(source))
        await pilot.pause()
        await _choose_policy(pilot, app, downs=1)
        assert await _wait_finished(pilot, app, screen, records=2)

        screen.start_ingest(str(source))
        await pilot.pause()
        await _choose_policy(pilot, app, downs=3)  # skip same-sound dupes
        assert await _wait_finished(pilot, app, screen, records=2, needle="skipped 1")
        assert screen._chain_live is False


@pytest.mark.asyncio
async def test_cancellation_during_slow_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "src"
    _write_voice(src / "a.syx", "Alpha", 0x11)
    _write_voice(src / "b.syx", "Beta", 0x22)
    _write_voice(src / "c.syx", "Gamma", 0x33)

    started = threading.Event()
    release = threading.Event()

    def fake_import(path: Any, **kwargs: Any) -> IngestSummary:
        library = kwargs["library"]
        progress = kwargs.get("progress")
        cancel = kwargs.get("cancel")
        first = src / "a.syx"
        source = importer.read_import(str(first))
        record = source.records[0]
        library.insert_record(
            record.raw,
            kind=record.kind,
            source_kind=source.container,
            source_path=str(first),
            source_slot=record.mn,
            name=record.name,
        )
        if progress is not None:
            progress(1, 3, "a.syx")
        started.set()
        release.wait()
        return IngestSummary(
            scanned=1,
            imported=1,
            cancelled=bool(cancel is not None and cancel()),
        )

    monkeypatch.setattr(libraryingest, "import_path", fake_import)

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = await _open_library(pilot, app)
        try:
            screen.start_ingest(str(src))
            await pilot.pause()
            await _choose_policy(pilot, app)
            assert await _wait_until(pilot, started.is_set)
            assert await _wait_until(
                pilot,
                lambda: (
                    isinstance(app.screen, LibraryIngestProgressScreen)
                    and app.screen.done == 1
                ),
            )
            await pilot.press("escape")
            await pilot.pause()
            assert isinstance(app.screen, LibraryIngestProgressScreen)
            assert "stopping" in _progress_text(app.screen)
            assert screen._chain_live is True
            assert screen._ingest_cancel is not None
            assert screen._ingest_cancel.is_set()
        finally:
            release.set()
        assert await _wait_finished(pilot, app, screen, records=1, needle="cancelled")
        # The row inserted before the stop stays; the table was rebuilt
        # to show exactly the consistent state.
        assert "imported 1" in _status(screen)
        assert [row.name for row in screen._library.list_records()] == ["Alpha"]
        assert len(screen.current_rows()) == 1
        assert screen._chain_live is False
        assert screen._ingest_cancel is None


@pytest.mark.asyncio
async def test_failure_shows_refused_and_releases_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _write_voice(tmp_path / "voice.syx", "Alpha", 0x11)

    def boom_import(path: Any, **kwargs: Any) -> Any:
        raise RuntimeError("boom ingest")

    monkeypatch.setattr(libraryingest, "import_path", boom_import)

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = await _open_library(pilot, app)
        screen.start_ingest(str(source))
        await pilot.pause()
        await _choose_policy(pilot, app)
        assert await _wait_finished(pilot, app, screen, records=0, needle="boom ingest")
        status = _status(screen)
        assert "import refused" in status
        assert "boom ingest" in status
        assert not isinstance(app.screen, LibraryIngestProgressScreen)
        assert screen._chain_live is False
        assert screen._ingest_cancel is None
        assert screen._ingest_progress is None


@pytest.mark.asyncio
async def test_start_ingest_refuses_while_busy(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write_voice(src / "a.syx", "Alpha", 0x11)

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = await _open_library(pilot, app)
        screen._chain_live = True
        try:
            screen.start_ingest(str(src))
            await pilot.pause()
            assert app.screen is screen
            assert not isinstance(app.screen, ChoiceScreen)
            assert "busy" in _status(screen)
        finally:
            screen._chain_live = False


@pytest.mark.asyncio
async def test_picker_cancel_reports_cancelled_and_keeps_folders(
    tmp_path: Path,
) -> None:
    app = _make_app(tmp_path)
    app._import_folder = "/direct/import"
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = await _open_library(pilot, app)
        app._library_import_folder = str(tmp_path)
        await pilot.press("I")
        await pilot.pause()
        assert isinstance(app.screen, FilePickerScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is screen
        assert "import cancelled" in _status(screen)
        assert app._library_import_folder == str(tmp_path)
        assert app._import_folder == "/direct/import"
        assert screen._chain_live is False


@pytest.mark.asyncio
async def test_persistent_wave_ingest_captures_samples_on_worker(
    tmp_path: Path,
) -> None:
    """A wave-bearing import links samples without the UI-thread store.

    The ingest worker runs on a Textual worker thread, so it must not use
    the screen's SQLite store (created on the UI thread); a fresh store on
    the same persistent path must capture and link instead.
    """
    source = _wave_source(tmp_path)

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = await _open_library(pilot, app)
        assert screen._asset_store is not None
        assert screen._asset_store.path != ":memory:"

        screen.start_ingest(str(source))
        await pilot.pause()
        await _choose_policy(pilot, app)
        assert await _wait_finished(pilot, app, screen, records=1, needle="imported 1")

        summary = screen._last_ingest_summary
        assert summary is not None
        assert summary.imported == 1
        assert summary.linked >= 1
        issue_text = " ".join(
            f"{issue.path} {issue.reason}" for issue in summary.issues
        )
        assert "ProgrammingError" not in issue_text
        assert "sample capture" not in issue_text.lower()

        rows = screen._library.list_records()
        assert len(rows) == 1
        assert libraryassets.asset_marker(screen._asset_store, rows[0]) == "(s)"
        stats = screen._asset_store.stats()
        assert stats["sets"] >= 1
        assert stats["links"] >= 1
        assert screen._chain_live is False


@pytest.mark.asyncio
async def test_memory_wave_ingest_reconciles_on_ui_thread(tmp_path: Path) -> None:
    """An in-memory sidecar passes no store to the worker, then links.

    A fresh ``:memory:`` store on the worker thread would be a separate,
    empty database, so the worker must pass ``store=None``; capturing and
    linking then happens on the UI thread during ``_finish_ingest``.
    """
    source = _wave_source(tmp_path)

    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = await _open_library(pilot, app)
        assert screen._library.path == ":memory:"
        assert screen._asset_store is not None
        assert screen._asset_store.path == ":memory:"

        screen.start_ingest(str(source))
        await pilot.pause()
        await _choose_policy(pilot, app)
        assert await _wait_finished(pilot, app, screen, records=1, needle="imported 1")

        summary = screen._last_ingest_summary
        assert summary is not None
        assert summary.imported == 1
        # No capture ran on the worker (there is no persistent store to
        # reopen there), and nothing failed either.
        assert summary.linked == 0
        issue_text = " ".join(
            f"{issue.path} {issue.reason}" for issue in summary.issues
        )
        assert "ProgrammingError" not in issue_text
        assert "sample capture" not in issue_text.lower()

        rows = screen._library.list_records()
        assert len(rows) == 1
        assert libraryassets.asset_marker(screen._asset_store, rows[0]) == "(s)"
        stats = screen._asset_store.stats()
        assert stats["sets"] >= 1
        assert stats["links"] >= 1
        assert screen._chain_live is False


def _write_preset_voice(path: Path, name: str, total_level: int = 127) -> Path:
    data = bytearray(DemoDevice().voice)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[119] = 0
    data[120], data[121] = 0, 10
    data[117] = total_level
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, bytes(data)))
    return path


async def _answer_prompt(pilot: Any, app: Tg500edApp, text: str | None) -> None:
    """Replace the prompt's text with ``text`` and submit; ``None`` keeps it."""
    assert await _wait_until(pilot, lambda: isinstance(app.screen, PromptScreen))
    if text is not None:
        app.screen.query_one(Input).value = text
        await pilot.pause()
    await pilot.press("enter")
    await pilot.pause()


@pytest.mark.asyncio
async def test_similar_sounds_skip_uses_the_default_threshold(tmp_path: Path) -> None:
    base = _write_preset_voice(tmp_path / "base.syx", "Base")
    near = _write_preset_voice(tmp_path / "near.syx", "Near", total_level=105)

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = await _open_library(pilot, app)
        screen.start_ingest(str(base))
        await pilot.pause()
        await _choose_policy(pilot, app)
        assert await _wait_finished(pilot, app, screen, records=1)

        screen.start_ingest(str(near))
        await pilot.pause()
        await _choose_policy(pilot, app, similar_downs=1)
        assert await _wait_until(pilot, lambda: isinstance(app.screen, PromptScreen))
        assert app.screen.query_one(Input).value == "80"
        await _answer_prompt(pilot, app, None)
        assert await _wait_finished(
            pilot, app, screen, records=1, needle="skipped 1 (1 similar)"
        )
        assert [row.name for row in screen._library.list_records(inactive=True)] == [
            "Base"
        ]
        assert screen._last_ingest_summary.similar_skipped == 1


@pytest.mark.asyncio
async def test_similar_sounds_hide_with_a_typed_threshold_is_remembered(
    tmp_path: Path,
) -> None:
    base = _write_preset_voice(tmp_path / "base.syx", "Base")
    near = _write_preset_voice(tmp_path / "near.syx", "Near", total_level=105)

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = await _open_library(pilot, app)
        screen.start_ingest(str(base))
        await pilot.pause()
        await _choose_policy(pilot, app)
        assert await _wait_finished(pilot, app, screen, records=1)

        screen.start_ingest(str(near))
        await pilot.pause()
        await _choose_policy(pilot, app, similar_downs=2)
        await _answer_prompt(pilot, app, "abc")
        assert "similarity threshold must be a number" in _status(screen)
        await _answer_prompt(pilot, app, "95 %")
        assert await _wait_until(
            pilot,
            lambda: (
                app.screen == screen
                and not screen._chain_live
                and "similar imported hidden" in _status(screen)
            ),
        )
        assert [row.name for row in screen._library.list_records()] == ["Base"]
        assert [row.name for row in screen._library.list_records(hidden_only=True)] == [
            "Near"
        ]

        # The next import opens on the same answers.
        screen.start_ingest(str(near))
        await pilot.pause()
        await _choose_policy(pilot, app, similar_downs=None)
        assert await _wait_until(pilot, lambda: _choice_titled(app, "Similar sounds"))
        choice = app.screen
        assert isinstance(choice, ChoiceScreen)
        assert choice._current == 2
        await pilot.press("enter")
        await pilot.pause()
        assert await _wait_until(pilot, lambda: isinstance(app.screen, PromptScreen))
        assert app.screen.query_one(Input).value == "95"
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen == screen
        assert "import cancelled" in _status(screen)
        assert screen._chain_live is False


@pytest.mark.asyncio
async def test_escape_on_similar_sounds_cancels_before_starting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _write_preset_voice(tmp_path / "base.syx", "Base")
    calls: list[Any] = []
    monkeypatch.setattr(
        libraryingest, "import_path", lambda *a, **k: calls.append((a, k))
    )

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = await _open_library(pilot, app)
        screen.start_ingest(str(source))
        await pilot.pause()
        await _choose_policy(pilot, app, similar_downs=None)
        assert await _wait_until(pilot, lambda: _choice_titled(app, "Similar sounds"))
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen == screen
        assert "import cancelled" in _status(screen)
        assert screen._chain_live is False
        assert calls == []
