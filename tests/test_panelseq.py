# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 or (at your option) any later version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR
# A PARTICULAR PURPOSE. See the GNU General Public License for more details.

"""The proven Wave Edit assignment switch sequence."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tg500 import messages, panelseq, wvall
from tg500ed import cli


def _hml(value: int) -> bytes:
    return bytes(((value >> 16) & 0x7F, (value >> 8) & 0xFF, value & 0xFF))


def _mlh(value: int) -> bytes:
    return bytes(((value >> 8) & 0xFF, value & 0xFF, (value >> 16) & 0x7F))


def _record(
    org: int, *, base: int, loop_start: int, loop_end: int, frames: int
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
    raw[17:29] = bytes.fromhex("0200013f000000283f3fff00")
    return bytes(raw)


def _image() -> bytes:
    data = bytearray(wvall.PCM_OFFSET)
    data[:9] = b"SY85WVALL"
    data[wvall.WAVE_NAME_OFFSET : wvall.WAVE_NAME_OFFSET + 8] = b"Test 1  "
    data[wvall.SAMPLE_FLAG_OFFSET : wvall.SAMPLE_FLAG_OFFSET + 3] = b"\x01" * 3
    runtime = wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET
    data[wvall.WAVE_TABLE_OFFSET : wvall.WAVE_TABLE_OFFSET + 2] = runtime.to_bytes(
        2, "big"
    )
    for index in range(3):
        start = wvall.SAMPLE_TABLE_OFFSET + index * wvall.SAMPLE_RECORD_LENGTH
        data[start : start + wvall.SAMPLE_RECORD_LENGTH] = _record(
            48 + index, base=index * 0x100, loop_start=1, loop_end=3, frames=4
        )
    return bytes(data)


def test_single_sample_sequence_has_no_right_plus() -> None:
    steps = panelseq.assignment_steps(0)
    assert steps[-1] == "enter"
    assert "right" not in steps
    assert len(steps) == 14


def test_first_waveform_sequence_does_not_advance() -> None:
    steps = panelseq.assignment_steps(0, advance=False)

    assert len(steps) == 13
    assert steps[:4] == ("exit", "exit", "exit", "enter")
    assert steps[4] == "edit"


def test_multi_sample_sequence_raises_to_by_extra() -> None:
    steps = panelseq.assignment_steps(2)
    assert steps[-3:] == ("right", "plus", "plus")


def test_negative_extra_is_refused() -> None:
    with pytest.raises(panelseq.PanelSequenceError):
        panelseq.assignment_steps(-1)


def test_waveform_assignments_carry_the_sample_range() -> None:
    image = wvall.parse(_image())

    assignments = panelseq.waveform_assignments(image)

    assert len(assignments) == 1
    number, name, first, last, extra, steps = assignments[0]
    assert (number, name, first, last, extra) == (0, "Test 1", 0, 2, 2)
    assert steps[-3:] == ("right", "plus", "plus")


def test_waveform_assignments_follow_the_requested_order() -> None:
    image = wvall.parse(_image())
    first = image.waveforms[0]
    second = wvall.Waveform(
        index=1,
        name="Test 2",
        samples=(wvall.Sample(1, 48, 1, 127, 0, 1, 3, 4, b""),),
    )
    image = wvall.WaveImage(
        offset=image.offset,
        names=image.names,
        sample_flags=image.sample_flags,
        waveforms=(first, second),
    )

    assignments = panelseq.waveform_assignments(image, [1, 0])

    assert [entry[0] for entry in assignments] == [1, 0]


def test_waveform_assignments_refuse_a_missing_waveform() -> None:
    image = wvall.parse(_image())

    with pytest.raises(panelseq.PanelSequenceError, match="no waveform"):
        panelseq.waveform_assignments(image, [7])


class _Device:
    def __init__(self) -> None:
        self.frames: list[bytes] = []

    def send(self, frame: bytes) -> None:
        self.frames.append(bytes(frame))


def test_panel_tapper_sends_press_and_release() -> None:
    device = _Device()
    tapper = panelseq.PanelTapper(device, press=0, release=0, settle=0)

    tapper.run(panelseq.assignment_steps(0))

    assert len(device.frames) == 28
    assert device.frames[0] == messages.switch_remote(11, True)
    assert device.frames[1] == messages.switch_remote(11, False)


def test_cli_panel_assign_dry_run_is_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "set.G01"
    path.write_bytes(_image())

    def must_not_connect(args: Any) -> Any:
        raise AssertionError("--dry-run must not open the unit")

    monkeypatch.setattr(cli, "_connect", must_not_connect)
    code = cli.main(["panel-assign", str(path), "--dry-run"])

    assert code == 0
    out = capsys.readouterr().out
    assert "W00 Test 1" in out
    assert "To +2" in out
    assert "right plus plus" in out
    assert "no switch was sent" in out


def test_cli_panel_assign_offsets_the_displayed_waveform(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "set.G01"
    path.write_bytes(_image())
    monkeypatch.setattr(cli, "_connect", lambda args: pytest.fail("dry run connected"))

    code = cli.main(["panel-assign", str(path), "--waveform-offset", "26", "--dry-run"])

    assert code == 0
    out = capsys.readouterr().out
    assert "W26 Test 1" in out
    assert out.count("W26:") == 1
