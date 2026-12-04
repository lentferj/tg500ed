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

"""The `protect` command: read and change bulk protect."""

from __future__ import annotations

import pytest

from tg500 import banks, dumps, messages, model, params
from tg500ed import cli

SETUP_BINDINGS = model.bind_table(params.SETUP)


class FakeTransport:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeDevice:
    def __init__(self, protect: int = 1) -> None:
        self.profile = banks.TG500
        self.device_number = 9
        self.transport = FakeTransport()
        self.sent: list[bytes] = []
        data = bytearray(dumps.FORMATS[dumps.FMT_SETUP][1] or 0)
        data[dumps.NAME_SLICE] = dumps.encode_name("Setup")
        data = bytearray(SETUP_BINDINGS.set(data, "bulk_protect_switch", protect))
        self.setup = dumps.parse_dump(
            messages.bulk_dump(0, dumps.FMT_SETUP, 0, 0, bytes(data))
        )

    @property
    def closed(self) -> bool:
        return self.transport.closed

    def send_param(self, group: int, subgroup: int, param: int, value: int) -> None:
        self.sent.append(
            messages.parameter_change(self.device_number, group, subgroup, param, value)
        )

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        assert (fmt, mt, mn) == (dumps.FMT_SETUP, 0, 0)
        return self.setup


def fake_connect(monkeypatch: pytest.MonkeyPatch, device: FakeDevice) -> None:
    monkeypatch.setattr(cli, "_connect", lambda args: device)


def test_protect_status_reads_the_setup(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(protect=1)
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "protect", "status"]) == 0

    assert "bulk protect on" in capsys.readouterr().out
    assert device.sent == []
    assert device.closed


def test_protect_off_and_on_send_the_setup_parameter(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(protect=1)
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "--allow-write", "--yes", "protect", "off"]) == 0
    assert device.sent[-1] == messages.parameter_change(9, 4, 0, 6, 0)
    assert "bulk protect off" in capsys.readouterr().out

    assert cli.main(["--port", "Fake", "--allow-write", "--yes", "protect", "on"]) == 0
    assert device.sent[-1] == messages.parameter_change(9, 4, 0, 6, 1)
    assert "bulk protect on" in capsys.readouterr().out


def test_protect_off_needs_yes_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def must_not_connect(args: object) -> None:
        raise AssertionError("protect off opened a port")

    monkeypatch.setattr(cli, "_connect", must_not_connect)

    assert cli.main(["--port", "Fake", "--allow-write", "protect", "off"]) == 2

    assert "pass --yes" in capsys.readouterr().err


def test_protect_off_needs_allow_write_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def must_not_connect(args: object) -> None:
        raise AssertionError("protect off opened a port")

    monkeypatch.setattr(cli, "_connect", must_not_connect)

    assert cli.main(["--port", "Fake", "--yes", "protect", "off"]) == 2

    assert "pass --allow-write" in capsys.readouterr().err
