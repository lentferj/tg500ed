# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Review fixes: ROM slot reads, the stale ``(s)`` marker, refusal navigation."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, "tests")
from test_app_import_write import (
    _fire_import_fence,
    _make_app,
    _memory_bridge,
    _raw_file,
)
from test_review_destination_freshness import (
    _set_device_voice,
    _step,
    _voice_payload,
    _wave_voice_payload,
)

from tg500 import banks, dumps, importplan
from tg500ed.screens.import_plan import ImportPlanScreen
from tg500ed.screens.import_progress import ImportProgressScreen
from tg500ed.screens.import_single import ImportSingleScreen
from vinsynlib.ui.busy import BusyScreen

# -- A: ROM/preset slots ------------------------------------------------------


class _EditBufferDevice:
    """Answers only the edit buffer (mt 127), like a unit with a ROM program."""

    def __init__(self) -> None:
        self.calls: list[tuple[int, int, int]] = []

    def read_record(self, fmt: int, mt: int, mn: int) -> Any:
        self.calls.append((fmt, mt, mn))
        return SimpleNamespace(data=_voice_payload("EditBuf"), name="EditBuf")


def _focus_bank(app: Any, key: str) -> Any:
    index = next(i for i, b in enumerate(app.banks) if b.key == key)
    app.current_bank_index = index
    app._populate_banks()
    app._populate_slots()
    return app.banks[index]


def _status_text(app: Any) -> str:
    return str(getattr(app, "_status_text", "") or "")


@pytest.mark.asyncio
async def test_exact_record_read_refuses_rom_bank(tmp_path: Path) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        fake = _EditBufferDevice()
        app.device = fake
        view = next(b for b in app.banks if b.key == "pre1-voices")
        # The editor path deliberately reads the edit buffer ...
        assert app._stored_record_data(view, 0) is not None
        assert fake.calls == [(dumps.FMT_VOICE, 127, 0)]
        fake.calls.clear()
        # ... the exact path never does.
        assert app._stored_record_data(view, 0, exact=True) is None
        assert fake.calls == []
        # A direct-read bank still reads its own slot.
        user = next(b for b in app.banks if b.key == "int1-voices")
        assert app._stored_record_data(user, 2, exact=True) is not None
        assert fake.calls == [(dumps.FMT_VOICE, 0, 2)]


@pytest.mark.asyncio
async def test_detail_on_rom_slot_explains_instead_of_showing_edit_buffer(
    tmp_path: Path,
) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        fake = _EditBufferDevice()
        app.device = fake
        _focus_bank(app, "pre1-voices")
        await pilot.pause()
        depth = len(app.screen_stack)
        app.action_detail()
        await pilot.pause()
        assert len(app.screen_stack) == depth
        assert "preset (ROM)" in _status_text(app)
        assert "enter" in _status_text(app)
        assert fake.calls == []


@pytest.mark.asyncio
async def test_voice_resolver_returns_none_for_rom_bank(tmp_path: Path) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        fake = _EditBufferDevice()
        app.device = fake
        resolve = app._device_voice_resolver()
        assert resolve(SimpleNamespace(bank="pre1-voices", number=3)) is None
        assert fake.calls == []
        found = resolve(SimpleNamespace(bank="int1-voices", number=3))
        assert found is not None
        assert fake.calls == [(dumps.FMT_VOICE, 0, 3)]


@pytest.mark.asyncio
async def test_favourite_mirror_does_not_use_the_edit_buffer(tmp_path: Path) -> None:
    from tg500 import syxdb

    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    syxdb.SyxLibrary(str(tmp_path / "library.db")).close()  # the file must exist
    async with app.run_test() as pilot:
        await pilot.pause()
        fake = _EditBufferDevice()
        app.device = fake
        view = _focus_bank(app, "pre1-voices")
        slot = view.slots[0]
        assert app._mirror_favourite_to_library((view, slot, view.key, 0)) == 0
        assert fake.calls == []


# -- B: the stale (s) marker -------------------------------------------------


@pytest.mark.asyncio
async def test_sample_marker_is_consumed_and_init_clears_it(tmp_path: Path) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        view = next(b for b in app.banks if b.key == "int1-voices")
        # A sample-voice import leaves its wave update for the refresh.
        app._slot_wave_updates[("int1-voices", 4)] = 7
        app._apply_verified_names([("int1-voices", 4, "SampVoic")])
        assert view.slots[4].wave == 7
        assert ("int1-voices", 4) not in app._slot_wave_updates
        # A refresh from a path that sets no update leaves the slot alone
        # (and never replays the consumed wave).
        view.slots[4].wave = None
        app._apply_verified_names([("int1-voices", 4, "Plain")])
        assert view.slots[4].wave is None


@pytest.mark.asyncio
async def test_init_bank_after_sample_import_clears_marker(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        view = next(b for b in app.banks if b.key == "int1-voices")
        app._slot_wave_updates[("int1-voices", 0)] = _user_wave_of(
            _wave_voice_payload("WaveVoic")
        )
        app._apply_verified_names([("int1-voices", 0, "WaveVoic")])
        assert view.slots[0].wave is not None
        # Initialise the bank: every slot now holds a plain initial voice.
        app.action_arm_write()
        pbank = banks.bank(app.profile_obj, "int1-voices")
        ok = app._init_bank_write(pbank, safety_dir=tmp_path / "init-safety")
        assert ok is True, app._status_text
        await pilot.pause()
        assert view.slots[0].wave is None
        assert mem.sent


def _user_wave_of(data: bytes) -> int | None:
    from tg500ed.app import _user_wave

    return _user_wave(data)


# -- C: refusal navigation ---------------------------------------------------


def _no_progress_or_busy(app: Any) -> None:
    for screen in app.screen_stack:
        assert not isinstance(screen, (ImportProgressScreen, BusyScreen))


async def _wait_for(app: Any, kind: type, tries: int = 400) -> None:
    for _ in range(tries):
        await asyncio.sleep(0.01)
        if isinstance(app.screen, kind):
            return


@pytest.mark.asyncio
async def test_freshness_refusal_returns_to_single_mapping(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Alpha", "Beta"))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        await pilot.press("enter")  # Whole bank
        await pilot.pause()
        await pilot.press("enter")  # first target bank
        await _wait_for(app, ImportSingleScreen)
        assert isinstance(app.screen, ImportSingleScreen)
        app.action_arm_write()
        await pilot.press("ctrl+s")
        await _wait_for(app, ImportPlanScreen)
        assert isinstance(app.screen, ImportPlanScreen)
        # The unit changes after the review, before the write.
        _set_device_voice(mem, 0, "Orig000", marker=0x55)
        mem.sent.clear()
        await pilot.press("ctrl+s")
        await _fire_import_fence(pilot)
        for _ in range(400):
            await asyncio.sleep(0.01)
            if "unit changed" in _status_text(app) and isinstance(
                app.screen, ImportSingleScreen
            ):
                break
        await pilot.pause()
        assert isinstance(app.screen, ImportSingleScreen)
        _no_progress_or_busy(app)
        assert "unit changed" in _status_text(app)
        assert not [w for w in mem.sent if w[:1] == b"\xf0" and b"Alpha" in w]
        assert app._import_running is False


@pytest.mark.asyncio
async def test_bulk_protect_refusal_returns_to_review_without_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        step = _step(3, _voice_payload("Alpha"), "Alpha")
        plan = importplan.ImportPlan(steps=(step,))
        app.action_arm_write()
        calls = {"n": 0}

        def bulk_on() -> bool:
            calls["n"] += 1
            return calls["n"] > 1  # off for the preflight, on once refused

        monkeypatch.setattr(app, "_bulk_protect_on", bulk_on)
        monkeypatch.setattr(app, "_import_plan_write", lambda p, progress=None: False)
        app._start_import_plan(True, plan)
        await _wait_for(app, ImportPlanScreen)
        await pilot.pause()
        assert isinstance(app.screen, ImportPlanScreen)
        _no_progress_or_busy(app)
        assert app._import_running is False
