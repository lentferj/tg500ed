# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Wave RAM window: 0040SA decoding, SDS rows and source worksheet."""

from __future__ import annotations

import asyncio

import pytest
from textual.widgets import DataTable

from tg500 import messages, wvall
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.sample_ram import (
    SAMPLE_TABLE_ID,
    SampleRamScreen,
    decode_sample_frame,
    key_from_code,
    read_sample_rows,
    wave_rows,
)


def _sample(
    number: int = 0, *, low: int = 1, high: int = 71, org: int = 48
) -> wvall.Sample:
    return wvall.Sample(
        index=number,
        original_key=org,
        low_key=low,
        high_key=high,
        base=0,
        loop_start=0,
        loop_end=100,
        frames=100,
        raw=b"\x00" * 30,
    )


def _frame(number: int, payload: bytes) -> bytes:
    return messages.bulk_dump(15, "0040SA", 0, number, payload)


def _empty_payload(number: int) -> bytes:
    return f"SAMPLE{number + 1:02d}".encode().ljust(8) + bytes(16)


class _FakeDevice:
    """A Bridge-shaped reader returning canned 0040SA frames."""

    device_number = 15
    transport = None

    def __init__(self) -> None:
        self.timeout = 2.0
        self.requests: list[tuple[str, int, int]] = []
        self.frames = []
        for number in range(64):
            if number < 3:
                payload = wvall.keymap_payload(
                    _sample(number), volume=0, name=f"SAMPLE{number + 1:02d}".encode()
                )
            else:
                payload = _empty_payload(number)
            self.frames.append(_frame(number, payload))

    def read_bulk_frame(self, fmt: str, mt: int, mn: int) -> bytes:
        self.requests.append((fmt, mt, mn))
        return self.frames[mn]

    def read_record(self, *args: object, **kwargs: object) -> object:
        raise RuntimeError("no setup in this fake")


def test_key_from_code_roundtrip() -> None:
    assert key_from_code(0) == 1
    assert key_from_code(wvall.key_code(48)) == 48
    assert key_from_code(wvall.key_code(71)) == 71
    assert key_from_code(wvall.key_code(72)) == 72
    assert key_from_code(wvall.key_code(127) | 0x8000) == 127


def test_decode_sample_frame_reads_the_editable_fields() -> None:
    payload = wvall.keymap_payload(_sample(0), volume=0, name=b"SAMPLE01")
    row = decode_sample_frame(0, _frame(0, payload))

    assert row.number == 0
    assert row.original_key == 48
    assert row.low_key == 1
    assert row.high_key == 71
    assert row.panel_pitch == 0
    assert row.loop_text == "fwd"
    assert row.panel_volume == 127
    assert row.mapped is True
    assert row.state == "map"
    assert row.name == "SAMPLE01"


def test_empty_frame_is_not_mapped() -> None:
    row = decode_sample_frame(9, _frame(9, _empty_payload(9)))
    assert row.mapped is False
    assert row.state == "empty"


def test_read_sample_rows_covers_every_slot() -> None:
    device = _FakeDevice()
    rows = read_sample_rows(device, first=0, last=63, timeout=0.1)

    assert len(rows) == 64
    assert device.timeout == 2.0  # restored
    assert [row.number for row in rows] == list(range(64))
    assert rows[0].mapped is True
    assert rows[0].high_key == 71
    assert rows[3].mapped is False
    assert {request[0] for request in device.requests} == {"0040SA"}


def test_wave_rows_from_a_source_image() -> None:
    names = tuple(["InitWave"] * 64)
    image = wvall.WaveImage(
        offset=0,
        names=names,
        sample_flags=bytes([1] * 48 + [0] * 16),
        waveforms=(
            wvall.Waveform(index=0, name="Synth 1", samples=(_sample(0), _sample(1))),
            wvall.Waveform(index=1, name="Synth 2", samples=(_sample(3),)),
        ),
    )
    rows = wave_rows(image)

    assert len(rows) == 64
    assert rows[0].name == "Synth 1"
    assert rows[0].samples == (0, 1)
    assert rows[0].samples_text == "00-01"
    assert rows[1].name == "Synth 2"
    assert rows[1].first == 3 and rows[1].last == 3
    assert rows[2].state == "unused"


@pytest.mark.asyncio
async def test_wave_ram_binding_opens_the_window() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.press("W")
        await pilot.pause()
        assert isinstance(app.screen, SampleRamScreen)


@pytest.mark.asyncio
async def test_demo_window_reads_no_unit() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.press("W")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, SampleRamScreen)
        for _ in range(20):
            await asyncio.sleep(0.01)
            if screen._rows:
                break
        assert screen._rows == []


@pytest.mark.asyncio
async def test_window_waits_for_a_late_connection() -> None:
    """W opened before the startup bridge exists must pick it up later."""
    fake = _FakeDevice()
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as _pilot:
        screen = SampleRamScreen(
            device=None,
            demo=False,
            device_provider=lambda: fake,
        )
        app.push_screen(screen)
        for _ in range(200):
            await asyncio.sleep(0.01)
            if screen._rows:
                break
        assert len(screen._rows) == 64
        assert screen._rows[0].mapped is True


@pytest.mark.asyncio
async def test_window_renders_a_fake_sample_map() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as _pilot:
        screen = SampleRamScreen(device=_FakeDevice(), demo=False)
        app.push_screen(screen)
        for _ in range(100):
            await asyncio.sleep(0.01)
            if screen._rows:
                break
        screen._render_samples()
        table = screen.query_one(f"#{SAMPLE_TABLE_ID}", DataTable)
        assert table.row_count == 64
        assert table.get_row_at(0)[1] == "map"
        assert table.get_row_at(3)[1] == "empty"
