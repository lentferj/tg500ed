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

"""Explicit drum-bank snapshot reads at absolute slot 63 (synthetic only)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from tg500 import banks, dumps, importplan
from tg500.importer import ImportSource, SourceRecord

_LEGACY = ["int1-voices", "int2-voices", "int1-performances", "multi"]


def drum_payload(name: str = "Kit", marker: int = 0) -> bytes:
    data = bytearray(675)
    data[0] = marker
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def multi_payload(name: str = "Multi1") -> bytes:
    data = bytearray(254)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def voice_payload(name: str = "INIT") -> bytes:
    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


class _FakeRecord:
    def __init__(self, data: bytes) -> None:
        self.data = data


class _FakeDevice:
    """Synthetic ``read_record`` fake recording every call."""

    def __init__(
        self,
        payload: bytes | None = None,
        *,
        payloads: dict[tuple[str, int | None, int], bytes] | None = None,
        fail_on_call: int | None = None,
        exc: Exception | None = None,
    ) -> None:
        self.payload = drum_payload() if payload is None else payload
        self.payloads = payloads or {}
        self.fail_on_call = fail_on_call
        self.exc = exc
        self.calls: list[tuple[str, int | None, int]] = []

    def read_record(
        self, fmt: str, memory_type: int | None, number: int
    ) -> _FakeRecord:
        self.calls.append((fmt, memory_type, number))
        if self.fail_on_call is not None and len(self.calls) == self.fail_on_call:
            assert self.exc is not None
            raise self.exc
        return _FakeRecord(self.payloads.get((fmt, memory_type, number), self.payload))


def _profile_with(key: str, **changes: Any) -> banks.Profile:
    changed = replace(banks.bank(banks.TG500, key), **changes)
    return replace(
        banks.TG500,
        banks=tuple(
            changed if bank.key == key else bank for bank in banks.TG500.banks
        ),
    )


def _drum_record(name: str = "New Kit", bank: str = "int1-drum") -> SourceRecord:
    return SourceRecord(
        index=0,
        kind=dumps.DRUM,
        name=name,
        raw=drum_payload(name, marker=7),
        fmt=dumps.FMT_DRUM,
        mt=0 if bank == "int1-drum" else 3,
        mn=63,
        device=None,
        source_bank=bank,
        source_profile="tg500",
    )


@pytest.mark.parametrize(
    ("key", "memory_type", "name"),
    [("int1-drum", 0, "DR Revrs"), ("int2-drum", 3, "DR Voice")],
)
def test_explicit_drum_reads_single_record_at_slot_63(
    key: str, memory_type: int, name: str
) -> None:
    payload = drum_payload(name, marker=memory_type + 1)
    device = _FakeDevice(payload)
    destination = importplan.snapshot(device, banks.TG500, banks=[key])

    assert device.calls == [(dumps.FMT_DRUM, memory_type, 63)]
    assert destination.records == {key: {63: payload}}
    assert destination.payload(key, 63) == payload
    assert destination.name(key, 63) == name
    assert destination.count(key) == 1
    assert destination.first_slot(key) == 63
    assert key not in destination.unread
    assert destination.unread == frozenset(_LEGACY)


def test_explicit_drums_among_other_banks_keep_order_progress_and_total() -> None:
    int1 = drum_payload("Kit One", marker=1)
    int2 = drum_payload("Kit Two", marker=2)
    multi = multi_payload()
    device = _FakeDevice(
        multi,
        payloads={
            (dumps.FMT_DRUM, 0, 63): int1,
            (dumps.FMT_DRUM, 3, 63): int2,
        },
    )
    progress_calls: list[tuple[str, int, int]] = []

    destination = importplan.snapshot(
        device,
        banks.TG500,
        banks=["int2-drum", "multi", "int1-drum", "int2-drum"],
        progress=lambda bank, done, total: progress_calls.append((bank, done, total)),
    )

    expected_calls = [(dumps.FMT_DRUM, 3, 63)]
    expected_calls.extend((dumps.FMT_MULTI, 0, slot) for slot in range(16))
    expected_calls.append((dumps.FMT_DRUM, 0, 63))
    assert device.calls == expected_calls
    assert destination.payload("int2-drum", 63) == int2
    assert destination.payload("int1-drum", 63) == int1
    assert destination.name("int1-drum", 63) == "Kit One"
    assert destination.payload("multi", 15) == multi
    assert destination.unread == frozenset(
        {"int1-voices", "int2-voices", "int1-performances"}
    )
    assert progress_calls[0] == ("int2-drum", 1, 18)
    assert progress_calls[1] == ("multi", 2, 18)
    assert progress_calls[-2] == ("multi", 17, 18)
    assert progress_calls[-1] == ("int1-drum", 18, 18)
    assert len(progress_calls) == 18


def test_default_snapshot_sweep_is_unchanged_and_skips_drums() -> None:
    device = _FakeDevice(voice_payload())
    destination = importplan.snapshot(device, banks.TG500)

    expected: list[tuple[str, int | None, int]] = []
    for key in _LEGACY:
        bank = banks.bank(banks.TG500, key)
        expected.extend(
            (bank.format, bank.memory_type, bank.first + index)
            for index in range(bank.count)
        )
    assert device.calls == expected
    assert all(fmt != dumps.FMT_DRUM for fmt, _mt, _mn in device.calls)
    assert set(destination.records) == set(_LEGACY)
    assert destination.unread == frozenset()
    # Profile geometry is still known for the drum banks, just not read.
    assert destination.count("int1-drum") == 1
    assert destination.first_slot("int1-drum") == 63
    assert destination.count("int2-drum") == 1
    assert destination.first_slot("int2-drum") == 63


def test_unreadable_drum_banks_are_refused_before_any_read() -> None:
    cases: tuple[tuple[str, banks.Profile, str], ...] = (
        ("rom preset drum", banks.TG500, "pre1-drum"),
        ("rom preset drum 2", banks.TG500, "pre2-drum"),
        ("missing drum", _profile_with("int1-drum", present=False), "int1-drum"),
        ("read-only drum", _profile_with("int1-drum", writable=False), "int1-drum"),
        ("rom drum", _profile_with("int1-drum", rom=True), "int1-drum"),
        ("no memory type", _profile_with("int1-drum", memory_type=None), "int1-drum"),
        ("wrong first", _profile_with("int1-drum", first=0), "int1-drum"),
        ("wrong count", _profile_with("int1-drum", count=2), "int1-drum"),
        (
            "wrong format",
            _profile_with("int1-drum", format=dumps.FMT_VOICE),
            "int1-drum",
        ),
        ("read-only profile drum", banks.SY85, "int1-drum"),
        ("setup bank", banks.TG500, "setup"),
    )
    for label, profile, key in cases:
        device = _FakeDevice()
        with pytest.raises(importplan.PlanError) as excinfo:
            importplan.snapshot(device, profile, banks=[key])
        assert key in str(excinfo.value), label
        assert "not readable" in str(excinfo.value), label
        assert device.calls == [], label


def test_valid_drum_after_invalid_bank_is_refused_before_any_read() -> None:
    device = _FakeDevice()
    with pytest.raises(importplan.PlanError, match="pre1-drum"):
        importplan.snapshot(device, banks.TG500, banks=["int1-drum", "pre1-drum"])
    assert device.calls == []


def test_drum_cancel_before_first_read_reads_nothing() -> None:
    device = _FakeDevice()
    progress_calls: list[tuple[str, int, int]] = []
    with pytest.raises(importplan.PlanError, match="snapshot cancelled"):
        importplan.snapshot(
            device,
            banks.TG500,
            banks=["int1-drum", "multi"],
            progress=lambda bank, done, total: progress_calls.append(
                (bank, done, total)
            ),
            cancel=lambda: True,
        )
    assert device.calls == []
    assert progress_calls == []


def test_drum_cancel_after_read_reports_progress_so_far() -> None:
    device = _FakeDevice(drum_payload("Kit One"))
    progress_calls: list[tuple[str, int, int]] = []
    checks = 0

    def cancel() -> bool:
        nonlocal checks
        checks += 1
        return checks > 1

    with pytest.raises(importplan.PlanError, match="snapshot cancelled"):
        importplan.snapshot(
            device,
            banks.TG500,
            banks=["int1-drum", "multi"],
            progress=lambda bank, done, total: progress_calls.append(
                (bank, done, total)
            ),
            cancel=cancel,
        )
    assert device.calls == [(dumps.FMT_DRUM, 0, 63)]
    assert progress_calls == [("int1-drum", 1, 17)]


def test_drum_read_error_propagates_unchanged() -> None:
    exc = RuntimeError("boom drum")
    device = _FakeDevice(fail_on_call=1, exc=exc)
    with pytest.raises(RuntimeError) as excinfo:
        importplan.snapshot(device, banks.TG500, banks=["int1-drum"])
    assert excinfo.value is exc
    assert device.calls == [(dumps.FMT_DRUM, 0, 63)]


def test_read_drum_init_slot_is_free_at_63() -> None:
    device = _FakeDevice(drum_payload("INIT KIT"))
    destination = importplan.snapshot(device, banks.TG500, banks=["int2-drum"])

    assert destination.name("int2-drum", 63) == "INIT KIT"
    assert destination.is_free("int2-drum", 63) is True
    assert destination.free_slots("int2-drum") == [63]


def test_drum_root_plans_single_into_read_slot_63() -> None:
    device = _FakeDevice(drum_payload("Old Kit"))
    destination = importplan.snapshot(device, banks.TG500, banks=["int1-drum"])
    image = ImportSource(
        path="synthetic.syx",
        container="syx",
        records=(_drum_record(),),
        device=None,
    )
    plan = importplan.Planner(image, destination).plan_single(
        [("int1-drum", 63)], "int1-drum", slots=[63]
    )

    assert [(step.kind, step.target.bank, step.target.slot) for step in plan.steps] == [
        (dumps.DRUM, "int1-drum", 63)
    ]
    step = plan.steps[0]
    assert step.root is True
    assert step.data == image.records[0].raw
    assert step.source_bank == "int1-drum"
    assert step.source_number == 63
    assert step.source_name == "New Kit"
    assert plan.warnings == (
        "Int1 drum 63 holds 'Old Kit'; it will be overwritten",
    )

    # The sequential cursor also lands on the profile's first slot, 63.
    sequential = importplan.Planner(image, destination).plan_single(
        [("int1-drum", 63)], "int1-drum"
    )
    assert sequential.steps[0].target.slot == 63
    assert sequential.steps[0].root is True
