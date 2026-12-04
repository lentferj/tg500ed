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

"""The sweep tool's preflight, stale-baseline and completeness guards."""

from __future__ import annotations

from types import SimpleNamespace
from typing import cast

import pytest

from tg500.bridge import Bridge, DeviceError
from tools import fxsweep


class FakeTransport:
    """A transport that only records the reopens it was asked for."""

    def __init__(self) -> None:
        self.reopened: list[float] = []

    def reopen(self, *, settle: float = 0.0) -> None:
        self.reopened.append(settle)


class FakeBridge:
    """A bridge whose parameter changes land in one fixed physical slot."""

    def __init__(self, slots: dict[int, int] | None = None, *, mutate: bool = True):
        self.gate = None
        self.data = bytearray(206)
        self.slots = slots or {}
        self.mutate = mutate
        self.transport = FakeTransport()
        self.sent: list[tuple[int, int, int, int]] = []

    def send_param(self, group: int, subgroup: int, param: int, value: int) -> None:
        self.sent.append((group, subgroup, param, value))
        if not self.mutate:
            return
        slot = self.slots.get(param)
        if slot is None:
            return
        offset = 10 + (slot - 1) * 2
        high, low = fxsweep.messages.encode_14bit(value)
        self.data[offset] = high
        self.data[offset + 1] = low

    def read_edit_buffer(self, fmt: str, mt: int = 127) -> SimpleNamespace:
        return SimpleNamespace(data=bytes(self.data))


def target() -> fxsweep.Target:
    return fxsweep.Target(effect=1, settle=0)


def test_probe_slots_uses_the_current_buffer_not_a_stale_baseline() -> None:
    bridge = cast(Bridge, FakeBridge({10: 2, 11: 4}))
    first = fxsweep._probe_slots(bridge, target(), 10)
    second = fxsweep._probe_slots(bridge, target(), 11)

    assert first == (2,)
    assert second == (4,)


def test_probe_slots_returns_all_slots_the_parameter_moves() -> None:
    bridge = cast(Bridge, FakeBridge({10: 3}))

    assert fxsweep._probe_slots(bridge, target(), 10) == (3,)


def test_measure_type_refuses_when_the_edit_buffer_does_not_answer() -> None:
    bridge = cast(Bridge, FakeBridge(mutate=False))

    with pytest.raises(RuntimeError, match="no edit-buffer response"):
        fxsweep.measure_type(bridge, 1, target())


class FlakyBridge(FakeBridge):
    """A bridge whose first edit-buffer replies are dropped."""

    def __init__(self, failures: int) -> None:
        super().__init__()
        self.failures = failures

    def read_edit_buffer(self, fmt: str, mt: int = 127) -> SimpleNamespace:
        if self.failures:
            self.failures -= 1
            raise DeviceError("dropped reply")
        return super().read_edit_buffer(fmt, mt)


def test_read_edit_buffer_reopens_the_port_between_retries() -> None:
    bridge = FlakyBridge(failures=2)

    data = fxsweep._read_edit_buffer(cast(Bridge, bridge), fxsweep.dumps.FMT_VOICE, 127)

    assert data == bytes(bridge.data)
    assert bridge.transport.reopened == [0.1, 0.1]


def test_read_edit_buffer_raises_when_the_port_never_answers() -> None:
    bridge = FlakyBridge(failures=99)

    with pytest.raises(DeviceError, match="dropped reply"):
        fxsweep._read_edit_buffer(cast(Bridge, bridge), fxsweep.dumps.FMT_VOICE, 127)

    # The final attempt does not reopen: there is no retry left to prepare.
    assert bridge.transport.reopened == [0.1, 0.1]


def test_empty_parameters_finds_only_empty_rows() -> None:
    document = {
        "types": {
            "1": {
                "parameters": {
                    "1": {"slots": [2]},
                    "2": {"slots": []},
                }
            },
            "2": {"parameters": {}},
        }
    }

    assert fxsweep._empty_parameters(document) == [("1", "2")]


def test_empty_parameters_accepts_a_complete_map() -> None:
    document = {"types": {"1": {"parameters": {"1": {"slots": [1]}}}}}

    assert fxsweep._empty_parameters(document) == []
