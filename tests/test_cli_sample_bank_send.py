# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""``sample-bank-send`` says so when the unit will not overwrite a slot."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tg500 import sds
from tg500ed import cli


def _sample(number: int) -> sds.SdsSample:
    header = sds.SampleHeader(
        channel=0,
        number=number,
        bits=16,
        period_ns=22675,
        frames=4,
        loop_start=0,
        loop_end=4,
        loop_type=sds.LOOP_FORWARD,
    )
    return sds.SdsSample(header=header, words=(1, 2, 3, 4))


class _Client:
    """A unit that, like the TG500, will not overwrite an occupied slot."""

    def __init__(self, occupied: set[int]) -> None:
        self.stored: dict[int, sds.SdsSample] = {n: _sample(n) for n in occupied}
        self.sent: list[int] = []

    def probe(self, number: int) -> Any:
        sample = self.stored.get(number)
        return None if sample is None else sample.header

    def upload_open_loop(self, sample: sds.SdsSample, gap: float = 0) -> None:
        self.sent.append(sample.header.number)
        number = sample.header.number
        while number in self.stored:  # the next free slot
            number += 1
        self.stored[number] = sample

    def download(self, number: int, header: Any = None) -> sds.SdsSample:
        return self.stored[number]


def _args(directory: Path) -> SimpleNamespace:
    return SimpleNamespace(
        dir=str(directory),
        allow_write=True,
        yes=True,
        first=0,
        last=63,
        gap=0,
        settle=0,
        initial_settle=0,
        verify_delay=0,
        no_verify=False,
    )


def _run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    client: _Client,
    numbers: list[int],
) -> None:
    for number in numbers:
        (tmp_path / f"sample{number:02d}.syx").write_bytes(
            sds.build_file(_sample(number))
        )
    monkeypatch.setattr(cli, "_require_sds_writable", lambda device: None)
    monkeypatch.setattr(cli, "_sds_client", lambda device, args: client)
    cli._cmd_sample_bank_send(object(), _args(tmp_path))  # type: ignore[arg-type]


def test_free_slots_send_without_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _Client(occupied=set())
    _run(monkeypatch, tmp_path, client, [4, 5])
    out = capsys.readouterr().out
    assert "warning" not in out and "WARNING" not in out
    assert "2 verified" in out and client.sent == [4, 5]


def test_occupied_slots_are_named_before_anything_is_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _Client(occupied={0, 1})
    _run(monkeypatch, tmp_path, client, [0, 1, 2])
    out = capsys.readouterr().out
    first_send = out.index("[1/3]")
    warning = out.index("slot(s) 000, 001 already hold a sample")
    assert warning < first_send
    assert "stores a dump in the next free slot" in out


def test_a_differing_read_back_explains_an_occupied_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _Client(occupied={0})
    # the stored sample differs from what is sent, as a real older sample would
    client.stored[0] = sds.SdsSample(header=_sample(0).header, words=(9, 9, 9, 9))
    _run(monkeypatch, tmp_path, client, [0])
    out = capsys.readouterr().out
    assert (
        "sample 000: WARNING: read-back differs (the slot was already occupied" in out
    )


def test_a_slot_that_cannot_be_probed_counts_as_free() -> None:
    class Broken:
        def probe(self, number: int) -> Any:
            raise OSError("no reply")

    assert cli._occupied_sample_numbers(Broken(), [0, 1]) == []
