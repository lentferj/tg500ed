# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The reusable busy popup: shown during the work, gone afterwards."""

from __future__ import annotations

import asyncio
import threading

import pytest
from textual.app import App, ComposeResult
from textual.widgets import LoadingIndicator, Static

from vinsynlib.ui.busy import BusyScreen, run_busy


class _Host(App[None]):
    def compose(self) -> ComposeResult:
        yield Static("host")


@pytest.mark.asyncio
@pytest.mark.parametrize("thread", [True, False])
async def test_popup_shows_while_working_and_hands_back_the_result(
    thread: bool,
) -> None:
    release = threading.Event()
    seen: list[object] = []

    def work() -> str:
        if thread:
            release.wait(5)
        return "done"

    app = _Host()
    async with app.run_test() as pilot:
        run_busy(
            app,
            work,
            lambda result, error: seen.append((result, error)),
            title="Reading",
            message="Reading the unit ...",
            thread=thread,
        )
        await asyncio.sleep(0.1)  # not pilot.pause(): it waits for busy jobs
        if thread:
            assert isinstance(app.screen, BusyScreen)
            assert app.screen.query(LoadingIndicator)
            release.set()
        await pilot.pause(0.3)
        assert not isinstance(app.screen, BusyScreen)
        assert seen == [("done", None)]


@pytest.mark.asyncio
async def test_error_is_reported_and_the_popup_still_closes() -> None:
    seen: list[object] = []

    def boom() -> None:
        raise RuntimeError("no reply")

    app = _Host()
    async with app.run_test() as pilot:
        run_busy(app, boom, lambda result, error: seen.append((result, error)))
        await pilot.pause(0.3)
        assert not isinstance(app.screen, BusyScreen)
        assert seen[0][0] is None
        assert str(seen[0][1]) == "no reply"


@pytest.mark.asyncio
async def test_startup_shows_the_popup_until_the_banks_are_loaded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tg500ed.app import Tg500edApp

    monkeypatch.setattr(Tg500edApp, "_load_device_worker", lambda self: None)
    app = Tg500edApp(port="fake-port", demo=False)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert isinstance(app.screen, BusyScreen)
        app._show_loaded_banks([], "online (fake-port)")
        await pilot.pause()
        assert not isinstance(app.screen, BusyScreen)


@pytest.mark.asyncio
async def test_failed_connect_also_closes_the_popup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tg500ed.app import Tg500edApp

    monkeypatch.setattr(Tg500edApp, "_load_device_worker", lambda self: None)
    app = Tg500edApp(port="fake-port", demo=False)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert isinstance(app.screen, BusyScreen)
        app._load_failed("offline: no reply")
        await pilot.pause()
        assert not isinstance(app.screen, BusyScreen)
