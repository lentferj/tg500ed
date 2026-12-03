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
from datetime import UTC, datetime
from pathlib import Path

from tg500 import backup, banks, catalog, config, dumps, importer, livenames
from tg500.bridge import (
    Bridge,
    DeviceError,
    RtMidiTransport,
    list_ports,
)
from tg500.undo import SessionGate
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


# --- file and backup commands ------------------------------------------------


#: The first bank of each kind a direct read can address.
_READ_BANKS = {
    "voice": ("int1-voices", banks.Kind.VOICE),
    "drum": ("int1-drum", banks.Kind.DRUM),
    "perf": ("int1-performances", banks.Kind.PERFORMANCE),
    "multi": ("multi", banks.Kind.MULTI),
    "setup": ("setup", banks.Kind.SETUP),
}


def _default_backup_dir(prefix: str = "") -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return Path("backups") / f"{prefix}{stamp}"


def _readable_bank(args: argparse.Namespace, kind: str) -> banks.Bank:
    default_key, expected = _READ_BANKS[kind]
    bank = _bank(args, args.bank or default_key)
    if bank.kind != expected:
        raise CliError(f"{bank.label} holds {bank.kind}, not {expected}", code=2)
    if not bank.present:
        raise CliError(f"{bank.label} is not present", code=2)
    if bank.rom or not bank.direct_read or bank.memory_type is None:
        raise CliError(
            f"{bank.label} is read only after a bank select; "
            "reading it is not implemented in this card",
            code=2,
        )
    return bank


def _slot_range(bank: banks.Bank, slot: int | None) -> range:
    if slot is None:
        return range(bank.count)
    if not 0 <= slot < bank.count:
        raise CliError(
            f"{bank.label} has {bank.count} slot(s), so {slot} is outside "
            f"0..{bank.count - 1}",
            code=2,
        )
    return range(slot, slot + 1)


def _read_targets(args: argparse.Namespace) -> list[backup.BackupTarget]:
    if args.read_command == "all":
        try:
            return list(backup.default_targets(_profile(args)))
        except backup.BackupError as exc:
            raise CliError(str(exc), code=2) from exc
    bank = _readable_bank(args, args.read_command)
    if bank.memory_type is None:  # pragma: no cover - _readable_bank refuses
        raise CliError(f"{bank.key} has no memory type")
    return [
        backup.BackupTarget(
            bank=bank.key,
            index=index,
            fmt=bank.format,
            mt=bank.memory_type,
            mn=bank.first + index,
            label=f"{bank.label} {index:03d}",
        )
        for index in _slot_range(bank, getattr(args, "slot", None))
    ]


def _write_frames(path: Path, frames: list[bytes], force: bool) -> None:
    if path.exists() and not force:
        raise CliError(  # pragma: no cover - _cmd_read checks first
            f"{path} already exists; pass --force", code=2
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"".join(frames))


def _cmd_read(device: Bridge, args: argparse.Namespace) -> None:
    output = Path(args.out)
    if output.exists() and not args.force:
        raise CliError(f"{output} already exists; pass --force", code=2)
    targets = _read_targets(args)
    rows: list[list[str]] = []
    frames: list[bytes] = []
    for target in targets:
        record = device.read_record(target.fmt, target.mt, target.mn)
        frames.append(record.raw)
        rows.append(
            [
                target.bank,
                f"{target.index:03d}",
                record.kind,
                record.name,
                str(len(record.data)),
            ]
        )
    _write_frames(output, frames, args.force)
    print(render.table(["bank", "#", "kind", "name", "bytes"], rows))
    total = sum(len(frame) for frame in frames)
    print(f"wrote {len(frames)} record(s), {total} bytes to {output}")


def _cmd_syx(_device: None, args: argparse.Namespace) -> None:
    source = importer.read_import(args.file)
    rows = [
        [
            f"{record.index:03d}",
            record.kind,
            record.name,
            record.fmt,
            "-" if record.mt is None else str(record.mt),
            "-" if record.mn is None else f"{record.mn:03d}",
            str(len(record.raw)),
        ]
        for record in source.records
    ]
    print(f"{source.path}: {source.container}, {len(source.records)} record(s)")
    print(render.table(["#", "kind", "name", "format", "mt", "mn", "bytes"], rows))


def _cmd_backup(device: Bridge | None, args: argparse.Namespace) -> None:
    if args.backup_command == "list":
        manifest = backup.read_manifest(args.dir)
        rows = [
            [
                entry.bank,
                f"{entry.index:03d}",
                entry.kind,
                entry.name,
                str(entry.length),
                "ok" if entry.checksum_ok else "BAD",
            ]
            for entry in manifest.records
        ]
        print(
            f"{args.dir}: {len(manifest.records)} record(s), "
            f"profile {manifest.profile}, created {manifest.created_utc}"
        )
        print(render.table(["bank", "#", "kind", "name", "bytes", "checksum"], rows))
        return
    if device is None:  # pragma: no cover - guarded by the dispatch table
        raise CliError("backup all needs a unit")
    destination = args.dir or _default_backup_dir()
    result = backup.backup_all(device, destination)
    print(f"backed up {len(result.entries)} record(s) to {result.directory}")


def _cmd_restore(device: Bridge, args: argparse.Namespace) -> None:
    if not (args.allow_write and args.yes):
        raise CliError(  # pragma: no cover - _require_write runs first
            "restore overwrites the unit; pass --allow-write and --yes", code=2
        )
    manifest = backup.read_manifest(args.dir)
    safety_dir = (
        Path(args.safety) if args.safety else _default_backup_dir("pre-restore-")
    )
    print(
        f"about to restore {len(manifest.records)} record(s) from {args.dir}; "
        f"the current memory goes to {safety_dir}"
    )
    safety = backup.backup_all(device, safety_dir)
    gate = SessionGate()
    gate.arm(safety)
    device.gate = gate
    report = backup.restore_all(device, args.dir)
    print(
        f"restored {len(report.restored)} record(s); "
        f"safety backup at {safety.directory}"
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
    "read": _cmd_read,
    "dump": _cmd_read,
    "syx": _cmd_syx,
    "backup": _cmd_backup,
    "restore": _cmd_restore,
}

#: Commands that read local data and must not connect at all.
_OFFLINE = {"ports", "banks", "list", "find"}

#: Commands that change the unit and need both gate flags before connecting.
_WRITE_COMMANDS = {"restore"}


def _is_offline(args: argparse.Namespace) -> bool:
    if args.command == "syx":
        return True
    if args.command == "backup":
        return args.backup_command == "list"
    return args.command in _OFFLINE


def _require_write(args: argparse.Namespace, action: str) -> None:
    if not args.allow_write:
        raise CliError(
            f"{action} writes to the unit; pass --allow-write to allow it", code=2
        )
    if not args.yes:
        raise CliError(f"{action} changes the unit; pass --yes to confirm", code=2)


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
        yes=True,
        allow_write=True,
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
    sp = sub.add_parser("read", aliases=["dump"], help="dump records off the unit")
    rsub = sp.add_subparsers(dest="read_command", required=True)
    for kind in ("voice", "drum", "perf", "multi", "setup"):
        rp = rsub.add_parser(kind, help=f"read {kind} records (silent)")
        rp.add_argument("--bank", default=None, help="bank id (default: the first)")
        rp.add_argument("--slot", type=int, default=None, help="one slot only")
        rp.add_argument("--out", "-o", required=True, metavar="PATH")
        rp.add_argument("--force", action="store_true", help="overwrite the file")
    rp = rsub.add_parser("all", help="read the whole default backup set")
    rp.add_argument("--out", "-o", required=True, metavar="PATH")
    rp.add_argument("--force", action="store_true", help="overwrite the file")

    sp = sub.add_parser("syx", help="read a dump file (no unit needed)")
    sp.add_argument("file")

    sp = sub.add_parser("backup", help="back up the internal memory")
    bsub = sp.add_subparsers(dest="backup_command", required=True)
    bp = bsub.add_parser("all", help="read the default set into a directory")
    bp.add_argument("dir", nargs="?", default=None, metavar="DIR")
    bp = bsub.add_parser("list", help="list a backup directory (no unit needed)")
    bp.add_argument("dir", nargs="?", default="backups", metavar="DIR")

    sp = sub.add_parser(
        "restore", help="write a backup back into the unit (destructive)"
    )
    sp.add_argument("dir", metavar="DIR")
    sp.add_argument(
        "--safety",
        default=None,
        metavar="DIR",
        help="where to put the pre-restore safety backup",
    )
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
        if args.command in _WRITE_COMMANDS:
            _require_write(args, args.command)
        if _is_offline(args):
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
    except (backup.BackupError, DeviceError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
