# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The app's read-only sample phase for the selective/whole import flow."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from textual.widgets import DataTable, Static

from tg500 import dumps, wvall
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.import_plan import ImportPlanScreen
from tg500ed.screens.import_progress import ImportProgressScreen
from tg500ed.screens.import_single import ImportSingleScreen


def _hml(value: int) -> bytes:
    return bytes(((value >> 16) & 0x7F, (value >> 8) & 0xFF, value & 0xFF))


def _mlh(value: int) -> bytes:
    return bytes(((value >> 8) & 0xFF, value & 0xFF, (value >> 16) & 0x7F))


def _record(
    org: int,
    *,
    base: int,
    loop_start: int,
    loop_end: int,
    frames: int,
) -> bytes:
    raw = bytearray(wvall.SAMPLE_RECORD_LENGTH)
    raw[0] = 0x17
    raw[1] = 0x55
    raw[2] = org
    raw[4] = 0x10
    raw[5] = 0x28
    raw[7:9] = base.to_bytes(2, "big")
    raw[8:11] = _hml(base + loop_start - 1)
    raw[11:14] = _mlh(base + loop_end)
    raw[14:17] = _hml(base + frames - 1)
    raw[17:30] = bytes.fromhex("0200013f000000283f3fff00")[:13]
    return bytes(raw)


def _image() -> bytes:
    """A minimal but valid SY85WVALL image with two waveforms."""
    data = bytearray(0x2000)
    data[:9] = b"SY85WVALL"
    for index, name in enumerate((b"Test 1  ", b"Test 2  ")):
        start = wvall.WAVE_NAME_OFFSET + index * wvall.WAVE_NAME_LENGTH
        data[start : start + 8] = name
    data[wvall.SAMPLE_FLAG_OFFSET : wvall.SAMPLE_FLAG_OFFSET + 4] = b"\x03" * 4
    for index, runtime in enumerate(
        (
            wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET,
            wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET + 3 * 30,
        )
    ):
        start = wvall.WAVE_TABLE_OFFSET + index * 2
        data[start : start + 2] = runtime.to_bytes(2, "big")
    records = (
        _record(48, base=0x0000, loop_start=9, loop_end=1359, frames=1500),
        _record(72, base=0x0600, loop_start=229, loop_end=566, frames=660),
        _record(84, base=0x0900, loop_start=185, loop_end=522, frames=540),
        _record(60, base=0x0C00, loop_start=10, loop_end=100, frames=200),
    )
    for index, record in enumerate(records):
        start = wvall.SAMPLE_TABLE_OFFSET + index * wvall.SAMPLE_RECORD_LENGTH
        data[start : start + wvall.SAMPLE_RECORD_LENGTH] = record
    return bytes(data)


def _voice_payload(bank: int = 3, number: int = 1) -> bytes:
    payload = bytearray(206)
    payload[119] = bank
    payload[120] = (number >> 7) & 0x7F
    payload[121] = number & 0x7F
    return bytes(payload)


def _voice_record() -> SimpleNamespace:
    """One voice-shaped record pointing at user-RAM waveform 1."""
    return SimpleNamespace(
        kind=dumps.VOICE,
        name="Alpha",
        raw=_voice_payload(bank=3, number=1),
        source_bank="voice1",
        mn=1,
        index=0,
        source_profile="sy85",
    )


def _app(tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=DemoDevice(),
        demo=True,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )


@pytest.mark.asyncio
async def test_sample_plan_for_import_plans_a_user_ram_voice(tmp_path: Path) -> None:
    path = tmp_path / "set.G01"
    path.write_bytes(_image())
    app = _app(tmp_path)
    record = _voice_record()
    app._import_source = SimpleNamespace(
        path=str(path), container="g01", records=(record,), device=None
    )
    app._import_records = lambda: [record]  # type: ignore[method-assign]

    async with app.run_test() as pilot:
        await pilot.pause()
        plan, image, warnings = app._sample_plan_for_import()

    assert plan is not None
    assert len(plan.samples) >= 1
    assert plan.samples[0].source_number == 3
    assert plan.samples[0].waveform_number == 1
    assert image is not None
    assert [wave.index for wave in image.waveforms] == [0, 1]
    assert any("review-only" in warning for warning in warnings)


@pytest.mark.asyncio
async def test_sample_plan_for_import_needs_a_readable_source_file(
    tmp_path: Path,
) -> None:
    app = _app(tmp_path)
    record = _voice_record()
    app._import_records = lambda: [record]  # type: ignore[method-assign]

    app._import_source = SimpleNamespace(
        path=str(tmp_path / "missing.G01"),
        container="g01",
        records=(record,),
        device=None,
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._sample_plan_for_import() == (None, None, [])

        app._import_source = SimpleNamespace(
            path="", container="g01", records=(record,), device=None
        )
        assert app._sample_plan_for_import() == (None, None, [])


@pytest.mark.asyncio
async def test_sample_plan_for_import_ignores_a_corrupt_image(
    tmp_path: Path,
) -> None:
    path = tmp_path / "set.G01"
    path.write_bytes(b"not a wave image at all")
    app = _app(tmp_path)
    record = _voice_record()
    app._import_source = SimpleNamespace(
        path=str(path), container="g01", records=(record,), device=None
    )
    app._import_records = lambda: [record]  # type: ignore[method-assign]

    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._sample_plan_for_import() == (None, None, [])


@pytest.mark.asyncio
async def test_confirm_import_plan_passes_the_sample_phase(
    tmp_path: Path,
) -> None:
    app = _app(tmp_path)
    image = wvall.parse(_image())
    sample_plan = SimpleNamespace(
        samples=[SimpleNamespace(source_number=3, target_slot=0, waveform_number=1)],
        keymaps=[SimpleNamespace(source_number=3, target_slot=0, waveform_number=1)],
    )
    app._sample_plan_for_import = lambda: (  # type: ignore[method-assign]
        sample_plan,
        image,
        ["review-only"],
    )
    plan = SimpleNamespace(
        steps=[
            SimpleNamespace(
                kind="voice",
                source_name="Alpha",
                root=True,
                target=SimpleNamespace(bank="int1-voices", slot=0),
            )
        ],
        warnings=(),
        skipped=(),
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        app._confirm_import_plan(plan)
        await pilot.pause()

        screen = app.screen
        assert isinstance(screen, ImportPlanScreen)
        assert screen.sample_plan is sample_plan
        table = screen.query_one("#import-plan-samples", DataTable)
        assert table.display is True
        assert table.row_count >= 1
        assert table.get_row_at(0)[0] == "S03"


@pytest.mark.asyncio
async def test_sample_phase_warning_and_escape_reopen_the_same_map(
    tmp_path: Path,
) -> None:
    app = _app(tmp_path)
    record = _voice_record()
    app._import_source = SimpleNamespace(
        path="", container="g01", records=(record,), device=None
    )
    app._import_source_bank = ""
    app._import_target_bank = "int1-voices"
    app._import_mode = "single"
    app._single_mapping_result = [(record, 3)]
    sample_plan = SimpleNamespace(
        samples=[SimpleNamespace(source_number=3, target_slot=0, waveform_number=1)],
        keymaps=[SimpleNamespace(source_number=3, target_slot=0, waveform_number=1)],
    )
    app._sample_plan_for_import = lambda: (  # type: ignore[method-assign]
        sample_plan,
        None,
        ["review-only"],
    )
    record_plan = SimpleNamespace(
        steps=[
            SimpleNamespace(
                kind="voice",
                source_name="Alpha",
                root=True,
                target=SimpleNamespace(bank="int1-voices", slot=3),
            )
        ],
        warnings=(),
        skipped=(),
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        app._confirm_import_plan(record_plan)
        await pilot.pause()

        screen = app.screen
        assert isinstance(screen, ImportPlanScreen)
        notes = str(screen.query_one("#import-plan-notes", Static).render())
        assert "sample: review-only" in notes
        table = screen.query_one("#import-plan-samples", DataTable)
        assert table.row_count >= 1

        await pilot.press("escape")
        await pilot.pause()

        assert isinstance(app.screen, ImportSingleScreen)
        assert app.screen._assignments == {0: 3}
        assert app._import_running is False
        assert not any(
            isinstance(pushed, ImportProgressScreen) for pushed in app.screen_stack
        )


@pytest.mark.asyncio
async def test_sample_phase_rows_are_not_written_on_cancel(tmp_path: Path) -> None:
    app = _app(tmp_path)
    sample_plan = SimpleNamespace(
        samples=[SimpleNamespace(source_number=3, target_slot=0, waveform_number=1)],
        keymaps=[SimpleNamespace(source_number=3, target_slot=0, waveform_number=1)],
    )
    record_plan = SimpleNamespace(
        steps=[
            SimpleNamespace(
                kind="voice",
                source_name="Alpha",
                root=True,
                target=SimpleNamespace(bank="int1-voices", slot=3),
            )
        ],
        warnings=(),
        skipped=(),
    )
    gate = SimpleNamespace(armed=False)
    screen = ImportPlanScreen(
        record_plan, gate=gate, sample_plan=sample_plan, image=None
    )
    results: list[object] = []

    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen, results.append)
        await pilot.pause()

        table = screen.query_one("#import-plan-samples", DataTable)
        assert table.row_count >= 1

        await pilot.press("ctrl+s")
        await pilot.pause()

        assert app.screen is screen
        status = screen.query_one("#import-plan-status", Static)
        assert status.has_class("refused")
        assert table.display is True
        assert table.row_count >= 1
        assert results == []
        assert app._import_running is False
        assert not any(
            isinstance(pushed, ImportProgressScreen) for pushed in app.screen_stack
        )
