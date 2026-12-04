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

"""The core command line: offline data, device reads, and the exits.

Every name is invented, every catalog and sidecar is a temporary file, and
the unit is a fake. No MIDI port is opened, so these tests run beside a real
session. The fake device records the addresses it was asked for so the
tests can pin *which* banks each read is allowed to touch.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tg500 import banks, catalog, dumps, livenames, messages
from tg500.bridge import DeviceError
from tg500ed import cli

# --- owned data and a fake unit ---------------------------------------------


def record(fmt: str, mt: int, mn: int, name: str) -> dumps.Record:
    """One real bulk record carrying an invented name at its real width."""
    width = dumps.FORMATS[fmt][1]
    assert width is not None
    data = bytearray(width)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))


class FakeTransport:
    """A transport whose only job is to record that it was closed."""

    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeDevice:
    """A Bridge stand-in that answers reads with invented names."""

    def __init__(
        self,
        *,
        names: dict[tuple[str, int, int], str] | None = None,
        detect: banks.Profile | None = banks.TG500,
    ) -> None:
        self.profile = banks.TG500
        self.device_number = 9
        self.calls: list[tuple[str, int, int]] = []
        self.transport = FakeTransport()
        self._names = names or {}
        self._detect = detect

    @property
    def closed(self) -> bool:
        return self.transport.closed

    def detect(self) -> banks.Profile | None:
        return self._detect

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        self.calls.append((fmt, mt, mn))
        name = self._names.get((fmt, mt, mn), f"Slot{mn:03d}")
        return record(fmt, mt, mn, name)

    def read_edit_buffer(self, fmt: str) -> dumps.Record:
        return record(fmt, 127, 0, "EditVox")


def write_catalog(path: Path, entries: list[tuple[str, int, str]]) -> Path:
    """Write a generated catalog with invented names."""
    source = catalog.Catalog(
        [catalog.Entry(bank_id, number, name) for bank_id, number, name in entries],
        source="invented test catalog",
        generated="2026-12-03",
    )
    catalog.dump(source, str(path), source=source.source, generated=source.generated)
    return path


def direct_calls(profile: banks.Profile) -> list[tuple[str, int, int]]:
    """The addresses a read of every directly readable bank makes."""
    calls: list[tuple[str, int, int]] = []
    for bank in profile.banks:
        if not bank.present or bank.rom or not bank.direct_read:
            continue
        if bank.kind == dumps.SETUP:
            continue
        assert bank.memory_type is not None
        calls.extend(
            (bank.format, bank.memory_type, bank.first + index)
            for index in range(bank.count)
        )
    return calls


@pytest.fixture
def offline(tmp_path: Path) -> tuple[str, str]:
    """An invented catalog and a separate live-names sidecar."""
    names = str(tmp_path / "catalog.json")
    write_catalog(
        Path(names),
        [
            ("int1-voices", 0, "Printed Zero"),
            ("int1-voices", 1, "SameOne"),
            ("multi", 15, "Printed Multi"),
        ],
    )
    live = str(tmp_path / "live-names.json")
    livenames.save(
        {
            livenames.key("int1-voices", 0): "Live Zero",
            livenames.key("int1-voices", 1): "SameOne",
        },
        live,
    )
    return names, live


def offline_args(offline: tuple[str, str], *rest: str) -> list[str]:
    names, live = offline
    return ["--catalog", names, "--live-names", live, *rest]


def fake_connect(monkeypatch: pytest.MonkeyPatch, device: FakeDevice) -> None:
    monkeypatch.setattr(cli, "_connect", lambda args: device)


# --- ports -------------------------------------------------------------------


def test_ports_renders_inputs_outputs_and_the_note(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "list_ports", lambda: (["in1"], ["ESI M4U XT MIDI 4"]))

    assert cli.main(["ports"]) == 0

    out = capsys.readouterr().out
    assert "inputs:" in out
    assert "in1" in out
    assert "outputs:" in out
    assert "ESI M4U XT MIDI 4" in out
    assert "name suggests the TG500" in out
    assert "client number" in out


def test_ports_without_any_ports_still_answers(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "list_ports", lambda: ([], []))

    assert cli.main(["ports"]) == 0

    out = capsys.readouterr().out
    assert out.count("(none)") == 2


def test_ports_reports_a_missing_midi_backend(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def no_backend() -> tuple[list[str], list[str]]:
        raise DeviceError("no MIDI here")

    monkeypatch.setattr(cli, "list_ports", no_backend)

    assert cli.main(["ports"]) == 1

    assert "error: no MIDI here" in capsys.readouterr().err


# --- offline commands --------------------------------------------------------


def test_offline_commands_never_connect(
    offline: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def must_not_connect(args: object) -> None:
        raise AssertionError("an offline command tried to open a port")

    monkeypatch.setattr(cli, "_connect", must_not_connect)
    monkeypatch.setattr(cli, "list_ports", lambda: (["in"], ["out"]))

    assert cli.main(["ports"]) == 0
    assert cli.main(offline_args(offline, "banks")) == 0
    assert cli.main(offline_args(offline, "list", "int1-voices")) == 0
    assert cli.main(offline_args(offline, "find", "Nothing")) == 0
    capsys.readouterr()


def test_banks_lists_every_bank_and_counts_names(
    offline: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(offline_args(offline, "banks")) == 0

    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[0].split("|")[0].strip() == "id"
    assert len(lines) == len(banks.TG500.banks) + 2
    assert "int1-voices" in out
    assert "Int1 voices" in out
    assert "absent" in out
    assert "ROM" in out
    assert "write" in out
    int1 = next(line for line in lines if line.split("|")[0].strip() == "int1-voices")
    # Two names: one printed and one live, the live layer counts too.
    assert int1.split()[-1] == "2"
    multi = next(line for line in lines if line.split("|")[0].strip() == "multi")
    assert multi.split()[-1] == "1"


def test_banks_follows_the_profile(
    offline: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(offline_args(offline, "--profile", "sy85", "banks")) == 0

    out = capsys.readouterr().out
    assert "int4-voices" in out
    assert "pre1-voices" not in out
    assert "read" in out


def test_list_prints_every_slot_with_printed_and_live_names(
    offline: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(offline_args(offline, "list", "int1-voices")) == 0

    out = capsys.readouterr().out
    lines = out.splitlines()
    assert len(lines) == banks.TG500.banks[0].count + 2
    assert "Live Zero" in out
    assert "Printed Zero" in out
    assert "SameOne" in out
    # The marker says this slot has a live name, not that it disagrees.
    assert sum(line.rstrip().endswith("*") for line in lines) == 2


def test_list_refuses_an_unknown_bank(
    offline: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(offline_args(offline, "list", "nope")) == 2

    assert "no bank 'nope'" in capsys.readouterr().err


def test_list_refuses_an_absent_bank(
    offline: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(offline_args(offline, "list", "card1-voices")) == 2

    assert "Card1 voices is not present" in capsys.readouterr().err


def test_find_searches_print_and_live_names(
    offline: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(offline_args(offline, "find", "live")) == 0

    out = capsys.readouterr().out
    assert "int1-voices" in out
    assert "000" in out
    assert "Live Zero" in out


def test_find_searches_printed_names_too(
    offline: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(offline_args(offline, "find", "Printed Multi")) == 0

    out = capsys.readouterr().out
    assert "multi" in out
    assert "015" in out


def test_find_says_so_when_nothing_matches(
    offline: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(offline_args(offline, "find", "Nothing")) == 0

    assert "nothing matching 'Nothing'" in capsys.readouterr().err


# --- device reads ------------------------------------------------------------


def test_status_reports_detection(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake Port", "status"]) == 0

    out = capsys.readouterr().out
    assert "port            Fake Port" in out
    assert "profile         tg500 (verified)" in out
    assert "model id        0x29" in out
    assert "device number   9" in out
    assert "writes          allowed" in out
    assert device.closed


def test_status_refuses_when_nothing_answers(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice(detect=None)
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake Port", "status"]) == 1

    assert "nothing answered a setup dump request" in capsys.readouterr().err
    assert device.closed


def test_current_reads_the_edit_buffer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake Port", "current"]) == 0

    out = capsys.readouterr().out
    assert "current voice   'EditVox' (206 bytes)" in out
    assert device.closed


def test_names_reads_and_saves_one_bank(
    offline: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    names, live = offline
    device = FakeDevice(
        names={
            (dumps.FMT_VOICE, 0, 0): "LiveZero",
            (dumps.FMT_VOICE, 0, 1): "SameOne",
        }
    )
    fake_connect(monkeypatch, device)

    args = ["--catalog", names, "--live-names", live, "--port", "Fake Port"]
    assert cli.main([*args, "names", "int1-voices"]) == 0

    out = capsys.readouterr().out
    assert "on the unit" in out
    assert "in the catalog" in out
    assert "LiveZero" in out
    assert "Printed Zero" in out
    assert sum(line.rstrip().endswith("*") for line in out.splitlines()) == 1
    assert len(device.calls) == 63
    assert device.calls[:2] == [
        (dumps.FMT_VOICE, 0, 0),
        (dumps.FMT_VOICE, 0, 1),
    ]
    saved = livenames.load(live)
    assert saved[livenames.key("int1-voices", 0)] == "LiveZero"
    assert saved[livenames.key("int1-voices", 62)] == "Slot062"
    assert device.closed


def test_names_refuses_a_rom_bank(
    offline: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert (
        cli.main(offline_args(offline, "--port", "Fake", "names", "pre1-voices")) == 2
    )

    assert "after a bank select" in capsys.readouterr().err
    assert device.calls == []
    assert device.closed


def test_names_refuses_an_absent_bank(
    offline: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(offline_args(offline, "--port", "Fake", "names", "card1-voices"))

    assert code == 2
    assert "Card1 voices is not present" in capsys.readouterr().err
    assert device.calls == []


def test_names_follows_the_sy85_profile(
    offline: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    args = ["--profile", "sy85", "--port", "Fake"]
    assert cli.main(offline_args(offline, *args, "names", "int3-voices")) == 0

    assert len(device.calls) == 64
    assert device.calls[0] == (dumps.FMT_VOICE, 6, 0)
    capsys.readouterr()


def test_scan_reads_every_direct_bank(
    offline: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    names, live = offline
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    args = ["--catalog", names, "--live-names", live, "--port", "Fake Port"]
    assert cli.main([*args, "scan"]) == 0

    out = capsys.readouterr().out
    assert device.calls == direct_calls(banks.TG500)
    assert len(device.calls) == 208
    assert "read 208 name(s) from 6 bank(s)" in out
    saved = livenames.load(live)
    assert len(saved) == 208
    assert saved[livenames.key("int1-voices", 0)] == "Slot000"
    assert saved[livenames.key("int1-drum", 0)] == "Slot063"
    assert saved[livenames.key("multi", 15)] == "Slot015"
    assert device.closed


def test_scan_reads_the_sy85_direct_banks(
    offline: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    names, live = offline
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    args = ["--catalog", names, "--live-names", live, "--port", "Fake"]
    assert cli.main([*args, "--profile", "sy85", "scan"]) == 0

    out = capsys.readouterr().out
    assert device.calls == direct_calls(banks.SY85)
    assert len(device.calls) == 398
    assert "read 398 name(s) from 11 bank(s)" in out
    assert (dumps.FMT_SY85_SETUP, 0, 0) not in device.calls
    assert len(livenames.load(live)) == 398


def test_scan_refuses_a_profile_with_no_direct_banks(
    offline: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    monkeypatch.setattr(cli, "_direct_banks", lambda profile: [])

    assert cli.main(offline_args(offline, "--port", "Fake", "scan")) == 2

    assert "has no directly readable banks" in capsys.readouterr().err
    assert device.closed


def test_a_direct_bank_without_a_memory_type_is_refused() -> None:
    device = FakeDevice()
    bank = banks.Bank(
        key="odd",
        label="Odd",
        kind=dumps.VOICE,
        count=1,
        memory_type=None,
        first=0,
        format=dumps.FMT_VOICE,
        writable=True,
        rom=False,
        direct_read=True,
        drum_slot=None,
    )

    with pytest.raises(cli.CliError, match="has no memory type"):
        cli._read_bank_names(device, bank)

    assert device.calls == []


def test_the_device_is_closed_after_a_failing_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Broken(FakeDevice):
        def detect(self) -> banks.Profile | None:
            raise DeviceError("the unit went away")

    device = Broken()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "status"]) == 1

    assert "error: the unit went away" in capsys.readouterr().err
    assert device.closed


def test_an_os_error_is_a_device_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Broken(FakeDevice):
        def detect(self) -> banks.Profile | None:
            raise OSError("disk gone")

    device = Broken()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "status"]) == 1

    assert "error: disk gone" in capsys.readouterr().err
    assert device.closed


# --- connection --------------------------------------------------------------


def test_missing_port_is_a_usage_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def must_not_open(*args: object, **kwargs: object) -> None:
        raise AssertionError("a transport was opened without a port")

    monkeypatch.setattr(cli, "RtMidiTransport", must_not_open)
    absent = str(tmp_path / "absent.toml")

    assert cli.main(["--config", absent, "status"]) == 2

    assert "no MIDI port" in capsys.readouterr().err


def test_device_number_out_of_range_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def must_not_open(*args: object, **kwargs: object) -> None:
        raise AssertionError("a transport was opened with a bad device number")

    monkeypatch.setattr(cli, "RtMidiTransport", must_not_open)

    assert cli.main(["--port", "Fake", "--device-number", "16", "status"]) == 2

    assert "--device-number is 0-15" in capsys.readouterr().err


def test_the_device_number_reaches_the_bridge(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    opened: list[str] = []
    built: dict[str, object] = {}
    device = FakeDevice()

    class Transport:
        def __init__(self, port: str) -> None:
            opened.append(port)

    def build(
        profile: banks.Profile, transport: Transport, *, device_number: int = 15
    ) -> FakeDevice:
        built["profile"] = profile
        built["transport"] = transport
        built["device_number"] = device_number
        return device

    monkeypatch.setattr(cli, "RtMidiTransport", Transport)
    monkeypatch.setattr(cli, "Bridge", build)

    assert cli.main(["--port", "Fake Port", "--device-number", "7", "status"]) == 0

    assert opened == ["Fake Port"]
    assert built["profile"] is banks.TG500
    assert built["device_number"] == 7
    assert device.closed
    capsys.readouterr()


def test_the_configured_port_is_used(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config_file = tmp_path / "config.toml"
    config_file.write_text(
        '# tg500ed local config - gitignored, safe to delete.\nport = "From Config"\n',
        encoding="utf-8",
    )
    opened: list[str] = []
    device = FakeDevice()

    class Transport:
        def __init__(self, port: str) -> None:
            opened.append(port)

    monkeypatch.setattr(cli, "RtMidiTransport", Transport)
    monkeypatch.setattr(cli, "Bridge", lambda *a, **k: device)

    assert cli.main(["--config", str(config_file), "status"]) == 0

    assert opened == ["From Config"]
    assert "port            From Config" in capsys.readouterr().out


def test_the_profile_reaches_the_bridge(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[banks.Profile] = []
    device = FakeDevice()

    def build(
        profile: banks.Profile, transport: object, *, device_number: int = 15
    ) -> FakeDevice:
        seen.append(profile)
        return device

    monkeypatch.setattr(cli, "RtMidiTransport", lambda port: object())
    monkeypatch.setattr(cli, "Bridge", build)

    assert cli.main(["--port", "Fake", "--profile", "sy85", "status"]) == 0

    assert seen == [banks.SY85]
    capsys.readouterr()


# --- the command line itself -------------------------------------------------


def test_unknown_verb_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["frobnicate"]) == 2

    assert "frobnicate: not implemented in this card" in capsys.readouterr().err


def test_a_later_card_verb_is_refused_by_name(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["totally-not-a-command"]) == 2

    assert (
        "totally-not-a-command: not implemented in this card" in capsys.readouterr().err
    )


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([]) == 2

    err = capsys.readouterr().err
    assert "usage: tg500cli" in err
    assert "ports" in err


def test_a_known_command_wins_over_an_option_value(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake Port", "status"]) == 0

    assert "profile         tg500 (verified)" in capsys.readouterr().out


def test_version_works() -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])

    assert exc.value.code == 0


def test_an_invalid_choice_is_argparse_usage(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--profile", "dx7", "banks"])

    assert exc.value.code == 2
    assert "invalid choice" in capsys.readouterr().err
