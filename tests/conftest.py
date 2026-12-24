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
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

from __future__ import annotations

import tempfile
from os import PathLike
from pathlib import Path

import pytest

from tg500ed.demo import DemoDevice


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--hardware",
        action="store_true",
        default=False,
        help="also run the opt-in hardware tests",
    )


@pytest.fixture(autouse=True)
def _keep_safety_backups_in_tmp(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Never leak an app safety backup into the system temporary directory.

    The app creates ``pre-arm-``/``pre-send-``/``pre-store-``/``pre-import-``/
    ``pre-init-``/``pre-restore-``/``pre-library-send-`` directories.  Tests
    must not accumulate them in ``/tmp`` or the repo's ``backups/safety``;
    point the safety root at the test's own ``tmp_path`` and redirect any
    other ``pre-`` mkdtemp that did not pass an explicit directory.
    """
    from tg500ed import safety

    monkeypatch.setattr(safety, "SAFETY_BACKUP_ROOT", tmp_path / "safety")
    real_mkdtemp = tempfile.mkdtemp

    def mkdtemp(
        suffix: str | None = None,
        prefix: str | None = None,
        dir: str | PathLike[str] | None = None,
    ) -> str:
        used_prefix = prefix or ""
        if used_prefix.startswith("pre-") and dir is None:
            dir = str(tmp_path)
        return real_mkdtemp(suffix=suffix, prefix=prefix, dir=dir)

    monkeypatch.setattr(tempfile, "mkdtemp", mkdtemp)


@pytest.fixture
def demo_device() -> DemoDevice:
    return DemoDevice()


@pytest.fixture(autouse=True)
def _pilot_pause_waits_for_busy_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let ``pilot.pause()`` also wait for ``run_busy`` jobs.

    A busy job runs in a worker so the popup can animate; without this a
    test that presses a key and pauses would race the worker.  Only the
    ``busy`` worker group is awaited, never unrelated long-running workers.
    """
    from textual.pilot import Pilot

    from vinsynlib.ui.busy import BUSY_GROUP

    original = Pilot.pause

    async def pause(self: Pilot, delay: float | None = None) -> None:  # type: ignore[type-arg]
        jobs = [w for w in self.app.workers if w.group == BUSY_GROUP]
        if jobs:
            await self.app.workers.wait_for_complete(jobs)
        await original(self, delay)

    monkeypatch.setattr(Pilot, "pause", pause)
