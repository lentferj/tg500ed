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

"""``tg500cli`` -- the browser's information, in a pipe.

The bank table and the catalog are local data, so ``banks``, ``list`` and
``find`` need no unit and no MIDI stack. ``ports`` lists what the host has.
``status``, ``current``, ``names`` and ``scan`` ask the unit; all four are
read-only and make no sound.

Commands that belong to a later card are still refused by name, so a typed
verb never silently does nothing. Every device command connects once, uses
the same bank map as the TUI, and closes the port in a ``finally``.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable

from tg500 import banks, catalog, config, dumps, livenames
from tg500.bridge import (
    Bridge,
    DeviceError,
    RtMidiTransport,
    list_ports,
)
from vinsynlib import render
from vinsynlib.cli import add_common_arguments, make_parser, validate_common
from vinsynlib.midi import render_ports

__all__ = ["build_parser", "main"]


class CliError(Exception):
    """A command cannot proceed; ``code`` is the process exit status."""

    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


# --- local data --------------------------------------------------------------


def _catalog(args: argparse.Namespace) -> catalog.Catalog:
    """The printed catalog, with the stored live names laid over it."""
    result = catalog.load(args.catalog)
    livenames.apply_to(result, args.live_names)
    return result


def _profile(args: argparse.Namespace) -> banks.Profile:
    return banks.SY85 if args.profile == "sy85" else banks.TG500


def _bank(args: argparse.Namespace, key: str) -> banks.Bank:
    profile = _profile(args)
    try:
        return banks.bank(profile, key)
    except KeyError:
        raise CliError(f"no bank {key!r} in profile {profile.name}", code=2) from None


def _read_bank_names(device: catalog.RecordReader, bank: banks.Bank) -> dict[int, str]:
    """Every slot's name in one directly readable bank, keyed by index."""
    if bank.memory_type is None:
        raise CliError(f"{bank.key} has no memory type")
    names: dict[int, str] = {}
    for index in range(bank.count):
        record = device.read_record(bank.format, bank.memory_type, bank.first + index)
        names[index] = record.name
    return names


def _direct_banks(profile: banks.Profile) -> list[banks.Bank]:
    """The banks a read can address without selecting a program first."""
    return [
        bank
        for bank in profile.banks
        if bank.present
        and bank.direct_read
        and not bank.rom
        and bank.kind != dumps.SETUP
    ]


def _flat_names(bank: banks.Bank, names: dict[int, str]) -> dict[str, str]:
    return {livenames.key(bank.key, index): name for index, name in names.items()}


# --- offline commands --------------------------------------------------------


def _cmd_ports(_device: None, _args: argparse.Namespace) -> None:
    try:
        inputs, outputs = list_ports()
    except DeviceError as exc:
        raise CliError(str(exc)) from exc
    hints = ("esi", "m4u", "tg", "yamaha")
    likely = [port for port in outputs if any(h in port.lower() for h in hints)]
    print(
        render_ports(
            inputs,
            outputs,
            likely=likely,
            likely_label="name suggests the TG500",
            note=(
                "A name hint only orders the search. Match by substring, never "
                "by ALSA client number: client numbers change between boots."
            ),
        )
    )


def _displayed_slots(bank: banks.Bank) -> str:
    if bank.count == 1:
        return f"{bank.first:03d}"
    return f"{bank.first:03d}-{bank.first + bank.count - 1:03d}"


def _access(bank: banks.Bank) -> str:
    if not bank.present:
        return "absent"
    if bank.writable:
        return "write"
    if bank.rom:
        return "ROM"
    return "read"


def _cmd_banks(_device: None, args: argparse.Namespace) -> None:
    profile = _profile(args)
    known = _catalog(args)
    rows: list[list[str]] = []
    for bank in profile.banks:
        named = sum(
            1
            for index in range(bank.count)
            if known.display_name(bank.key, index) != catalog.UNNAMED
        )
        rows.append(
            [
                bank.key,
                bank.label,
                bank.kind,
                _displayed_slots(bank),
                _access(bank),
                str(named),
            ]
        )
    print(render.table(["id", "label", "kind", "slots", "access", "named"], rows))


def _cmd_list(_device: None, args: argparse.Namespace) -> None:
    bank = _bank(args, args.bank)
    if not bank.present:
        raise CliError(f"{bank.label} is not present", code=2)
    known = _catalog(args)
    rows = [
        [
            f"{index:03d}",
            known.display_name(bank.key, index),
            known.name(bank.key, index) or "",
            "*" if known.is_live(bank.key, index) else "",
        ]
        for index in range(bank.count)
    ]
    print(render.table(["#", "name", "printed", ""], rows))


def _cmd_find(_device: None, args: argparse.Namespace) -> None:
    known = _catalog(args)
    hits = known.search(args.name)
    if not hits:
        print(f"nothing matching {args.name!r}", file=sys.stderr)
        return
    rows = [[bank_id, f"{number:03d}", name] for bank_id, _kind, number, name in hits]
    print(render.table(["bank", "#", "name"], rows))


# --- device commands ---------------------------------------------------------


def _cmd_status(device: Bridge, args: argparse.Namespace) -> None:
    found = device.detect()
    if found is None:
        raise CliError("nothing answered a setup dump request")
    port = args.port or config.port(args.config)
    print(f"port            {port}")
    state = "verified" if found.verified else "unverified"
    print(f"profile         {found.name} ({state})")
    print(f"model id        0x{found.model_id:02X}")
    print(f"device number   {device.device_number}")
    print(f"writes          {'allowed' if found.writes_allowed else 'disabled'}")


def _cmd_current(device: Bridge, _args: argparse.Namespace) -> None:
    record = device.read_edit_buffer(dumps.FMT_VOICE)
    print(f"current voice   {record.name!r} ({len(record.data)} bytes)")


def _cmd_names(device: Bridge, args: argparse.Namespace) -> None:
    bank = _bank(args, args.bank)
    if not bank.present:
        raise CliError(f"{bank.label} is not present", code=2)
    if bank.rom or not bank.direct_read:
        raise CliError(
            f"{bank.label} is read only after a bank select; "
            "reading it is not implemented in this card",
            code=2,
        )
    names = _read_bank_names(device, bank)
    known = _catalog(args)
    rows = []
    for index, name in names.items():
        printed = known.name(bank.key, index) or ""
        rows.append(
            [
                f"{index:03d}",
                name,
                printed,
                "*" if printed and printed != name else "",
            ]
        )
    print(render.table(["#", "on the unit", "in the catalog", ""], rows))
    livenames.save(_flat_names(bank, names), args.live_names)
    print(f"saved {len(names)} name(s) from {bank.label}")


def _cmd_scan(device: Bridge, args: argparse.Namespace) -> None:
    profile = _profile(args)
    rows: list[list[str]] = []
    total = 0
    for bank in _direct_banks(profile):
        names = _read_bank_names(device, bank)
        livenames.save(_flat_names(bank, names), args.live_names)
        total += len(names)
        rows.append([bank.key, bank.label, str(len(names))])
    if not rows:
        raise CliError(f"{profile.name} has no directly readable banks", code=2)
    print(render.table(["bank", "label", "names"], rows))
    print(
        f"read {total} name(s) from {len(rows)} bank(s); "
        "ROM and card banks need a bank select and are not read"
    )


# --- connection --------------------------------------------------------------


def _connect(args: argparse.Namespace) -> Bridge:
    profile = _profile(args)
    port = args.port or config.port(args.config)
    if not port:
        raise CliError("no MIDI port: pass --port or set 'port' in config.toml", code=2)
    device_number = 15 if args.device_number is None else args.device_number
    if not 0 <= device_number <= 15:
        raise CliError("--device-number is 0-15", code=2)
    transport = RtMidiTransport(port)
    return Bridge(profile, transport, device_number=device_number)


# --- command table -----------------------------------------------------------

_COMMANDS: dict[str, Callable[..., None]] = {
    "ports": _cmd_ports,
    "banks": _cmd_banks,
    "list": _cmd_list,
    "find": _cmd_find,
    "status": _cmd_status,
    "current": _cmd_current,
    "names": _cmd_names,
    "scan": _cmd_scan,
}

#: Commands that read local data and must not connect at all.
_OFFLINE = {"ports", "banks", "list", "find"}


def _command_token(args_list: list[str]) -> str | None:
    """The verb the user typed, before argparse has a chance to reject it.

    A known command wins over an option value so ``--port Foo status`` finds
    ``status``; if no command is known, the first bare token is reported as
    the unimplemented verb, which is the message the user needs.
    """
    for token in args_list:
        if token in _COMMANDS:
            return token
    for token in args_list:
        if not token.startswith("-"):
            return token
    return None


# --- parser ------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = make_parser(
        "tg500cli",
        "tg500ed command line",
        version="0.1.0",
    )
    add_common_arguments(
        parser,
        port=True,
        demo=True,
        catalog=True,
        config=True,
    )
    parser.add_argument("--profile", choices=["tg500", "sy85"], default="tg500")
    parser.add_argument(
        "--device-number",
        type=int,
        default=None,
        help="MIDI device number nibble, 0-15 (default: 15)",
    )
    parser.add_argument(
        "--live-names",
        dest="live_names",
        default=None,
        help=(
            "cache of names read off the unit "
            f"(default: {livenames.default_path()}; safe to delete)"
        ),
    )

    sub = parser.add_subparsers(dest="command")
    sub.add_parser("ports", help="MIDI ports on this host")
    sub.add_parser("banks", help="the bank table (no unit needed)")
    sp = sub.add_parser("list", help="one bank's slots (no unit needed)")
    sp.add_argument("bank")
    sp = sub.add_parser("find", help="search known names (no unit needed)")
    sp.add_argument("name")
    sub.add_parser("status", help="ask the unit who it is (silent)")
    sub.add_parser("current", help="the edit buffer's voice (silent)")
    sp = sub.add_parser("names", help="read a bank's names off the unit (silent)")
    sp.add_argument("bank")
    sub.add_parser("scan", help="read every directly readable bank's names (silent)")
    return parser


# --- entry point -------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)

    command = _command_token(args_list)
    if command is not None and command not in _COMMANDS:
        print(
            f"tg500cli: {command}: not implemented in this card",
            file=sys.stderr,
        )
        return 2

    parser = build_parser()
    args = parser.parse_args(args_list)
    if args.command is None:
        parser.print_help(sys.stderr)
        return 2
    validate_common(args)

    handler = _COMMANDS[args.command]
    try:
        if args.command in _OFFLINE:
            handler(None, args)
            return 0
        device = _connect(args)
        try:
            handler(device, args)
        finally:
            device.transport.close()
        return 0
    except CliError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.code
    except (DeviceError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
