# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Wave RAM window: source manifest and free target sample slots."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import DataTable, Static

from tg500 import wvall
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.sample_ram import (
    SAMPLE_TABLE_ID,
    WAVE_TABLE_ID,
    SampleRamRow,
    SampleRamScreen,
    free_slots_text,
    occupied_sample_numbers,
    wave_ram_total_text,
)

SUMMARY_ID = "#wave-ram-summary"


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


def test_occupied_sample_numbers_counts_mapped_and_frame_rows() -> None:
    rows = [
        SampleRamRow(number=0, mapped=True),
        SampleRamRow(number=1, frames=120),
        SampleRamRow(number=2),
        SampleRamRow(number=3, mapped=False, frames=None),
        SampleRamRow(number=4, mapped=True, frames=80),
    ]

    assert occupied_sample_numbers(rows) == {0, 1, 4}
    assert occupied_sample_numbers([]) == set()


def test_free_slots_text_lists_the_free_numbers() -> None:
    free = [number for number in range(64) if number not in {0, 1, 3}]
    expected = (
        f"free sample slots: {len(free)} of 64 "
        f"({', '.join(str(number) for number in free)})"
    )

    assert free_slots_text({0, 1, 3}) == expected
    assert "2, 4, 5" in free_slots_text({0, 1, 3})


def test_free_slots_text_reports_a_full_unit() -> None:
    assert free_slots_text(range(64)) == "free sample slots: none (64 of 64 in use)"


@pytest.mark.asyncio
async def test_load_source_builds_the_manifest_and_renders_it(
    tmp_path: Path,
) -> None:
    path = tmp_path / "set.G01"
    path.write_bytes(_image())
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        screen = SampleRamScreen(device=None, demo=True)
        app.push_screen(screen)
        await pilot.pause()

        assert screen.manifest is None
        screen._load_source(str(path))

        manifest = screen.manifest
        assert manifest is not None
        assert [wave.name for wave in manifest.waveforms] == ["Test 1", "Test 2"]
        assert [sample.number for sample in manifest.samples] == [0, 1, 2, 3]
        assert manifest.panel_assignment == "unknown"
        assert manifest.provenance == {"source": str(path)}

        text = str(screen.query_one(SUMMARY_ID, Static).render())
        assert "manifest:" in text
        assert "2 waveform(s), 4 sample(s)" in text
        assert "live: sample slots not read yet" in text


@pytest.mark.asyncio
async def test_render_summary_is_safe_without_rows_or_manifest() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        screen = SampleRamScreen(device=None, demo=True)
        app.push_screen(screen)
        await pilot.pause()

        screen._rows = []
        screen._manifest = None
        screen._render_summary()

        text = str(screen.query_one(SUMMARY_ID, Static).render())
        assert "manifest: not built" in text
        assert "live: sample slots not read yet" in text


@pytest.mark.asyncio
async def test_wave_pane_is_hidden_until_a_source_is_loaded(tmp_path: Path) -> None:
    path = tmp_path / "set.G01"
    path.write_bytes(_image())
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        screen = SampleRamScreen(device=None, demo=True)
        app.push_screen(screen)
        await pilot.pause()

        waves = screen.query_one(f"#{WAVE_TABLE_ID}", DataTable)
        samples = screen.query_one(f"#{SAMPLE_TABLE_ID}", DataTable)
        assert waves.display is False
        assert str(samples.styles.width) == "1fr"

        screen._load_source(str(path))
        await pilot.pause()
        assert waves.display is True
        assert str(samples.styles.width) == "66"


def test_wave_ram_total_text_uses_the_shared_constant() -> None:
    assert wave_ram_total_text() == "1024 KB wave RAM"
    assert wave_ram_total_text(total_bytes=512 * 1024) == "512 KB wave RAM"
