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
import hashlib
import json
import shutil
import sqlite3
import sys
import time
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from tg500 import (
    backup,
    banks,
    catalog,
    config,
    dumps,
    effects,
    g01,
    importer,
    importplan,
    initial,
    livenames,
    messages,
    model,
    panelseq,
    params,
    sampleexec,
    sampleplan,
    sds,
    syxdb,
    waveassets,
    wvall,
)
from tg500.bridge import (
    DEFAULT_BULK_GAP,
    Bridge,
    DeviceError,
    ReadBackMismatch,
    RtMidiTransport,
    list_ports,
)
from tg500.undo import SessionGate, UndoError, WriteSession
from tg500ed import libraryassets, libraryingest
from vinsynlib import render
from vinsynlib.cli import add_common_arguments, make_parser, validate_common
from vinsynlib.midi import render_ports
from vinsynlib.syxdb import DuplicatePolicy

__all__ = ["build_parser", "main"]


class CliError(Exception):
    """A command cannot proceed; ``code`` is the process exit status."""

    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


# --- local data --------------------------------------------------------------


def _channel_index(args: argparse.Namespace) -> int:
    """Return 0-based channel index from args.channel.

    The SDS channel is 1-based in the CLI (default None = channel 1),
    but 0-based internally.
    """
    return (1 if args.channel is None else int(args.channel)) - 1


def _catalog(args: argparse.Namespace) -> catalog.Catalog:
    """The printed catalog, with the stored live names laid over it."""
    result = catalog.load(args.catalog)
    livenames.apply_to(result, args.live_names)
    return result


def _profile(args: argparse.Namespace) -> banks.Profile:
    return banks.SY85 if args.profile == "sy85" else banks.TG500


def _require_writable_bank(bank: banks.Bank, profile: banks.Profile) -> None:
    if bank.rom:
        raise CliError(f"{bank.label} is read only", code=2)
    if not bank.present:
        raise CliError(f"{bank.label} is not present", code=2)
    if not bank.writable:
        raise CliError(f"{bank.label} is not writable", code=2)
    if not profile.writes_allowed:
        raise CliError("writes are disabled for this profile", code=2)
    if bank.memory_type is None:
        raise CliError(f"{bank.label} has no memory type", code=2)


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
    if getattr(args, "render", "table") == "json":
        import json

        payload = [
            {
                "id": r[0],
                "label": r[1],
                "kind": r[2],
                "slots": r[3],
                "access": r[4],
                "named": int(r[5]),
            }
            for r in rows
        ]
        print(json.dumps(payload, sort_keys=True))
    else:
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

#: The setup table has one group, so :func:`model.bind_table` is enough.
_SETUP_BINDINGS = model.bind_table(params.SETUP)

#: E2 3.1.1: the effect parameter block starts at bulk 10 and 36.
_FX_BASE = {1: 10, 2: 36}
#: The setup bulk is 32 parameter bytes followed by the 128-entry PC table.
_PC_OFFSET = 32
_PC_ENTRIES = 128
_PC_ENTRY_BYTES = 2
#: The four effect owners that share E2's common block.
_FX_KINDS = {
    banks.Kind.VOICE: model.VOICE_BINDINGS,
    banks.Kind.DRUM: model.DRUM_BINDINGS[0],
    banks.Kind.PERFORMANCE: model.PERF_BINDINGS[0],
    banks.Kind.MULTI: model.MULTI_BINDINGS[0],
}
#: The edit buffer format for each `fx edit` format word.
_FX_FORMATS = {
    "voice": dumps.FMT_VOICE,
    "drum": dumps.FMT_DRUM,
    "perf": dumps.FMT_PERF,
    "multi": dumps.FMT_MULTI,
}
#: The twelve panel switches, in E2 section (7) order (shared `tg500.messages`).
_SWITCHES = messages.PANEL_SWITCHES
_SWITCH_LABELS = messages.PANEL_SWITCH_LABELS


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


def _target_bank(profile: banks.Profile, mt: int, mn: int) -> banks.Bank | None:
    for bank in banks.banks(profile):
        if bank.memory_type == mt and 0 <= mn - bank.first < bank.count:
            return bank
    return None


def _source_to_record(source_record: importer.SourceRecord) -> dumps.Record:
    mt = source_record.mt if source_record.mt is not None else 127
    mn = source_record.mn if source_record.mn is not None else 0
    return dumps.parse_dump(
        messages.bulk_dump(0, source_record.fmt, mt, mn, source_record.raw)
    )


def _selected_slots(text: str | None) -> list[int] | None:
    """Parse ``--select 0,4,7`` into source slot numbers."""
    if text is None:
        return None
    try:
        return [int(part) for part in text.replace(",", " ").split()]
    except ValueError:
        raise CliError(
            "--select takes comma- or space-separated slot numbers", code=2
        ) from None


def _preview_records(
    source: importer.ImportSource,
    source_bank: str | None,
    selected: list[int] | None,
) -> list[importer.SourceRecord]:
    """The source records a selection names, before dependency resolution."""
    return [
        record
        for record in source.records
        if (source_bank is None or record.source_bank == source_bank)
        and (
            selected is None
            or (record.mn if record.mn is not None else record.index) in selected
        )
    ]


def _print_import_plan(
    source: importer.ImportSource,
    preview: list[importer.SourceRecord],
    plan: importplan.ImportPlan | None,
) -> None:
    """Print the source preview and, when available, the resolved steps."""
    rows = [
        [
            f"{record.index:03d}",
            record.source_bank or "-",
            record.kind,
            record.name,
            record.fmt,
            "-" if record.mt is None else str(record.mt),
            "-" if record.mn is None else f"{record.mn:03d}",
            str(len(record.raw)),
        ]
        for record in preview
    ]
    print(
        f"{source.path}: {source.container}, {len(preview)} of "
        f"{len(source.records)} record(s)"
    )
    print(
        render.table(["#", "bank", "kind", "name", "format", "mt", "mn", "bytes"], rows)
    )
    if plan is None:
        return
    step_rows = [
        [
            f"{position:02d}",
            "root" if step.root else "dependency",
            step.kind,
            f"{step.source_bank or '-'} {step.source_number:03d}",
            step.source_name,
            f"{step.target.bank} {step.target.slot:03d}",
        ]
        for position, step in enumerate(plan.steps, start=1)
    ]
    print(render.table(["#", "role", "kind", "source", "name", "target"], step_rows))
    for warning in plan.warnings:
        print(f"warning: {warning}")
    for skipped in plan.skipped:
        print(f"skipped: {skipped}")


def _record_import_plan(  # noqa: PLR0913 - the selection is the call contract
    device: Bridge,
    args: argparse.Namespace,
    source: importer.ImportSource,
    *,
    to_bank: str,
    source_bank: str | None,
    selected: list[int] | None,
) -> tuple[importplan.ImportPlan, banks.Profile]:
    """Resolve a record import selection without writing anything."""
    profile = _profile(args)
    target = _bank(args, to_bank)
    _require_writable_bank(target, profile)
    if selected is not None and source_bank is None:
        raise CliError("--select needs --source-bank", code=2)
    try:
        destination = importplan.snapshot(device, profile)
    except DeviceError as exc:
        raise CliError(f"cannot read the destination: {exc}", code=1) from exc
    planner = importplan.Planner(source, destination, target_profile=profile)
    if source_bank is not None:
        if selected is not None:
            plan = planner.plan_single(
                [(source_bank, slot) for slot in selected],
                to_bank,
                append=bool(getattr(args, "append", False)),
            )
        elif getattr(args, "append", False):
            plan = planner.plan_append(source_bank, to_bank)
        else:
            plan = planner.plan_bank(source_bank, to_bank)
    else:
        selections = [
            (
                record.source_bank or "",
                record.mn if record.mn is not None else record.index,
            )
            for record in source.records
        ]
        plan = planner.plan_single(
            selections, to_bank, append=bool(getattr(args, "append", False))
        )
    return plan, profile


def _write_record_plan(
    device: Bridge,
    profile: banks.Profile,
    plan: importplan.ImportPlan,
    args: argparse.Namespace,
    *,
    prefix: str,
) -> Path:
    """Write every resolved step through the gated session; return the backup."""
    safety = _safety_gate(device, _safety_dir(args, prefix))
    session = WriteSession(device)
    for step in plan.steps:
        bank = banks.bank(profile, step.target.bank)
        if bank.memory_type is None:  # pragma: no cover - planner checked
            raise CliError(f"{bank.label} has no memory type", code=2)
        record = dumps.parse_dump(
            messages.bulk_dump(
                0, bank.format, bank.memory_type, step.target.slot, step.data
            )
        )
        session.write(record, action=f"import {bank.label} {step.target.slot:03d}")
    return safety.directory


def _cmd_import(device: Bridge | None, args: argparse.Namespace) -> None:
    source = importer.read_import(args.file)
    source_bank = getattr(args, "source_bank", None)
    selected = _selected_slots(getattr(args, "select", None))
    preview = _preview_records(source, source_bank, selected)
    to_bank = getattr(args, "to", None)
    if to_bank is None:
        _print_import_plan(source, preview, None)
        return
    if device is None:
        raise CliError("import --to needs a unit", code=2)
    if not (args.allow_write and args.yes):
        raise CliError(
            "import --to writes to the unit; pass --allow-write and --yes", code=2
        )
    plan, profile = _record_import_plan(
        device,
        args,
        source,
        to_bank=to_bank,
        source_bank=source_bank,
        selected=selected,
    )
    _print_import_plan(source, preview, plan)
    if getattr(args, "plan", False):
        return
    if not plan.steps:
        raise CliError("the plan is empty; nothing to import", code=2)
    directory = _write_record_plan(device, profile, plan, args, prefix="pre-import-")
    print(f"imported {len(plan.steps)} record(s); safety backup at {directory}")


def _cmd_export(_device: Bridge | None, args: argparse.Namespace) -> None:
    output = Path(args.output)
    records: list[dumps.Record] = []
    bank_key = getattr(args, "bank", None)
    if bank_key is not None:
        # device needed; _device should be provided
        if _device is None:
            raise CliError("export from a bank needs a unit", code=2)
        bank = _bank(args, bank_key)
        if bank.memory_type is None:
            raise CliError(f"{bank.label} has no memory type", code=2)
        fmt_map = {
            banks.Kind.VOICE: dumps.FMT_VOICE,
            banks.Kind.DRUM: dumps.FMT_DRUM,
            banks.Kind.PERFORMANCE: dumps.FMT_PERF,
            banks.Kind.MULTI: dumps.FMT_MULTI,
            banks.Kind.SETUP: dumps.FMT_SETUP,
        }
        fmt = fmt_map[bank.kind]
        slot = getattr(args, "slot", None)
        if slot is None:
            for index in range(bank.count):
                records.append(
                    _device.read_record(fmt, bank.memory_type, bank.first + index)
                )
        else:
            records.append(
                _device.read_record(fmt, bank.memory_type, bank.first + slot)
            )
    elif getattr(args, "db", None) is not None:
        raise CliError("export from a library is not implemented in this card", code=2)
    else:
        raise CliError("export needs --bank or --db", code=2)
    frames = [
        messages.bulk_dump(
            0,
            r.fmt,
            r.mt if r.mt is not None else 0,
            r.mn if r.mn is not None else 0,
            r.data,
        )
        for r in records
    ]
    _write_frames(output, frames, getattr(args, "force", False))
    print(f"wrote {len(frames)} record(s) to {output}")


def _cmd_send(device: Bridge, args: argparse.Namespace) -> None:
    source = importer.read_import(args.file)
    # preview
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
    # validate targets
    for source_record in source.records:
        if source_record.mt is None or source_record.mn is None:
            raise CliError(f"record {source_record.index} has no memory target", code=2)
        bank = _target_bank(device.profile, source_record.mt, source_record.mn)
        if bank is None:
            raise CliError(
                f"record {source_record.index} target "
                f"mt={source_record.mt} mn={source_record.mn} is unknown",
                code=2,
            )
        if bank.rom:
            raise CliError(
                f"record {source_record.index} targets a read-only bank", code=2
            )
        if not bank.present:
            raise CliError(
                f"record {source_record.index} targets an absent bank", code=2
            )
        if not bank.writable or not _profile(args).writes_allowed:
            raise CliError(
                f"record {source_record.index} targets a non-writable bank", code=2
            )
    if not (args.allow_write and args.yes):
        raise CliError("send writes to the unit; pass --allow-write and --yes", code=2)
    destination = _safety_dir(args, "pre-send-")
    safety = _safety_gate(device, destination)
    session = WriteSession(device)
    for source_record in source.records:
        record = _source_to_record(source_record)
        session.write(record, action=f"send {source_record.kind} {source_record.name}")
    print(f"sent {len(source.records)} record(s); safety backup at {safety.directory}")


def _cmd_store(device: Bridge, args: argparse.Namespace) -> None:
    bank = _editable_bank(args, _bank_kind(args), args.slot)
    kind = bank.kind
    fmt_map = {
        banks.Kind.VOICE: dumps.FMT_VOICE,
        banks.Kind.DRUM: dumps.FMT_DRUM,
        banks.Kind.PERFORMANCE: dumps.FMT_PERF,
        banks.Kind.MULTI: dumps.FMT_MULTI,
        banks.Kind.SETUP: dumps.FMT_SETUP,
    }
    fmt = fmt_map[kind]
    record = device.read_edit_buffer(fmt)
    mt = bank.memory_type
    if mt is None:  # pragma: no cover - _editable_bank guards this
        raise CliError(f"{bank.label} has no memory type", code=2)
    record = dumps.parse_dump(
        messages.bulk_dump(0, fmt, mt, bank.first + args.slot, record.data)
    )
    destination = _safety_dir(args, "pre-store-")
    print(f"about to store edit buffer into {bank.label} {args.slot:03d}")
    safety = _safety_gate(device, destination)
    WriteSession(device).write(record, action=f"store {bank.label} {args.slot:03d}")
    print(
        f"stored edit buffer into {bank.label} {args.slot:03d}; "
        f"safety backup at {safety.directory}"
    )


def _db_path(args: argparse.Namespace) -> str:
    return getattr(args, "db", None) or syxdb.default_path()


def _cmd_db_import(  # noqa: C901 -- open, ingest and close are distinct phases
    device: Bridge | None, args: argparse.Namespace
) -> int:
    """Import a file, directory tree or archive into the sysex library.

    Returns 0 when the import had no issues, 1 when any file or archive
    member failed (or the import was cancelled) -- records already
    imported stay imported -- and raises :class:`CliError` with code 2
    for a missing source path or a library that cannot be opened.  An
    unexpected exception from the ingest itself is reported on stderr
    and returns 1, with records already committed kept, rather than
    being mistaken for an open failure.  The CLI has no per-hit prompt,
    so same-sound duplicates -- records that match a stored one except
    for the name or the effect settings -- are silently skipped, as the
    TUI does under "Skip all duplicates of the same sound";
    ``--keep-fx-variants`` keeps the effects-only variants.  The sample sidecar
    is opened only when samples are enabled, so ``--no-samples`` never
    creates one.
    """
    source = Path(args.file)
    if not source.exists() and not source.is_symlink():
        raise CliError(f"{args.file} does not exist", code=2)
    path = _db_path(args)
    no_samples = bool(getattr(args, "no_samples", False))
    # Open, ingest and close are separate phases: an open or close
    # failure is a refusal (code 2), while an unexpected ingest failure
    # is reported and returns 1 with committed rows kept.
    stack = ExitStack()
    try:
        lib = stack.enter_context(syxdb.SyxLibrary(path))
        store = None
        if not no_samples:
            store = stack.enter_context(
                waveassets.WaveAssetStore(libraryassets.asset_path_for(lib.path))
            )
    except Exception as exc:
        try:
            stack.close()
        except Exception:  # cleanup must not mask the open failure
            pass
        raise CliError(str(exc) or exc.__class__.__name__, code=2) from exc
    summary = libraryingest.IngestSummary()
    ingest_failed = False
    try:
        summary = libraryingest.import_path(
            source,
            lib,
            store=store,
            recursive=not getattr(args, "no_recursive", False),
            policy=(
                DuplicatePolicy.DISCARD_FULL
                if getattr(args, "keep_fx_variants", False)
                else DuplicatePolicy.DISCARD_SOUND
            ),
            capture_samples=not no_samples,
            period_ns=getattr(args, "period_ns", None),
            sds_dir=getattr(args, "samples", None),
        )
    except Exception as exc:  # unexpected ingest failure
        message = str(exc) or exc.__class__.__name__
        print(f"error: {message}", file=sys.stderr)
        ingest_failed = True
    try:
        stack.close()
    except Exception as exc:
        raise CliError(str(exc) or exc.__class__.__name__, code=2) from exc
    if ingest_failed:
        return 1
    print(
        f"imported {summary.imported} record(s) into {path}; "
        f"skipped {summary.skipped} duplicate(s)"
        + (
            f" ({summary.hidden_skipped} already hidden)"
            if summary.hidden_skipped
            else ""
        )
    )
    if summary.linked:
        print(f"linked sample assets to {summary.linked} record(s)")
    for issue in summary.issues:
        label = "unsupported" if issue.unsupported_archive else "issue"
        print(f"{label}: {issue.path}: {issue.reason}", file=sys.stderr)
    if summary.cancelled:
        print("cancelled: import was cancelled", file=sys.stderr)
        return 1
    return 1 if summary.issues else 0


# --- library sample assets ---------------------------------------------------


def _library_assets_stats(store: waveassets.WaveAssetStore) -> None:
    stats = store.stats()
    print(
        f"samples {stats['samples']}, keymaps {stats['keymaps']}, "
        f"sets {stats['sets']}, links {stats['links']}"
    )
    print(f"sidecar {store.path}")


def _library_assets_sets(
    store: waveassets.WaveAssetStore, _lib: syxdb.SyxLibrary
) -> None:
    stored_sets = store.list_sets()
    if not stored_sets:
        print("no wave sets")
        return
    for stored in stored_sets:
        links = len(store.record_ids(stored.id))
        print(
            f"set {stored.id} {stored.set_digest[:12]} "
            f"{stored.source_container} samples={len(stored.samples)} "
            f"waves={len(stored.waveforms)} links={links} "
            f"{stored.source_path}"
        )


def _library_assets_capture(
    store: waveassets.WaveAssetStore,
    lib: syxdb.SyxLibrary,
    args: argparse.Namespace,
) -> None:
    period_ns = getattr(args, "period_ns", None)
    samples = getattr(args, "samples", None)
    stored = store.capture_source(args.file, period_ns=period_ns, sds_dir=samples)
    if stored is None:
        print(
            f"no sample assets captured: {args.file} has no readable wave "
            "image or no user-RAM sample dependency"
        )
        return
    linked = libraryassets.capture_and_link(
        store, lib, args.file, period_ns=period_ns, sds_dir=samples
    )
    print(
        f"set {stored.set_digest[:12]} samples {len(stored.samples)} "
        f"waves {len(stored.waveforms)} keymaps {len(stored.keymaps)} "
        f"linked {linked} record(s)"
    )


def _backup_sqlite_file(source: Path, target: Path) -> None:
    """Copy a SQLite database consistently, including WAL content."""
    source_uri = source.resolve().as_uri() + "?mode=ro"
    src = sqlite3.connect(source_uri, uri=True)
    try:
        dst = sqlite3.connect(str(target))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def _backup_copy(source: Path, target: Path, *, is_db: bool) -> None:
    """Copy one backup file, using the SQLite backup API for databases."""
    if is_db:
        try:
            _backup_sqlite_file(source, target)
        except (sqlite3.Error, OSError) as exc:
            if target.exists():
                try:
                    target.unlink()
                except OSError:
                    pass
            print(f"skipped {source} (not a readable SQLite database: {exc})")
            return
    else:
        shutil.copy2(source, target)
    print(f"copied {source} -> {target}")


def _library_assets_backup(args: argparse.Namespace) -> None:
    library_path = _db_path(args)
    if library_path == ":memory:":
        print("skipped :memory: (in-memory library)")
        return
    library = Path(library_path)
    sidecar = Path(libraryassets.asset_path_for(library_path))
    device_state = sidecar.with_name("wave_device_state.json")
    destination = Path(args.dir)
    if destination.exists():
        if not destination.is_dir():
            raise CliError(f"{destination} is not a directory", code=2)
        if any(destination.iterdir()) and not args.force:
            raise CliError(
                f"{destination} is not empty; pass --force to overwrite", code=2
            )
    destination.mkdir(parents=True, exist_ok=True)
    db_sources = {library, sidecar}
    for source in (library, sidecar, device_state):
        if not source.is_file():
            print(f"skipped {source} (not found)")
            continue
        _backup_copy(source, destination / source.name, is_db=source in db_sources)


def _cmd_library_assets(_device: Bridge | None, args: argparse.Namespace) -> None:
    if args.assets_command == "backup":
        _library_assets_backup(args)
        return
    path = _db_path(args)
    with syxdb.SyxLibrary(path) as lib:
        try:
            with waveassets.WaveAssetStore(
                libraryassets.asset_path_for(lib.path)
            ) as store:
                if args.assets_command == "stats":
                    _library_assets_stats(store)
                elif args.assets_command == "sets":
                    _library_assets_sets(store, lib)
                else:
                    _library_assets_capture(store, lib, args)
        except (sqlite3.Error, waveassets.WaveAssetError) as exc:
            raise CliError(str(exc), code=2) from exc


def _cmd_db_list(_device: Bridge | None, args: argparse.Namespace) -> None:
    path = _db_path(args)
    with syxdb.SyxLibrary(path) as lib:
        rows = lib.list_records(
            kind=getattr(args, "kind", None),
            search=getattr(args, "search", None),
            favourites=(True if getattr(args, "favourites", False) else None),
            rating_equal=getattr(args, "rating", None),
            rating_at_least=getattr(args, "rating_at_least", None),
            order=getattr(args, "order", "id") or "id",
            inactive=getattr(args, "inactive", False),
        )
        out = [
            [
                str(r.id),
                r.kind,
                r.name,
                str(r.rating),
                "fav" if r.favourite else "",
                r.tags,
            ]
            for r in rows
        ]
        print(render.table(["id", "kind", "name", "rating", "fav", "tags"], out))
        print(f"{len(rows)} record(s) in {path}")


def _cmd_db_rate(_device: Bridge | None, args: argparse.Namespace) -> None:
    path = _db_path(args)
    with syxdb.SyxLibrary(path) as lib:
        if lib.get(args.id) is None:
            raise CliError(f"library has no record {args.id}", code=2)
        lib.set_rating(args.id, args.stars)
    print(f"rated {args.id} = {args.stars}")


def _cmd_db_tag(_device: Bridge | None, args: argparse.Namespace) -> None:
    path = _db_path(args)
    with syxdb.SyxLibrary(path) as lib:
        if lib.get(args.id) is None:
            raise CliError(f"library has no record {args.id}", code=2)
        lib.set_tags(args.id, args.tags)
    print(f"tagged {args.id}")


def _cmd_db_note(_device: Bridge | None, args: argparse.Namespace) -> None:
    path = _db_path(args)
    with syxdb.SyxLibrary(path) as lib:
        if lib.get(args.id) is None:
            raise CliError(f"library has no record {args.id}", code=2)
        lib.set_note(args.id, args.note)
    print(f"noted {args.id}")


def _cmd_db_fav(_device: Bridge | None, args: argparse.Namespace) -> None:
    path = _db_path(args)
    with syxdb.SyxLibrary(path) as lib:
        if lib.get(args.id) is None:
            raise CliError(f"library has no record {args.id}", code=2)
        favourite = lib.toggle_favourite(args.id)
    state = "a favourite" if favourite else "not a favourite"
    print(f"row {args.id} is {state}")


def _cmd_db_dedupe(_device: Bridge | None, args: argparse.Namespace) -> None:
    path = _db_path(args)
    with syxdb.SyxLibrary(path) as lib:
        groups = lib.duplicate_groups()
        merged = 0
        for group in groups:
            for other in group.others:
                lib.discard(other.id, merge_into=group.best.id)
                merged += 1
    print(f"deduped {merged} record(s) in {path}")


def _cmd_db_reindex(_device: Bridge | None, args: argparse.Namespace) -> None:
    path = _db_path(args)
    with syxdb.SyxLibrary(path) as lib:
        count = lib.reindex()
    print(f"reindexed {count} record(s) in {path}")


def _cmd_db_capture(device: Bridge, args: argparse.Namespace) -> None:
    bank = _editable_bank(args, _bank_kind(args), args.slot)
    kind = bank.kind
    fmt_map = {
        banks.Kind.VOICE: dumps.FMT_VOICE,
        banks.Kind.DRUM: dumps.FMT_DRUM,
        banks.Kind.PERFORMANCE: dumps.FMT_PERF,
        banks.Kind.MULTI: dumps.FMT_MULTI,
        banks.Kind.SETUP: dumps.FMT_SETUP,
    }
    fmt = fmt_map[kind]
    mt = bank.memory_type
    if mt is None:  # pragma: no cover
        raise CliError(f"{bank.label} has no memory type", code=2)
    record = device.read_record(fmt, mt, bank.first + args.slot)
    path = _db_path(args)
    with syxdb.SyxLibrary(path) as lib:
        try:
            hidden = lib.hidden_sounds().find(record.data, kind)
        except ValueError:
            hidden = []  # a kind the library cannot index: insert reports it
        if hidden:
            print(
                f"not captured: {bank.label} {args.slot:03d} is the same sound "
                f"as hidden library id {hidden[0].id}; restore that row to "
                "capture it again"
            )
            return
        rid = lib.insert_record(
            record.data,
            kind=kind,
            source_kind=bank.kind,
            source_path=bank.label,
            source_slot=args.slot,
            name=record.name,
        )
    print(f"captured {bank.label} {args.slot:03d} as library id {rid}")


def _cmd_db_send(device: Bridge, args: argparse.Namespace) -> None:
    path = _db_path(args)
    rid = args.id
    with syxdb.SyxLibrary(path) as lib:
        rec = lib.get(rid)
    if rec is None:
        raise CliError(f"library has no record {rid}", code=2)
    if getattr(args, "preview", False):
        print(f"preview: {rec.name} ({rec.kind})")
        return
    fmt_map = {
        dumps.VOICE: dumps.FMT_VOICE,
        dumps.DRUM: dumps.FMT_DRUM,
        dumps.PERFORMANCE: dumps.FMT_PERF,
        dumps.MULTI: dumps.FMT_MULTI,
    }
    fmt = fmt_map.get(rec.kind)
    if fmt is None:
        raise CliError(f"cannot send kind {rec.kind}", code=2)
    # validate target bank/slot
    bank_key = getattr(args, "bank", None)
    slot = getattr(args, "slot", None)
    if bank_key is None or slot is None:
        raise CliError("db-send needs BANK and SLOT", code=2)
    bank = _bank(args, bank_key)
    _require_writable_bank(bank, _profile(args))
    mt = bank.memory_type
    if mt is None:
        raise CliError(f"{bank.label} has no memory type", code=2)
    record = dumps.parse_dump(
        messages.bulk_dump(0, fmt, mt, bank.first + slot, rec.record)
    )
    if not (args.allow_write and args.yes):
        raise CliError(
            "db-send writes to the unit; pass --allow-write and --yes", code=2
        )
    destination = _safety_dir(args, "pre-db-send-")
    safety = _safety_gate(device, destination)
    session = WriteSession(device)
    session.write(record, action=f"db-send {rid}")
    print(
        f"sent library {rid} to {bank.label} {slot:03d}; "
        f"safety backup at {safety.directory}"
    )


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
    only: tuple[tuple[str, int], ...] | None = None
    if getattr(args, "only_changed", False):
        changed = backup.read_changed(args.dir)
        if changed is None:
            raise CliError(
                f"no changed-slot record at "
                f"{Path(args.dir) / backup.CHANGED_FILE}; "
                "--only-changed needs one beside the backup",
                code=2,
            )
        only = changed
    manifest = backup.read_manifest(args.dir)
    if only is None:
        count = len(manifest.records)
    else:
        wanted = set(only)
        count = sum(
            (entry.bank, entry.mn) in wanted for entry in manifest.records
        )
    safety_dir = (
        Path(args.safety) if args.safety else _default_backup_dir("pre-restore-")
    )
    print(
        f"about to restore {count} record(s) from {args.dir}; "
        f"the current memory goes to {safety_dir}"
    )
    safety = backup.backup_all(device, safety_dir)
    gate = SessionGate()
    gate.arm(safety)
    device.gate = gate
    report = backup.restore_all(device, args.dir, only=only)
    print(
        f"restored {len(report.restored)} record(s); "
        f"safety backup at {safety.directory}"
    )


# --- voice and drum editing --------------------------------------------------


def _stored_bank(args: argparse.Namespace, kind: str, slot: int) -> banks.Bank:
    """The directly readable bank a stored-record command can address."""
    bank = _bank(args, args.bank)
    if bank.kind != kind:
        raise CliError(f"{bank.label} holds {bank.kind}, not {kind}", code=2)
    if not bank.present:
        raise CliError(f"{bank.label} is not present", code=2)
    if bank.rom:
        raise CliError(f"{bank.label} is read only", code=2)
    if bank.memory_type is None or not bank.direct_read:  # pragma: no cover
        # No present non-ROM bank lacks a direct read; absent and ROM banks
        # were refused above with their own messages.
        raise CliError(f"{bank.label} cannot be read directly", code=2)
    if not 0 <= slot < bank.count:
        raise CliError(
            f"{bank.label} has {bank.count} slot(s), so {slot} is outside "
            f"0..{bank.count - 1}",
            code=2,
        )
    return bank


def _editable_bank(args: argparse.Namespace, kind: str, slot: int) -> banks.Bank:
    """The writable, directly readable bank a stored-record edit can address."""
    bank = _stored_bank(args, kind, slot)
    if not _profile(args).writes_allowed:
        raise CliError(f"writes are disabled for profile {_profile(args).name}", code=2)
    if not bank.writable:  # pragma: no cover - every profile bank is covered
        raise CliError(f"{bank.label} is read only", code=2)
    return bank


def _read_slot(device: Bridge, bank: banks.Bank, slot: int) -> dumps.Record:
    if bank.memory_type is None:  # pragma: no cover - _editable_bank checked it
        raise CliError(f"{bank.label} has no memory type", code=2)
    return device.read_record(bank.format, bank.memory_type, bank.first + slot)


def _binding_key(raw: str) -> int | str:
    """A parameter argument: a parameter number, or a binding key."""
    try:
        return int(raw)
    except ValueError:
        return raw


def _binding(table: model.BindingTable, raw: str) -> model.Binding:
    try:
        return table.binding(_binding_key(raw))
    except model.BindingKeyError as exc:
        raise CliError(str(exc), code=2) from None


def _range_text(binding: model.Binding) -> str:
    low = binding.param.display_min
    high = binding.param.display_max
    if low is not None and high is not None:
        return f"{low}..{high}"
    # Bound tables hold only numeric rows, so this cannot refuse.
    low, high = model.scheme_range(binding.encoding, binding.param.bits)
    return f"{low}..{high}"


def _parameter_rows(
    table: model.BindingTable,
    data: bytes,
    only: str | None = None,
) -> list[list[str]]:
    selected = [_binding(table, only)] if only is not None else list(table)
    rows: list[list[str]] = []
    for binding in selected:
        rows.append(
            [
                "-" if binding.param.param is None else str(binding.param.param),
                binding.key,
                binding.param.name,
                str(binding.get(data)),
                _range_text(binding),
            ]
        )
    return rows


def _cmd_select(device: Bridge, args: argparse.Namespace) -> None:
    bank = _bank(args, args.bank)
    if not bank.present:
        raise CliError(f"{bank.label} is not present", code=2)
    channel = _channel_index(args)
    try:
        selection = banks.selection(_profile(args), args.bank, args.slot)
        messages = selection.messages(channel)
    except (KeyError, ValueError) as exc:
        raise CliError(str(exc), code=2) from None
    for message in messages:
        device.send(bytes(message))
    print(
        f"selected {args.bank} {args.slot:03d} on channel {channel + 1} "
        f"(CC0 {selection.cc0}, CC32 {selection.cc32}, "
        f"program {selection.program})"
    )


def _group(
    groups: dict[int, model.BindingTable],
    value: int | None,
    what: str,
) -> tuple[int, model.BindingTable]:
    """One sub-group table, with ``0`` (the common block) as the default."""
    key = 0 if value is None else value
    table = groups.get(key)
    if table is None:
        raise CliError(
            f"{what} must be one of {', '.join(map(str, groups))}",
            code=2,
        )
    return key, table


def _show_group(  # noqa: PLR0913, PLR0917 -- one argument per display choice
    device: Bridge,
    args: argparse.Namespace,
    bank: banks.Bank,
    groups: dict[int, model.BindingTable],
    value: int | None,
    what: str,
    word: str,
    slot: int,
    *,
    show_slot: bool = True,
) -> None:
    """Read one stored record and print one of its sub-group tables."""
    group, table = _group(groups, value, what)
    record = _read_slot(device, bank, slot)
    prefix = f"{bank.label} {slot:03d}" if show_slot else bank.label
    where = "common" if value is None else f"{word} {group}"
    print(f"{prefix}: {record.name} ({where})")
    rows = _parameter_rows(table, record.data, args.param)
    print(render.table(["#", "key", "name", "value", "range"], rows))


def _cmd_params(device: Bridge, args: argparse.Namespace) -> None:
    bank = _stored_bank(args, banks.Kind.VOICE, args.slot)
    record = _read_slot(device, bank, args.slot)
    print(f"{bank.label} {args.slot:03d}: {record.name}")
    rows = _parameter_rows(model.VOICE_BINDINGS, record.data, args.param)
    print(render.table(["#", "key", "name", "value", "range"], rows))


def _cmd_drum(device: Bridge, args: argparse.Namespace) -> None:
    bank = _stored_bank(args, banks.Kind.DRUM, 0)
    _show_group(
        device,
        args,
        bank,
        model.DRUM_BINDINGS,
        args.key,
        "drum key",
        "key",
        0,
        show_slot=False,
    )


def _cmd_multi(device: Bridge, args: argparse.Namespace) -> None:
    bank = _stored_bank(args, banks.Kind.MULTI, args.slot)
    _show_group(
        device,
        args,
        bank,
        model.MULTI_BINDINGS,
        args.part,
        "multi part",
        "part",
        args.slot,
    )


def _cmd_perf(device: Bridge, args: argparse.Namespace) -> None:
    bank = _stored_bank(args, banks.Kind.PERFORMANCE, args.slot)
    _show_group(
        device,
        args,
        bank,
        model.PERF_BINDINGS,
        args.layer,
        "performance layer",
        "layer",
        args.slot,
    )


def _cmd_setup(device: Bridge, args: argparse.Namespace) -> None:
    if _profile(args) is banks.SY85:
        raise CliError(
            "the setup table is not transcribed for the SY85 profile", code=2
        )
    bank = _stored_bank(args, banks.Kind.SETUP, 0)
    record = _read_slot(device, bank, 0)
    print(f"{bank.label}: {record.name}")
    rows = _parameter_rows(_SETUP_BINDINGS, record.data, args.param)
    print(render.table(["#", "key", "name", "value", "range"], rows))


def _safety_gate(device: Bridge, destination: Path) -> backup.Backup:
    """Take a full backup, then arm the shared gate with it."""
    safety = backup.backup_all(device, destination)
    gate = SessionGate()
    gate.arm(safety)
    device.gate = gate
    return safety


def _safety_dir(args: argparse.Namespace, prefix: str) -> Path:
    return Path(args.safety) if args.safety else _default_backup_dir(prefix)


def _commit_edit(  # noqa: PLR0913, PLR0917 -- the edit context is the signature
    device: Bridge,
    args: argparse.Namespace,
    record: dumps.Record,
    table: model.BindingTable,
    binding: model.Binding,
    where: str,
    *,
    done: str | None = None,
    action: str | None = None,
) -> None:
    """Validate, take a full safety backup, then write and read back."""
    try:
        before = binding.get(record.data)
        low, high = model.scheme_range(binding.encoding, binding.param.bits)
        if low <= args.value <= high:
            documented = binding.documented_range()
            if documented is not None:
                doc_low, doc_high = documented
                if not doc_low <= args.value <= doc_high:
                    raise CliError(
                        f"{binding.param.name}: value must be "
                        f"{doc_low}..{doc_high}, got {args.value}",
                        code=2,
                    )
        data = table.set(record.data, binding.key, args.value)
    except ValueError as exc:
        raise CliError(str(exc), code=2) from None
    destination = _safety_dir(args, "pre-edit-")
    print(
        f"about to set {where} {binding.key} "
        f"from {before} to {args.value}; the current memory goes to {destination}"
    )
    safety = _safety_gate(device, destination)
    WriteSession(device).write(
        replace(record, data=data),
        action=action or f"set {where} {binding.key}",
    )
    ending = done or f"{where} {binding.key} to {args.value}"
    print(f"set {ending}; safety backup at {safety.directory}")


def _cmd_set(device: Bridge, args: argparse.Namespace) -> None:
    bank = _editable_bank(args, banks.Kind.VOICE, args.slot)
    binding = _binding(model.VOICE_BINDINGS, args.param)
    record = _read_slot(device, bank, args.slot)
    _commit_edit(
        device,
        args,
        record,
        model.VOICE_BINDINGS,
        binding,
        f"{bank.label} {args.slot:03d}",
        done=(f"{binding.key} to {args.value} on {bank.label} {args.slot:03d}"),
        action=f"set {binding.key} on {bank.label}",
    )


def _cmd_set_drum(device: Bridge, args: argparse.Namespace) -> None:
    bank = _editable_bank(args, banks.Kind.DRUM, 0)
    group, table = _group(model.DRUM_BINDINGS, args.key, "drum key")
    binding = _binding(table, args.param)
    record = _read_slot(device, bank, 0)
    _commit_edit(device, args, record, table, binding, f"drum key {group}")


def _cmd_set_multi(device: Bridge, args: argparse.Namespace) -> None:
    bank = _editable_bank(args, banks.Kind.MULTI, args.slot)
    group, table = _group(model.MULTI_BINDINGS, args.part, "multi part")
    binding = _binding(table, args.param)
    record = _read_slot(device, bank, args.slot)
    where = (
        f"{bank.label} {args.slot:03d} common"
        if group == 0
        else f"{bank.label} {args.slot:03d} part {group}"
    )
    _commit_edit(device, args, record, table, binding, where)


def _cmd_set_perf(device: Bridge, args: argparse.Namespace) -> None:
    bank = _editable_bank(args, banks.Kind.PERFORMANCE, args.slot)
    group, table = _group(model.PERF_BINDINGS, args.layer, "performance layer")
    binding = _binding(table, args.param)
    record = _read_slot(device, bank, args.slot)
    where = (
        f"{bank.label} {args.slot:03d} common"
        if group == 0
        else f"{bank.label} {args.slot:03d} layer {group}"
    )
    _commit_edit(device, args, record, table, binding, where)


def _cmd_set_setup(device: Bridge, args: argparse.Namespace) -> None:
    bank = _editable_bank(args, banks.Kind.SETUP, 0)
    binding = _binding(_SETUP_BINDINGS, args.param)
    record = _read_slot(device, bank, 0)
    _commit_edit(device, args, record, _SETUP_BINDINGS, binding, bank.label)


def _cmd_init(device: Bridge, args: argparse.Namespace) -> None:
    bank = _editable_bank(args, _bank_kind(args), args.slot)
    kind = bank.kind
    if kind == banks.Kind.SETUP:
        raise CliError("setup has no documented initial record", code=2)
    kit = getattr(args, "kit", None) if kind == banks.Kind.DRUM else None
    key = getattr(args, "key", None) if kind == banks.Kind.DRUM else None
    record = initial.initial_record(
        kind,
        mt=bank.memory_type if bank.memory_type is not None else 0,
        mn=bank.first + args.slot,
        kit=kit,
        key=key,
    )
    destination = _safety_dir(args, "pre-init-")
    print(
        f"about to initialise {bank.label} {args.slot:03d} "
        "from documented initial values"
    )
    safety = _safety_gate(device, destination)
    WriteSession(device).write(record, action=f"init {bank.label} {args.slot:03d}")
    print(
        f"initialised {bank.label} {args.slot:03d}; safety backup at {safety.directory}"
    )


def _bank_kind(args: argparse.Namespace) -> str:
    return _bank(args, args.bank).kind


# --- effects, PC table and panel switches ------------------------------------


def _effect_table(kind: str) -> model.BindingTable:
    try:
        return _FX_KINDS[kind]
    except KeyError:
        raise CliError(f"{kind} has no effect block", code=2) from None


def _effect_bank(args: argparse.Namespace, slot: int) -> banks.Bank:
    bank = _bank(args, args.bank)
    _effect_table(bank.kind)
    return _stored_bank(args, bank.kind, slot)


def _effect_map(args: argparse.Namespace) -> effects.EffectMap:
    try:
        return effects.load_map(getattr(args, "map", None))
    except effects.EffectMapError as exc:
        raise CliError(str(exc), code=2) from None


def _measured_type(
    mapping: effects.EffectMap, type_number: int
) -> effects.MeasuredType:
    try:
        return mapping.measured_type(type_number)
    except effects.EffectMapError as exc:
        raise CliError(str(exc), code=2) from None


def _slot_value(data: bytes, base: int, slot: int) -> int:
    offset = base + (slot - 1) * 2
    if offset + 1 >= len(data):  # pragma: no cover - measured slots fit
        raise CliError("the record is too short for its effect block", code=2)
    return messages.decode_14bit(data[offset], data[offset + 1])


def _effect_raw(data: bytes, base: int, slots: tuple[int, ...]) -> int:
    """Read one logical parameter from its one- or two-slot measurement."""
    if len(slots) == 1:
        return _slot_value(data, base, slots[0])
    if len(slots) == 2:
        return (_slot_value(data, base, slots[0]) << 8) | _slot_value(
            data, base, slots[1]
        )
    raise CliError(f"cannot decode {len(slots)} effect slots", code=2)


def _effect_rows(
    kind: str,
    data: bytes,
    effect: int,
    mapping: effects.EffectMap,
    only: int | None = None,
) -> tuple[int, str, list[list[str]]]:
    table = _effect_table(kind)
    type_number = table.get(data, f"effect{effect}_type")
    measured = _measured_type(mapping, type_number)
    rows: list[list[str]] = []
    for parameter in measured.parameters:
        if only is not None and parameter.logical != only:
            continue
        base = _FX_BASE[effect]
        raw = (
            "-"
            if not parameter.slots
            else str(_effect_raw(data, base, parameter.slots))
        )
        raw_range = (
            "-"
            if parameter.raw_min is None or parameter.raw_max is None
            else f"{parameter.raw_min}..{parameter.raw_max}"
        )
        rows.append(
            [
                str(parameter.logical),
                parameter.name,
                parameter.printed_range,
                ", ".join(str(slot) for slot in parameter.slots),
                raw,
                raw_range,
            ]
        )
    if only is not None and not rows:
        raise CliError(
            f"effect type {type_number} has no logical parameter {only}", code=2
        )
    return type_number, measured.name, rows


def _print_effect_rows(
    label: str,
    effect: int,
    type_number: int,
    name: str,
    rows: list[list[str]],
) -> None:
    print(f"{label} effect {effect}: {type_number} {name}")
    print(render.table(["#", "name", "printed", "slot", "raw", "raw range"], rows))


def _print_effect_types() -> None:
    rows = [
        [
            str(effect.number),
            effect.name,
            str(sum(1 for parameter in effect.parameters if not parameter.reserved)),
            str(sum(1 for parameter in effect.parameters if parameter.qe)),
        ]
        for effect in effects.EFFECT_TYPES
    ]
    print(render.table(["#", "name", "params", "QE"], rows))


def _print_effect_type(number: int) -> None:
    try:
        effect = effects.effect_type(number)
    except KeyError as exc:
        raise CliError(str(exc), code=2) from None
    rows = [
        [
            str(parameter.number),
            parameter.name,
            parameter.range,
            "*" if parameter.qe else "",
            "reserved" if parameter.reserved else "",
        ]
        for parameter in effect.parameters
    ]
    print(f"effect {effect.number}: {effect.name}")
    print(render.table(["#", "name", "range", "QE", ""], rows))


def _cmd_fx(device: Bridge | None, args: argparse.Namespace) -> None:
    if args.fx_command in (None, "types"):
        _print_effect_types()
        return
    if args.fx_command == "type":
        _print_effect_type(args.number)
        return
    mapping = _effect_map(args)
    if args.fx_command == "stored":
        bank = _effect_bank(args, args.slot)
        record = _read_slot(device, bank, args.slot)  # type: ignore[arg-type]
        label = f"{bank.label} {args.slot:03d}"
        kind = bank.kind
    else:
        fmt = _FX_FORMATS[args.format]
        record = device.read_edit_buffer(fmt)  # type: ignore[union-attr]
        label = f"edit buffer ({args.format})"
        kind = dumps.format_spec(fmt)[0]
    type_number, name, rows = _effect_rows(
        kind, record.data, args.effect, mapping, args.param
    )
    _print_effect_rows(label, args.effect, type_number, name, rows)


def _write_edit(  # noqa: PLR0913, PLR0917 -- the edit context is the signature
    device: Bridge,
    args: argparse.Namespace,
    record: dumps.Record,
    data: bytes,
    where: str,
    field: str,
    before: object,
    after: object,
) -> None:
    """Take a full safety backup, then write and read back one record."""
    destination = _safety_dir(args, "pre-edit-")
    print(
        f"about to set {where} {field} from {before} to {after}; "
        f"the current memory goes to {destination}"
    )
    safety = _safety_gate(device, destination)
    WriteSession(device).write(
        replace(record, data=data), action=f"set {where} {field}"
    )
    print(f"set {where} {field} to {after}; safety backup at {safety.directory}")


def _cmd_set_fx(device: Bridge, args: argparse.Namespace) -> None:
    mapping = _effect_map(args)
    if args.set_fx_command == "stored":
        bank = _effect_bank(args, args.slot)
        record = _read_slot(device, bank, args.slot)
        kind = bank.kind
        where = f"{bank.label} {args.slot:03d}"
    else:
        fmt = _FX_FORMATS[args.format]
        record = device.read_edit_buffer(fmt)
        kind = dumps.format_spec(fmt)[0]
        where = f"edit buffer ({args.format})"
    table = _effect_table(kind)
    type_number = table.get(record.data, f"effect{args.effect}_type")
    measured = _measured_type(mapping, type_number)
    parameter = measured.parameter(args.param)
    if parameter is None:
        raise CliError(
            f"effect type {type_number} has no logical parameter {args.param}",
            code=2,
        )
    try:
        slots = mapping.param_slots(type_number, args.param)
        if (
            parameter.raw_min is not None
            and parameter.raw_max is not None
            and not parameter.raw_min <= args.value <= parameter.raw_max
        ):
            raise CliError(
                f"measured raw range is {parameter.raw_min}..{parameter.raw_max}, "
                f"got {args.value}",
                code=2,
            )
        values = effects.encode_slots(parameter, args.value)
    except effects.EffectMapError as exc:
        raise CliError(str(exc), code=2) from None
    base = _FX_BASE[args.effect]
    data = bytearray(record.data)
    before = _effect_raw(record.data, base, slots)
    for slot, value in zip(slots, values, strict=True):
        offset = base + (slot - 1) * 2
        if offset + 1 >= len(data):  # pragma: no cover - measured slots fit
            raise CliError("the record is too short for its effect block", code=2)
        high, low = messages.encode_14bit(value)
        data[offset] = high
        data[offset + 1] = low
    _write_edit(
        device,
        args,
        record,
        bytes(data),
        where,
        f"effect{args.effect} parameter{args.param}",
        before,
        args.value,
    )


def _pc_record(
    device: Bridge, args: argparse.Namespace
) -> tuple[banks.Bank, dumps.Record]:
    if _profile(args) is banks.SY85:
        raise CliError("the PC table is not transcribed for the SY85 profile", code=2)
    bank = _stored_bank(args, banks.Kind.SETUP, 0)
    record = _read_slot(device, bank, 0)
    needed = _PC_OFFSET + _PC_ENTRIES * _PC_ENTRY_BYTES
    if len(record.data) < needed:  # pragma: no cover - the setup record is 288
        raise CliError(
            f"{bank.label} is {len(record.data)} bytes; the PC table needs {needed}",
            code=2,
        )
    return bank, record


def _pc_entry(data: bytes, program: int) -> tuple[int, int]:
    offset = _PC_OFFSET + program * _PC_ENTRY_BYTES
    return data[offset], data[offset + 1]


def _cmd_pctable(device: Bridge, args: argparse.Namespace) -> None:
    bank, record = _pc_record(device, args)
    if args.program is not None and not 0 <= args.program < _PC_ENTRIES:
        raise CliError(
            f"program must be 0..{_PC_ENTRIES - 1}, got {args.program}", code=2
        )
    programs = (
        range(_PC_ENTRIES)
        if args.program is None
        else range(args.program, args.program + 1)
    )
    rows = []
    for program in programs:
        entry_bank, entry_program = _pc_entry(record.data, program)
        rows.append([f"{program:03d}", str(entry_bank), str(entry_program)])
    print(f"{bank.label}: {_PC_ENTRIES} PC entries")
    print(render.table(["#", "bank(20)", "program"], rows))


def _cmd_set_pctable(device: Bridge, args: argparse.Namespace) -> None:
    args.bank = "setup"
    bank, record = _pc_record(device, args)
    if not 0 <= args.program < _PC_ENTRIES:
        raise CliError(
            f"program must be 0..{_PC_ENTRIES - 1}, got {args.program}", code=2
        )
    fields = (
        ("bank(20)", args.bank_value, 127),
        ("program", args.source_program, 63),
    )
    for name, value, high in fields:
        if not 0 <= value <= high:
            raise CliError(f"{name} must be 0..{high}, got {value}", code=2)
    before_bank, before_program = _pc_entry(record.data, args.program)
    data = bytearray(record.data)
    offset = _PC_OFFSET + args.program * _PC_ENTRY_BYTES
    data[offset] = args.bank_value
    data[offset + 1] = args.source_program
    _write_edit(
        device,
        args,
        record,
        bytes(data),
        bank.label,
        f"PC {args.program:03d}",
        f"bank {before_bank}, program {before_program}",
        f"bank {args.bank_value}, program {args.source_program}",
    )


def _switch_number(raw: str) -> int:
    if raw.isdigit():
        number = int(raw)
        if 0 <= number < len(_SWITCHES):
            return number
    upper = raw.upper()
    if upper in _SWITCHES:
        return _SWITCHES.index(upper)
    for number, label in enumerate(_SWITCH_LABELS):
        if raw.casefold() == label.casefold():
            return number
    raise CliError(
        f"switch must be one of {', '.join(_SWITCHES)} or a panel label", code=2
    )


def _cmd_protect(device: Bridge, args: argparse.Namespace) -> None:
    if args.protect_command == "status":
        record = device.read_record(dumps.FMT_SETUP, 0, 0)
        value = _SETUP_BINDINGS.get(record.data, "bulk_protect_switch")
        print(f"bulk protect {'on' if value else 'off'}")
        return
    binding = _binding(_SETUP_BINDINGS, "bulk_protect_switch")
    number = binding.param.param
    if number is None:  # pragma: no cover - the switch row is not reserved
        raise CliError("bulk protect has no parameter number", code=2)
    value = 0 if args.protect_command == "off" else 1
    device.send_param(binding.param.group, binding.param.subgroup, number, value)
    print(f"bulk protect {'off' if value == 0 else 'on'}")


def _sds_client(device: Bridge, args: argparse.Namespace) -> sds.SdsClient:
    return sds.SdsClient(
        device.transport,
        channel=_channel_index(args),
        timeout=float(getattr(args, "timeout", 1.0)),
    )


def _sample_range(args: argparse.Namespace) -> range:
    first = int(getattr(args, "first", 0))
    last = int(getattr(args, "last", 63))
    if not 0 <= first <= last <= 0x3FFF:
        raise CliError("sample range must be 0..16383 with first <= last", code=2)
    return range(first, last + 1)


def _cmd_sample_info(device: Bridge | None, args: argparse.Namespace) -> None:
    if device is None:
        raise CliError("sample-info needs a unit", code=2)
    client = _sds_client(device, args)
    rows: list[list[str]] = []
    found: list[dict[str, object]] = []
    for number in _sample_range(args):
        try:
            header = client.probe(number)
        except sds.SdsError as exc:
            print(f"sample {number:03d}: {exc}", file=sys.stderr)
            continue
        if header is None or header.frames == 0:
            continue
        note = "" if header.number == number else f" (answered as {header.number})"
        rows.append(
            [
                f"{number:03d}",
                f"{header.number:03d}{note}",
                str(header.bits),
                f"{header.rate:.0f}",
                str(header.frames),
                f"{header.seconds:.3f}",
                f"{header.loop_start}-{header.loop_end}",
                {sds.LOOP_FORWARD: "fwd", sds.LOOP_ALTERNATE: "alt"}.get(
                    header.loop_type, "off"
                ),
            ]
        )
        found.append(
            {
                "number": header.number,
                "bits": header.bits,
                "rate": round(header.rate, 3),
                "frames": header.frames,
                "seconds": round(header.seconds, 3),
                "loop_start": header.loop_start,
                "loop_end": header.loop_end,
                "loop_type": header.loop_type,
            }
        )
    if args.json:
        print(json.dumps(found, indent=2))
        return
    if not rows:
        print("no samples found")
        return
    print(
        render.table(
            ["#", "sample", "bits", "rate", "frames", "seconds", "loop", "type"],
            rows,
        )
    )


def _cmd_sample_backup(device: Bridge | None, args: argparse.Namespace) -> None:
    if device is None:
        raise CliError("sample-backup needs a unit", code=2)
    destination = Path(args.dir)
    if destination.exists() and any(destination.iterdir()) and not args.force:
        raise CliError(f"{destination} is not empty; pass --force to add to it", code=2)
    destination.mkdir(parents=True, exist_ok=True)
    client = _sds_client(device, args)
    manifest: list[dict[str, object]] = []
    errors: list[str] = []
    seen: set[int] = set()
    for number in _sample_range(args):
        try:
            header = client.probe(number)
            if header is None or header.frames == 0:
                continue
            if header.number in seen:
                print(
                    f"sample {number:03d} answered as {header.number:03d}; "
                    "already captured"
                )
                continue
            sample = client.download(header.number)
        except sds.SdsError as exc:
            errors.append(f"sample {number:03d}: {exc}")
            continue
        data = sds.build_file(sample)
        path = destination / f"sample{sample.header.number:02d}.syx"
        path.write_bytes(data)
        seen.add(sample.header.number)
        manifest.append(
            {
                "number": sample.header.number,
                "bits": sample.header.bits,
                "rate": round(sample.header.rate, 3),
                "period_ns": sample.header.period_ns,
                "frames": sample.header.frames,
                "words": len(sample.words),
                "loop_start": sample.header.loop_start,
                "loop_end": sample.header.loop_end,
                "loop_type": sample.header.loop_type,
                "file": path.name,
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
        print(
            f"sample {sample.header.number:03d}: {len(data)} bytes, "
            f"{sample.header.frames} words at {sample.header.rate:.0f} Hz"
        )
    (destination / "manifest.json").write_text(
        json.dumps(
            {
                "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                "port": getattr(device.transport, "name", ""),
                "samples": manifest,
                "errors": errors,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"backed up {len(manifest)} sample(s) to {destination}")
    if errors:
        raise CliError("; ".join(errors), code=1)


def _require_sds_writable(device: Bridge) -> None:
    """Sample Receive is blocked by bulk protect; name it before sending."""
    try:
        record = device.read_record(dumps.FMT_SETUP, 0, 0)
    except DeviceError:
        return
    if _SETUP_BINDINGS.get(record.data, "bulk_protect_switch"):
        raise CliError(
            "bulk protect is on; the TG500 blocks sample receive. "
            "Run 'tg500cli --allow-write --yes protect off' first.",
            code=2,
        )


def _occupied_sample_numbers(client: sds.SdsClient, numbers: list[int]) -> list[int]:
    """Which of ``numbers`` already hold a sample on the unit.

    A slot that cannot be probed counts as free, so a probe problem never
    blocks the send; the warning only claims what was read.
    """
    held: list[int] = []
    for number in numbers:
        try:
            header = client.probe(number)
        except Exception:
            continue
        if header is not None and header.frames:
            held.append(number)
    return held


def _cmd_sample_bank_send(  # noqa: C901 -- send, then verify, each with its notes
    device: Bridge | None, args: argparse.Namespace
) -> None:
    if device is None:
        raise CliError("sample-bank-send needs a unit", code=2)
    if not (args.allow_write and args.yes):
        raise CliError(
            "sample-bank-send writes wave RAM; pass --allow-write and --yes", code=2
        )
    directory = Path(args.dir)
    files = sorted(directory.glob("sample*.syx"))
    if not files:
        raise CliError(f"no sample*.syx files in {directory}", code=2)
    samples = [sds.parse_file(path.read_bytes()) for path in files]
    samples = [
        sample
        for sample in samples
        if int(args.first) <= sample.header.number <= int(args.last)
    ]
    if not samples:
        raise CliError("no samples in the requested number range", code=2)
    _require_sds_writable(device)
    client = _sds_client(device, args)
    total = len(samples)
    ordered = sorted(samples, key=lambda item: item.header.number)
    # The TG500 does not overwrite an occupied slot with a dump: it stores the
    # sample in the next free slot (seen on hardware), leaving the old one in
    # place and a duplicate beside it.  Say so before anything is written.
    occupied = _occupied_sample_numbers(client, [s.header.number for s in ordered])
    if occupied:
        listed = ", ".join(f"{number:03d}" for number in occupied)
        print(
            f"warning: sample slot(s) {listed} already hold a sample. The unit "
            "stores a dump in the next free slot instead of overwriting, so "
            "these will land elsewhere and leave duplicates; check "
            "`sample-info` afterwards.",
            flush=True,
        )
    # A dump request during the receive interrupts the TG500's write, so the
    # whole batch is sent first and only then verified.
    time.sleep(float(args.initial_settle))
    for position, sample in enumerate(ordered, 1):
        number = sample.header.number
        print(
            f"[{position}/{total}] sample {number:03d}: "
            f"{sample.header.frames} words at {sample.header.rate:.0f} Hz",
            flush=True,
        )
        client.upload_open_loop(sample, gap=float(args.gap))
        time.sleep(float(args.settle))
    if args.no_verify:
        print("sample bank send complete (verification skipped)")
        return
    time.sleep(float(args.verify_delay))
    verified = 0
    missing = 0
    for sample in ordered:
        number = sample.header.number
        header = client.probe(number)
        if header is None or header.frames == 0:
            print(
                f"sample {number:03d}: not dumpable at its number "
                "(may be above the SDS $1f limit or not stored)"
            )
            missing += 1
            continue
        got = client.download(number)
        if got.matches(sample):
            verified += 1
        else:
            print(
                f"sample {number:03d}: WARNING: read-back differs"
                + (
                    " (the slot was already occupied, so the unit most likely "
                    "stored this dump in another slot)"
                    if number in occupied
                    else ""
                )
            )
    print(
        f"sample bank send complete: {verified} verified, "
        f"{missing} not dumpable, {total} sent"
    )


def _wave_disk_companion(path: Path) -> Path | None:
    """Find a wave-only Disk2 beside a directory Disk1 (same file name)."""
    try:
        candidates = path.parent.parent.glob(f"*/{path.name}")
    except OSError:
        return None
    for candidate in candidates:
        if candidate == path or not candidate.is_file():
            continue
        try:
            data = candidate.read_bytes()
        except OSError:
            continue
        if wvall.is_wave_only_disk(data):
            return candidate
    return None


def _sample_wave_source(
    args: argparse.Namespace,
) -> tuple[bytes, wvall.WaveImage, Path]:
    """Load the image and, for a 1 MB two-disk set, concatenate its PCM."""
    path = Path(args.image)
    data = path.read_bytes()
    image = wvall.parse(data)
    secondary = (
        Path(args.wave_disk2)
        if getattr(args, "wave_disk2", None)
        else _wave_disk_companion(path)
    )
    if secondary is not None:
        try:
            data, image = wvall.combine_disks(data, secondary.read_bytes())
        except (OSError, wvall.WvallError) as exc:
            raise CliError(f"cannot combine the wave disks: {exc}", code=2) from exc
    return data, image, path


def _source_samples(directory: Path) -> dict[int, sds.SdsSample]:
    """Load a directory of captured SDS samples, keyed by source number.

    Print warnings to stderr for unparsable files and duplicate sample numbers.
    Keep the first sample for duplicates.
    """
    import sys

    files = sorted(directory.glob("sample*.syx"))
    if not files:
        raise CliError(f"no sample*.syx files in {directory}", code=2)
    samples: dict[int, sds.SdsSample] = {}
    for path in files:
        try:
            sample = sds.parse_file(path.read_bytes())
        except Exception as exc:  # pragma: no cover - runtime parse errors
            print(
                f"warning: cannot parse {path.name}: {exc}",
                file=sys.stderr,
            )
            continue
        number = sample.header.number
        if number in samples:
            print(
                f"warning: duplicate sample number {number} in {path.name}; "
                "keeping first occurrence",
                file=sys.stderr,
            )
            continue
        samples[number] = sample
    return samples


def _print_sample_plan(plan: sampleplan.SamplePlan, *, empty_target: bool) -> None:
    """Print one line per planned sample and keymap."""
    target_note = " (assumes an empty target)" if empty_target else ""
    for entry in plan.samples:
        print(
            f"sample {entry.source_number:03d} -> slot {entry.target_slot:03d} "
            f"(waveform {entry.waveform_number:02d})"
        )
    print(
        f"{len(plan.samples)} sample(s), {len(plan.keymaps)} keymap(s), "
        f"policy {plan.policy}{target_note}"
    )
    for source, target in plan.remaps:
        if source != target:
            print(f"waveform remap: {source} -> {target}")


def _print_wave_assignment(image: wvall.WaveImage, plan: sampleplan.SamplePlan) -> None:
    """Print the target waveform, name and sample slots for the panel step."""
    slots_by_wave: dict[int, list[int]] = {}
    for entry in plan.samples:
        slots_by_wave.setdefault(entry.waveform_number, []).append(entry.target_slot)
    remap = dict(plan.remaps)
    for source_wave, slots in slots_by_wave.items():
        try:
            waveform = sampleplan.source_waveform(image, source_wave)
        except sampleplan.SamplePlanError:
            continue
        target = remap.get(source_wave, source_wave)
        print(
            f'panel W{target:02d} "{waveform.name}": '
            f"samples {min(slots):02d}-{max(slots):02d}"
        )


def _sample_import_destination(args: argparse.Namespace) -> Path:
    if args.backup:
        return Path(args.backup)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return Path(f"sample-import-{stamp}")


def _sample_import_inputs(
    args: argparse.Namespace,
    data: bytes,
    image: wvall.WaveImage,
    plan: sampleplan.SamplePlan,
) -> tuple[dict[int, sds.SdsSample], dict[int, bytes]]:
    """Build the SDS samples and keymaps a sample plan needs."""
    if plan.samples and args.samples is None and args.period_ns is None:
        raise CliError(
            "converting the image needs --period-ns; pass it explicitly or "
            "send captured SDS files with --samples DIR",
            code=2,
        )
    if args.samples is not None:
        source = _source_samples(Path(args.samples))
        try:
            samples = sampleexec.retarget_samples(source, plan)
        except sampleexec.SampleExecError as exc:
            raise CliError(str(exc), code=2) from exc
    else:
        try:
            samples = sampleexec.samples_from_image(
                data, image, plan, period_ns=int(args.period_ns)
            )
        except (sampleexec.SampleExecError, ValueError) as exc:
            raise CliError(str(exc), code=2) from exc
    try:
        keymaps = sampleexec.keymaps_for_plan(image, plan, volume=int(args.volume))
    except (sampleexec.SampleExecError, ValueError) as exc:
        raise CliError(str(exc), code=2) from exc
    return samples, keymaps


def _run_sample_import(  # noqa: PLR0913 - the run needs its full context
    device: Bridge,
    args: argparse.Namespace,
    plan: sampleplan.SamplePlan,
    samples: dict[int, sds.SdsSample],
    keymaps: dict[int, bytes],
    *,
    record_plan: importplan.ImportPlan | None = None,
    record_writer: Callable[[object], None] | None = None,
) -> sampleexec.ExecutionResult:
    """Run the executor and print one line per phase."""
    destination = _sample_import_destination(args)
    adapter = sampleexec.BridgeSampleExecutor(
        device,
        timeout=float(args.timeout),
        gap=float(args.gap),
        sample_verify=str(getattr(args, "sample_verify", "full")),
        channel=_channel_index(args),
    )
    result = sampleexec.execute_sample_import(
        plan,
        device=adapter,
        backup_dir=destination,
        samples=samples,
        keymaps=keymaps,
        record_plan=record_plan,
        record_writer=record_writer,
        panel_assignment_confirmed=False,
    )
    for phase in result.phases:
        detail = f" ({phase.detail})" if phase.detail else ""
        error = f": {phase.error}" if phase.error else ""
        print(f"{phase.phase}: {phase.status}{detail}, {phase.count} step(s){error}")
    if result.failed:
        raise CliError(result.summary, code=1)
    print(f"backup directory: {result.backup_dir}")
    return result


def _cmd_sample_import_waves(
    device: Bridge | None,
    args: argparse.Namespace,
    data: bytes,
    image: wvall.WaveImage,
) -> None:
    """The waveform-selection path: samples and keymaps only."""
    selection = None if not args.waveform else list(dict.fromkeys(args.waveform))
    try:
        preview = sampleplan.plan_waveform_samples(
            image, waveforms=selection, policy="append"
        )
        preview = sampleplan.dense_wave_remaps(
            preview, image, base=int(args.waveform_offset)
        )
    except sampleplan.SamplePlanError as exc:
        raise CliError(str(exc), code=2) from exc
    if args.plan:
        _print_sample_plan(preview, empty_target=True)
        _print_wave_assignment(image, preview)
        print(
            "plan only: no device was opened and no sample, keymap or record "
            "was written"
        )
        return
    if device is None:  # pragma: no cover - only --plan runs offline
        raise CliError("sample-import needs a unit", code=2)
    if not (args.allow_write and args.yes):
        raise CliError(
            "sample-import writes wave RAM; pass --allow-write and --yes", code=2
        )
    _require_sds_writable(device)
    slots = sampleplan.inventory(
        device, timeout=float(args.timeout), channel=_channel_index(args)
    )
    occupied = {slot.number for slot in slots if slot.occupied}
    try:
        plan = sampleplan.plan_waveform_samples(
            image,
            waveforms=selection,
            occupied=occupied,
            policy="append",
        )
        plan = sampleplan.dense_wave_remaps(plan, image, base=int(args.waveform_offset))
    except sampleplan.SamplePlanError as exc:
        raise CliError(str(exc), code=1) from exc
    if not plan.samples:
        raise CliError("the selected waveforms need no sample sends", code=2)
    samples, keymaps = _sample_import_inputs(args, data, image, plan)
    fit_error = sampleexec.sample_ram_error(slots, plan, samples)
    if fit_error:
        raise CliError(fit_error, code=2)
    _print_sample_plan(plan, empty_target=False)
    _print_wave_assignment(image, plan)
    _run_sample_import(device, args, plan, samples, keymaps)
    print(
        "samples and keymaps are written; waveform Enable/From/To and names "
        "remain a panel step. No records were written."
    )
    print(f"panel worksheet: tg500cli g01-waves {args.image} --panel")


def _cmd_sample_import_records(  # noqa: C901, PLR0912, PLR0915 - plan/send/record
    device: Bridge | None,
    args: argparse.Namespace,
    data: bytes,
    image: wvall.WaveImage,
) -> None:
    """The record path: resolve records, plan samples, then write both."""
    if args.waveform:
        raise CliError(
            "--records chooses the waveforms from the record plan; "
            "do not also pass --waveform",
            code=2,
        )
    if not args.to:
        raise CliError("--records needs --to BANK", code=2)
    source = importer.read_import(args.records)
    selected = _selected_slots(args.select)
    preview = _preview_records(source, args.source_bank, selected)
    if device is None:  # pragma: no cover - offline only without records
        raise CliError("sample-import --records needs a unit", code=2)
    if not (args.allow_write and args.yes):
        raise CliError(
            "sample-import writes wave RAM and records; pass --allow-write and --yes",
            code=2,
        )
    try:
        record_plan, profile = _record_import_plan(
            device,
            args,
            source,
            to_bank=args.to,
            source_bank=args.source_bank,
            selected=selected,
        )
    except importplan.PlanError as exc:
        raise CliError(str(exc), code=1) from exc
    if not record_plan.steps:
        raise CliError("the plan is empty; nothing to import", code=2)
    _print_import_plan(source, preview, record_plan)

    by_key = {
        (
            record.source_bank or "",
            record.mn if record.mn is not None else record.index,
        ): record
        for record in source.records
    }
    planned_records: list[importer.SourceRecord] = []
    seen_keys: set[tuple[str, int]] = set()
    for step in record_plan.steps:
        key = (step.source_bank, step.source_number)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        record = by_key.get(key)
        if record is not None:
            planned_records.append(record)
    slots = sampleplan.inventory(
        device, timeout=float(args.timeout), channel=_channel_index(args)
    )
    occupied = {slot.number for slot in slots if slot.occupied}
    try:
        plan = sampleplan.plan_samples_for_records(
            planned_records,
            source_image=image,
            occupied=occupied,
            policy="append",
        )
    except sampleplan.SamplePlanError as exc:
        raise CliError(str(exc), code=1) from exc
    try:
        plan = sampleplan.dense_wave_remaps(plan, image, base=int(args.waveform_offset))
    except sampleplan.SamplePlanError as exc:
        raise CliError(str(exc), code=1) from exc
    remaps = dict(plan.remaps)
    unresolved = importplan.unresolved_voice_waves(record_plan, remaps)
    if unresolved and not args.allow_missing_samples:
        lines = ", ".join(
            f"{bank or 'source'} {number:03d} -> wave {wave:02d}"
            for bank, number, wave in unresolved
        )
        raise CliError(
            "voices reference user waveforms the source image does not plan: "
            f"{lines}; pass --allow-missing-samples only if those waveforms "
            "already exist on the target",
            code=2,
        )
    if unresolved:
        for bank, number, wave in unresolved:
            print(
                f"warning: {bank or 'source'} {number:03d} uses wave {wave:02d}, "
                "which this run does not plan"
            )
    record_plan = importplan.apply_wave_remaps(record_plan, remaps)
    _print_sample_plan(plan, empty_target=False)
    _print_wave_assignment(image, plan)
    if args.plan:
        print("plan only: no sample, keymap or record was written")
        return

    samples: dict[int, sds.SdsSample] = {}
    keymaps: dict[int, bytes] = {}
    if plan.samples or plan.keymaps:
        _require_sds_writable(device)
        samples, keymaps = _sample_import_inputs(args, data, image, plan)
        fit_error = sampleexec.sample_ram_error(slots, plan, samples)
        if fit_error:
            raise CliError(fit_error, code=2)

    safety: dict[str, Path] = {}

    def record_writer(plan_to_write: object) -> None:
        safety["dir"] = _write_record_plan(
            device,
            profile,
            plan_to_write,  # type: ignore[arg-type]
            args,
            prefix="pre-sample-import-",
        )

    result = _run_sample_import(
        device,
        args,
        plan,
        samples,
        keymaps,
        record_plan=record_plan,
        record_writer=record_writer,
    )
    if result.record_written:
        print(
            f"records: {len(record_plan.steps)} written; "
            f"safety backup at {safety.get('dir', '')}"
        )
    print(
        "samples, keymaps and records are written; waveform Enable/From/To and "
        "names remain a panel step."
    )
    print(f"panel worksheet: tg500cli g01-waves {args.image} --panel")


def _cmd_sample_import(device: Bridge | None, args: argparse.Namespace) -> None:
    """Send a source's samples/keymaps, optionally followed by its records."""
    data, image, _image_path = _sample_wave_source(args)
    if args.records:
        _cmd_sample_import_records(device, args, data, image)
    else:
        _cmd_sample_import_waves(device, args, data, image)


def _cmd_sample_send(  # noqa: C901, PLR0912 - backup, wait, upload and verify
    device: Bridge | None, args: argparse.Namespace
) -> None:
    if device is None:
        raise CliError("sample-send needs a unit", code=2)
    if not (args.allow_write and args.yes):
        raise CliError(
            "sample-send overwrites wave RAM; pass --allow-write and --yes", code=2
        )
    client = _sds_client(device, args)
    safety = (
        Path(args.safety)
        if args.safety
        else Path(f"sample-pre-send-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}")
    )
    safety.mkdir(parents=True, exist_ok=True)
    pairs = [
        (filename, sds.parse_file(Path(filename).read_bytes()))
        for filename in args.files
    ]
    if args.confirm:
        print("pressing the panel's +1/YES ...")
        device.send(messages.switch_remote(9, True))
        time.sleep(0.05)
        device.send(messages.switch_remote(9, False))
    if args.wait_request:
        print("waiting for the unit's Sample Receive request ...")
        requested = client.wait_request(args.timeout)
        print(f"unit requested sample {requested:03d}")
        pairs = [pair for pair in pairs if pair[1].header.number == requested]
        if not pairs:
            raise CliError(
                f"no file holds sample {requested:03d}; nothing sent", code=2
            )
    for filename, sample in pairs:
        number = sample.header.number
        print(f"{filename}: sample {number:03d}, {sample.header.frames} words")
        if not args.wait_request:
            # A probe cancels the unit's Sample Receive session, so it is
            # only safe before the receive request has been answered.
            try:
                old_header = client.probe(number)
                if old_header is not None and old_header.frames:
                    old = client.download(old_header.number)
                    old_path = safety / f"sample{old.header.number:02d}.syx"
                    old_path.write_bytes(sds.build_file(old))
                    print(f"  saved previous sample to {old_path}")
            except sds.SdsError as exc:
                print(
                    f"  warning: could not back up the old sample: {exc}",
                    file=sys.stderr,
                )
        try:
            client.upload(sample)
        except sds.SdsError as exc:
            raise CliError(
                f"{filename}: {exc}; is the unit in Wave Edit > Sample Dump > Receive?",
                code=1,
            ) from exc
        if not args.no_verify:
            header = client.probe(number)
            if header is None:
                raise CliError(
                    f"{filename}: the unit did not dump the sample back", code=1
                )
            got = client.download(header.number)
            if not got.matches(sample):
                raise CliError(
                    f"{filename}: read-back differs from the sent sample", code=1
                )
            print(f"  verified sample {number:03d} by dumping it back")
    print(f"sample send complete; previous content in {safety}")


def _cmd_g01_info(_device: Bridge | None, args: argparse.Namespace) -> None:
    image = g01.read(args.file)
    payload = {
        "signature": image.signature,
        "size": image.size,
        "banks": {
            key: {
                "kind": g01.BANK_KINDS.get(key, ""),
                "count": len(records),
                "named": sum(1 for record in records if record.name),
                "names": [record.name for record in records],
            }
            for key, records in image.banks.items()
        },
    }
    if getattr(args, "json", False):
        import json

        print(json.dumps(payload, indent=2))
        return
    print(f"{args.file}: {image.signature}, {image.size} bytes")
    if image.is_wave_container:
        print("wave/sample container; decoding is not implemented yet")
        return
    if image.is_sequence_container:
        print("song/sequence container; out of scope")
        return
    for key, records in image.banks.items():
        named = [record.name for record in records if record.name]
        names = ", ".join(named[:6])
        more = " ..." if len(named) > 6 else ""
        kind = g01.BANK_KINDS.get(key, "")
        print(
            f"{key:7s} {kind:12s} {len(records):3d} rec "
            f"{len(named):3d} named  {names}{more}"
        )


def _cmd_g01_waves(_device: Bridge | None, args: argparse.Namespace) -> None:
    image = wvall.parse(Path(args.file).read_bytes())
    if getattr(args, "json", False):
        import json

        payload = {
            "offset": image.offset,
            "used_samples": image.used_sample_count,
            "waveforms": [
                {
                    "index": wave.index,
                    "name": wave.name,
                    "samples": [
                        {
                            "index": sample.index,
                            "org": sample.original_key,
                            "org_name": wvall.note_name(sample.original_key),
                            "low": sample.low_key,
                            "low_name": wvall.note_name(sample.low_key),
                            "high": sample.high_key,
                            "high_name": wvall.note_name(sample.high_key),
                            "timing_valid": sample.timing_valid,
                            "base": sample.base,
                            "loop_start": sample.loop_start,
                            "loop_end": sample.loop_end,
                            "frames": sample.frames,
                        }
                        for sample in wave.samples
                    ],
                }
                for wave in image.waveforms
            ],
        }
        print(json.dumps(payload, indent=2))
        return
    print(
        f"{args.file}: SY85WVALL at 0x{image.offset:x}, "
        f"{len(image.waveforms)} waveform(s), {image.used_sample_count} sample(s)"
    )
    if getattr(args, "panel", False):
        print("Wave Edit worksheet (WAVE ASSIGN first, then SAMPLE EDIT > KEY MAP):")
        for wave in image.waveforms:
            first, last = wave.sample_range
            print(
                f'W{wave.index:02d} "{wave.name}": '
                f"assign samples {first:02d}-{last:02d}"
            )
            for sample in wave.samples:
                print(
                    f"  S{sample.index:02d}: "
                    f"Org {wvall.note_name(sample.original_key)} "
                    f"({sample.original_key}), "
                    f"Low {wvall.note_name(sample.low_key)} "
                    f"({sample.low_key}), "
                    f"High {wvall.note_name(sample.high_key)} "
                    f"({sample.high_key})"
                )
        return
    for wave in image.waveforms:
        first, last = wave.sample_range
        print(f"W{wave.index:02d} {wave.name:<8} samples {first:02d}-{last:02d}")
        for sample in wave.samples:
            timing = (
                f" loop {sample.loop_start}..{sample.loop_end} frames {sample.frames}"
                if sample.timing_valid
                else ""
            )
            print(
                f"  s{sample.index:02d} "
                f"org {wvall.note_name(sample.original_key):<4} "
                f"({sample.original_key:3d}) "
                f"low {wvall.note_name(sample.low_key):<4} "
                f"({sample.low_key:3d}) "
                f"high {wvall.note_name(sample.high_key):<4} "
                f"({sample.high_key:3d}){timing}"
            )


def _cmd_g01_keymap_send(  # noqa: C901 - dry-run, send and verify paths
    device: Bridge | None, args: argparse.Namespace
) -> None:
    image = wvall.parse(Path(args.file).read_bytes())
    samples = [
        sample
        for wave in image.waveforms
        for sample in wave.samples
        if int(args.first) <= sample.index <= int(args.last)
    ]
    if not samples:
        raise CliError("no samples in the requested range", code=2)
    if not 0 <= int(args.volume) <= 127:
        raise CliError("--volume must be 0..127", code=2)
    payloads = [
        (sample, wvall.keymap_payload(sample, volume=int(args.volume)))
        for sample in samples
    ]
    if getattr(args, "dry_run", False):
        for sample, payload in payloads:
            frame = messages.bulk_dump(
                device.device_number if device is not None else 0,
                "0040SA",
                0,
                sample.index,
                payload,
            )
            print(
                f"{sample.index:02d} org {wvall.note_name(sample.original_key)} "
                f"low {wvall.note_name(sample.low_key)} "
                f"high {wvall.note_name(sample.high_key)}  {frame.hex(' ')}"
            )
        return
    if device is None:
        raise CliError("g01-keymap-send needs a unit", code=2)
    if not (args.allow_write and args.yes):
        raise CliError(
            "g01-keymap-send writes sample keymaps; pass --allow-write and --yes",
            code=2,
        )
    device.timeout = float(args.timeout)
    _require_sds_writable(device)
    print(f"sending {len(payloads)} sample keymap(s) ...")
    for sample, payload in payloads:
        device.send(
            messages.bulk_dump(device.device_number, "0040SA", 0, sample.index, payload)
        )
    if getattr(args, "no_verify", False):
        print("sent; dump-back verification skipped")
        return
    failures: list[str] = []
    for sample, payload in payloads:
        try:
            frame = device.read_bulk_frame("0040SA", 0, sample.index)
        except DeviceError as exc:
            failures.append(f"sample {sample.index:02d}: {exc}")
            continue
        got = wvall.parse_keymap_payload(frame[32:56])
        want = wvall.parse_keymap_payload(payload)
        if not got.matches(want):
            failures.append(f"sample {sample.index:02d}: read back {got}, sent {want}")
    if failures:
        raise CliError("; ".join(failures), code=1)
    print(f"verified {len(payloads)} sample keymap(s) by dumping them back")
    print(
        "note: the TG500 ignores the SY99-style 0040WV waveform bulk; "
        "assign waveform names and From/To on the panel with "
        f"'tg500cli g01-waves {args.file} --panel'"
    )


def _cmd_g01_convert(_device: Bridge | None, args: argparse.Namespace) -> None:
    image = g01.read(args.file)
    if image.is_wave_container:
        raise CliError("wave/sample .G01 containers are not converted yet", code=2)
    if image.is_sequence_container:
        raise CliError("song/sequence .G01 containers are out of scope", code=2)
    if not image.banks:
        raise CliError("no convertible banks found in the .G01", code=2)
    destination = Path(args.out)
    destination.mkdir(parents=True, exist_ok=True)
    stem = Path(args.file).stem
    written = 0
    for key in ("perf1", "perf2"):
        records = image.banks.get(key)
        if not records:
            continue
        number = int(key[-1])
        frames = [
            messages.bulk_dump(
                0,
                dumps.FMT_PERF,
                0,
                record.index,
                g01.performance_payload(record),
            )
            for record in records
        ]
        output = destination / f"{stem}_PFM{number}.syx"
        output.write_bytes(b"".join(frames))
        written += 1
        print(f"wrote {len(frames)} performance(s) to {output}")
    for key in ("voice1", "voice2", "voice3", "voice4"):
        records = image.banks.get(key)
        if not records:
            continue
        number = int(key[-1])
        mt = 0 if number % 2 == 1 else 3
        # Record 63 of a voice bank is the drum kit, whose mapping differs.
        frames = [
            messages.bulk_dump(
                0,
                dumps.FMT_VOICE,
                mt,
                record.index,
                g01.voice_payload(record),
            )
            for record in records[:63]
        ]
        output = destination / f"{stem}_VCE{number}.syx"
        output.write_bytes(b"".join(frames))
        written += 1
        print(f"wrote {len(frames)} voice(s) to {output} (mt={mt})")
    if not written:
        raise CliError("no convertible banks found", code=2)
    print("note: PFM2 uses program numbers 000-063 too; load it as bank 2")
    print("note: VCE3/VCE4 target Int1/Int2 too; load one pair at a time")


def _cmd_panel_assign(device: Bridge | None, args: argparse.Namespace) -> None:
    """Drive the proven Wave Edit assignment sequence for selected waveforms."""
    image = wvall.parse(Path(args.file).read_bytes())
    selection = None if not args.waveform else list(dict.fromkeys(args.waveform))
    try:
        assignments = panelseq.waveform_assignments(
            image, selection, base=int(args.waveform_offset)
        )
    except panelseq.PanelSequenceError as exc:
        raise CliError(str(exc), code=2) from exc
    if not assignments:
        raise CliError("no waveforms to assign", code=2)
    offset = int(getattr(args, "waveform_offset", 0))
    for position, (_number, name, first, last, extra, _steps) in enumerate(assignments):
        target = offset + position
        group = "all" if extra else f"{first:02d}-{last:02d}"
        print(
            f"W{target:02d} {name:<8} samples {first:02d}-{last:02d} "
            f"(To +{extra}, group {group})"
        )
    if args.dry_run:
        for position, (_number, _name, _first, _last, _extra, steps) in enumerate(
            assignments
        ):
            print(f"W{offset + position:02d}: {' '.join(steps)}")
        start = (
            "W00 Assign (first block)" if offset == 0 else f"W{offset - 1:02d} Assign"
        )
        print(f"dry run: start on {start}; no switch was sent")
        return
    if device is None:
        raise CliError("panel-assign needs a unit", code=2)
    if not (args.allow_write and args.yes):
        raise CliError(
            "panel-assign changes the waveform table; pass --allow-write and --yes",
            code=2,
        )
    start = "W00 Assign (first block)" if offset == 0 else f"W{offset - 1:02d} Assign"
    print(f"starting the blind assignment sequence; put the unit on {start}")
    tapper = panelseq.PanelTapper(
        device,
        press=float(args.press),
        release=float(args.release),
        settle=float(args.settle),
    )
    for position, (_number, _name, _first, _last, _extra, steps) in enumerate(
        assignments
    ):
        print(f"assigning W{offset + position:02d} ...", flush=True)
        tapper.run(steps)
    print(
        "sequence sent; there is no waveform-table readback, so verify the "
        "panel with g01-waves FILE --panel"
    )


def _cmd_switch(device: Bridge | None, args: argparse.Namespace) -> None:
    if args.list:
        rows = [
            [str(number), name, label]
            for number, (name, label) in enumerate(
                zip(_SWITCHES, _SWITCH_LABELS, strict=True)
            )
        ]
        print(render.table(["#", "switch", "label"], rows))
        return
    if args.switch is None:
        raise CliError("name a switch or pass --list", code=2)
    number = _switch_number(args.switch)
    if device is None:  # pragma: no cover - _is_offline only skips --list
        raise CliError("switch needs a unit", code=1)
    device.send(messages.switch_remote(number, not args.off))
    verb = "released" if args.off else "pressed"
    print(f"{verb} {_SWITCHES[number]} ({_SWITCH_LABELS[number]})")


# --- connection --------------------------------------------------------------


def _connect(args: argparse.Namespace) -> Bridge:
    profile = _profile(args)
    port = args.port or config.port(args.config)
    if not port:
        raise CliError("no MIDI port: pass --port or set 'port' in config.toml", code=2)
    device_number = (
        config.device_number(args.config)
        if args.device_number is None
        else args.device_number
    )
    if not 0 <= device_number <= 15:
        raise CliError("--device-number is 0-15", code=2)
    transport = RtMidiTransport(port)
    device = Bridge(profile, transport, device_number=device_number)
    device.bulk_gap = DEFAULT_BULK_GAP
    return device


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
    "select": _cmd_select,
    "params": _cmd_params,
    "set": _cmd_set,
    "drum": _cmd_drum,
    "set-drum": _cmd_set_drum,
    "multi": _cmd_multi,
    "set-multi": _cmd_set_multi,
    "perf": _cmd_perf,
    "set-perf": _cmd_set_perf,
    "setup": _cmd_setup,
    "set-setup": _cmd_set_setup,
    "init": _cmd_init,
    "import": _cmd_import,
    "export": _cmd_export,
    "send": _cmd_send,
    "store": _cmd_store,
    "db-import": _cmd_db_import,
    "db-list": _cmd_db_list,
    "db-fav": _cmd_db_fav,
    "sample-info": _cmd_sample_info,
    "sample-backup": _cmd_sample_backup,
    "sample-send": _cmd_sample_send,
    "sample-bank-send": _cmd_sample_bank_send,
    "sample-import": _cmd_sample_import,
    "panel-assign": _cmd_panel_assign,
    "g01-info": _cmd_g01_info,
    "g01-waves": _cmd_g01_waves,
    "g01-keymap-send": _cmd_g01_keymap_send,
    "g01-convert": _cmd_g01_convert,
    "db-rate": _cmd_db_rate,
    "db-tag": _cmd_db_tag,
    "db-note": _cmd_db_note,
    "db-dedupe": _cmd_db_dedupe,
    "db-reindex": _cmd_db_reindex,
    "db-capture": _cmd_db_capture,
    "db-send": _cmd_db_send,
    "library-assets": _cmd_library_assets,
    "fx": _cmd_fx,
    "set-fx": _cmd_set_fx,
    "pctable": _cmd_pctable,
    "set-pctable": _cmd_set_pctable,
    "switch": _cmd_switch,
    "protect": _cmd_protect,
}

#: Commands that read local data and must not connect at all.
_OFFLINE = {"ports", "banks", "list", "find", "library-assets"}

#: Commands that change the unit and need both gate flags before connecting.
_WRITE_COMMANDS = {
    "restore",
    "set",
    "set-drum",
    "set-multi",
    "set-perf",
    "set-setup",
    "init",
    "import",
    "send",
    "store",
    "db-capture",
    "db-send",
    "g01-keymap-send",
    "sample-import",
    "panel-assign",
    "set-fx",
    "set-pctable",
}

#: Commands that change what plays but not stored memory; they need ``--yes``.
_CONFIRM_COMMANDS = {"select", "switch"}


def _is_offline(args: argparse.Namespace) -> bool:
    offline = False
    keymap_dry_run = args.command == "g01-keymap-send" and getattr(
        args, "dry_run", False
    )
    if (args.command == "import" and getattr(args, "to", None) is None) or (
        args.command == "sample-import"
        and getattr(args, "plan", False)
        and getattr(args, "records", None) is None
    ):
        offline = True
    elif args.command == "export":
        offline = (
            getattr(args, "bank", None) is None and getattr(args, "db", None) is None
        )
    elif (
        (args.command == "panel-assign" and args.dry_run)
        or keymap_dry_run
        or args.command
        in {
            "db-import",
            "db-list",
            "db-fav",
            "g01-info",
            "g01-waves",
            "g01-convert",
            "db-rate",
            "db-tag",
            "db-note",
            "db-dedupe",
            "db-reindex",
            "syx",
        }
    ):
        offline = True
    elif args.command == "backup":
        offline = args.backup_command == "list"
    elif args.command == "fx":
        offline = args.fx_command in (None, "types", "type")
    elif args.command == "switch":
        offline = args.list
    else:
        offline = args.command in _OFFLINE
    return offline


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


def _add_voice_drum_parsers(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser("select", help="select a program ON THE UNIT (needs --yes)")
    sp.add_argument("bank")
    sp.add_argument("slot", type=int)

    sp = sub.add_parser("params", help="show a stored voice's parameters")
    sp.add_argument("bank")
    sp.add_argument("slot", type=int)
    sp.add_argument("--param", default=None, metavar="KEY", help="one key or number")

    sp = sub.add_parser("set", help="set one stored voice parameter (needs a backup)")
    sp.add_argument("bank")
    sp.add_argument("slot", type=int)
    sp.add_argument("param", metavar="KEY")
    sp.add_argument("value", type=int)
    sp.add_argument(
        "--safety",
        default=None,
        metavar="DIR",
        help="where to put the pre-edit safety backup",
    )

    sp = sub.add_parser(
        "init", help="initialise a stored record from documented initial values"
    )
    sp.add_argument("bank")
    sp.add_argument("slot", type=int)
    sp.add_argument(
        "--key", type=int, default=None, help="drum key 36-84 (drum banks only)"
    )
    sp.add_argument(
        "--kit",
        default=None,
        help="drum initial kit: kit, zones, gmidi, efect (drum banks only)",
    )
    sp.add_argument(
        "--safety",
        default=None,
        metavar="DIR",
        help="where to put the pre-edit safety backup",
    )

    sp = sub.add_parser("drum", help="show the stored drum voice's parameters")
    sp.add_argument("bank")
    sp.add_argument("--key", type=int, default=None, help="drum key 36-84")
    sp.add_argument("--param", default=None, metavar="KEY", help="one key or number")

    sp = sub.add_parser(
        "set-drum", help="set one stored drum parameter (needs a backup)"
    )
    sp.add_argument("bank")
    sp.add_argument("key", type=int)
    sp.add_argument("param", metavar="KEY")
    sp.add_argument("value", type=int)
    sp.add_argument(
        "--safety",
        default=None,
        metavar="DIR",
        help="where to put the pre-edit safety backup",
    )


def _add_group_parsers(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser("multi", help="show one stored multi's parameters")
    sp.add_argument("bank")
    sp.add_argument("slot", type=int)
    sp.add_argument(
        "--part", type=int, default=None, help="part 1-16 (default: the common block)"
    )
    sp.add_argument("--param", default=None, metavar="KEY", help="one key or number")

    sp = sub.add_parser(
        "set-multi", help="set one stored multi parameter (needs a backup)"
    )
    sp.add_argument("bank")
    sp.add_argument("slot", type=int)
    sp.add_argument(
        "--part", type=int, default=None, help="part 1-16 (default: the common block)"
    )
    sp.add_argument("param", metavar="KEY")
    sp.add_argument("value", type=int)
    sp.add_argument(
        "--safety",
        default=None,
        metavar="DIR",
        help="where to put the pre-edit safety backup",
    )

    sp = sub.add_parser("perf", help="show one stored performance's parameters")
    sp.add_argument("bank")
    sp.add_argument("slot", type=int)
    sp.add_argument(
        "--layer", type=int, default=None, help="layer 1-4 (default: the common block)"
    )
    sp.add_argument("--param", default=None, metavar="KEY", help="one key or number")

    sp = sub.add_parser(
        "set-perf", help="set one stored performance parameter (needs a backup)"
    )
    sp.add_argument("bank")
    sp.add_argument("slot", type=int)
    sp.add_argument(
        "--layer", type=int, default=None, help="layer 1-4 (default: the common block)"
    )
    sp.add_argument("param", metavar="KEY")
    sp.add_argument("value", type=int)
    sp.add_argument(
        "--safety",
        default=None,
        metavar="DIR",
        help="where to put the pre-edit safety backup",
    )

    sp = sub.add_parser("setup", help="show the stored setup's parameters")
    sp.add_argument("bank")
    sp.add_argument("--param", default=None, metavar="KEY", help="one key or number")

    sp = sub.add_parser(
        "set-setup", help="set one stored setup parameter (needs a backup)"
    )
    sp.add_argument("bank")
    sp.add_argument("param", metavar="KEY")
    sp.add_argument("value", type=int)
    sp.add_argument(
        "--safety",
        default=None,
        metavar="DIR",
        help="where to put the pre-edit safety backup",
    )


def _add_fx_parsers(sub: argparse._SubParsersAction) -> None:
    sp = sub.add_parser("fx", help="effect types, or one record's effect block")
    fsub = sp.add_subparsers(dest="fx_command")
    fsub.add_parser("types", help="list every effect type (no unit needed)")
    tp = fsub.add_parser("type", help="show one effect type's printed parameters")
    tp.add_argument("number", type=int)
    for name in ("stored", "edit"):
        fp = fsub.add_parser(name, help=f"show the {name} effect block")
        if name == "stored":
            fp.add_argument("bank")
            fp.add_argument("slot", type=int)
        else:
            fp.add_argument(
                "format",
                nargs="?",
                default="voice",
                choices=tuple(_FX_FORMATS),
                help="edit-buffer format (default: voice)",
            )
        fp.add_argument("--effect", type=int, default=1, choices=(1, 2))
        fp.add_argument("--param", type=int, default=None, help="one logical 1-8")
        fp.add_argument("--map", default=None, metavar="PATH")

    sp = sub.add_parser("set-fx", help="set one measured effect slot (needs a backup)")
    ssub = sp.add_subparsers(dest="set_fx_command", required=True)
    for name in ("stored", "edit"):
        fp = ssub.add_parser(name, help=f"set one {name} effect slot")
        if name == "stored":
            fp.add_argument("bank")
            fp.add_argument("slot", type=int)
        else:
            fp.add_argument(
                "format",
                nargs="?",
                default="voice",
                choices=tuple(_FX_FORMATS),
                help="edit-buffer format (default: voice)",
            )
        fp.add_argument("effect", type=int, choices=(1, 2))
        fp.add_argument("param", type=int, metavar="LOGICAL")
        fp.add_argument("value", type=int, metavar="RAW")
        fp.add_argument("--map", default=None, metavar="PATH")
        fp.add_argument(
            "--safety",
            default=None,
            metavar="DIR",
            help="where to put the pre-edit safety backup",
        )

    sp = sub.add_parser("pctable", help="show the program-change table")
    sp.add_argument("--bank", default="setup", help="bank id (default: setup)")
    sp.add_argument("--program", type=int, default=None, help="one program 0-127")

    sp = sub.add_parser("set-pctable", help="set one PC-table entry (needs a backup)")
    sp.add_argument("program", type=int)
    sp.add_argument("bank_value", type=int, metavar="BANK")
    sp.add_argument("source_program", type=int, metavar="PROGRAM")
    sp.add_argument(
        "--safety",
        default=None,
        metavar="DIR",
        help="where to put the pre-edit safety backup",
    )

    sp = sub.add_parser("switch", help="press or release a panel switch")
    sp.add_argument("switch", nargs="?", default=None)
    sp.add_argument("--off", action="store_true", help="release instead of press")
    sp.add_argument("--list", action="store_true", help="list the switches (no unit)")

    sp = sub.add_parser("protect", help="read or change bulk protect")
    psub = sp.add_subparsers(dest="protect_command", required=True)
    psub.add_parser("status", help="show the unit's bulk-protect state")
    psub.add_parser("off", help="turn bulk protect off (needs --yes)")
    psub.add_parser("on", help="turn bulk protect on (needs --yes)")


def _add_edit_parsers(sub: argparse._SubParsersAction) -> None:
    _add_voice_drum_parsers(sub)
    _add_group_parsers(sub)
    _add_fx_parsers(sub)


def build_parser() -> argparse.ArgumentParser:  # noqa: PLR0915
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

    parser.add_argument("--render", choices=("table", "json"), default="table")
    parser.add_argument("--spec", action="store_true")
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
    sp.add_argument(
        "--only-changed",
        action="store_true",
        help="restore only the slots listed in the backup's changed.json",
    )
    sp = sub.add_parser("import", help="preview or import a file")
    sp.add_argument("file")
    sp.add_argument("--to", default=None, metavar="BANK", help="import into this bank")
    sp.add_argument(
        "--source-bank",
        default=None,
        metavar="BANK",
        help="the .G01 bank to import, or the source bank for --select",
    )
    sp.add_argument(
        "--select",
        default=None,
        metavar="N[,N...]",
        help="source slots to import (needs --source-bank)",
    )
    sp.add_argument(
        "--append",
        action="store_true",
        help="place records in free destination slots instead of fixed slots",
    )
    sp.add_argument(
        "--plan",
        action="store_true",
        help="show the resolved plan and stop before the safety backup/write",
    )
    sp.add_argument(
        "--safety",
        default=None,
        metavar="DIR",
        help="where to put the pre-import safety backup",
    )

    sp = sub.add_parser("export", help="write a .syx stream")
    sp.add_argument("output")
    sp.add_argument("bank", nargs="?", default=None, help="source bank")
    sp.add_argument("slot", nargs="?", type=int, default=None, help="source slot")
    sp.add_argument("--db", default=None, metavar="PATH", help="source library")
    sp.add_argument("--force", action="store_true", help="overwrite the output file")

    sp = sub.add_parser("send", help="send a validated file to the unit")
    sp.add_argument("file")
    sp.add_argument(
        "--safety",
        default=None,
        metavar="DIR",
        help="where to put the pre-send safety backup",
    )

    sp = sub.add_parser("store", help="store the edit buffer into a slot")
    sp.add_argument("bank")
    sp.add_argument("slot", type=int)
    sp.add_argument(
        "--safety",
        default=None,
        metavar="DIR",
        help="where to put the pre-store safety backup",
    )

    sp = sub.add_parser(
        "db-import",
        help="import records into a sysex library from a file, "
        "directory or archive",
    )
    sp.add_argument(
        "file",
        metavar="FILE",
        help="a sysex file, a directory, or a supported archive",
    )
    sp.add_argument("--db", default=None, metavar="PATH", help="library path")
    sp.add_argument(
        "--no-recursive",
        action="store_true",
        help="do not descend into subdirectories of a directory source",
    )
    sp.add_argument(
        "--keep-fx-variants",
        action="store_true",
        help="also import records that match an existing one except for their "
        "effect settings (by default such a record is skipped as a duplicate)",
    )
    sp.add_argument(
        "--no-samples",
        action="store_true",
        help="do not capture sample assets for the imported records",
    )
    sp.add_argument(
        "--period-ns",
        type=int,
        default=None,
        metavar="N",
        help="override the 44.1 kHz embedded base period (SDS headers still win)",
    )
    sp.add_argument(
        "--samples",
        default=None,
        metavar="DIR",
        help="directory of captured sampleNN.syx files",
    )

    sp = sub.add_parser("db-list", help="list library records")
    sp.add_argument("--db", default=None, metavar="PATH", help="library path")
    sp.add_argument("--kind", default=None, help="filter by kind")
    sp.add_argument("--search", default=None, help="search name")
    sp.add_argument("--favourites", action="store_true", help="only favourites")
    sp.add_argument("--rating", type=int, default=None, help="exact rating")
    sp.add_argument("--rating-at-least", type=int, default=None, help="minimum rating")
    sp.add_argument("--order", default="id", help="sort order")
    sp.add_argument("--inactive", action="store_true", help="include inactive")

    sp = sub.add_parser("db-fav", help="toggle a library record's favourite flag")
    sp.add_argument("id", type=int)
    sp.add_argument("--db", default=None, metavar="PATH", help="library path")

    sp = sub.add_parser("db-rate", help="rate a library record")
    sp.add_argument("id", type=int)
    sp.add_argument("stars", type=int)
    sp.add_argument("--db", default=None, metavar="PATH", help="library path")

    sp = sub.add_parser("db-tag", help="tag a library record")
    sp.add_argument("id", type=int)
    sp.add_argument("tags")
    sp.add_argument("--db", default=None, metavar="PATH", help="library path")

    sp = sub.add_parser("db-note", help="note a library record")
    sp.add_argument("id", type=int)
    sp.add_argument("note")
    sp.add_argument("--db", default=None, metavar="PATH", help="library path")

    sp = sub.add_parser(
        "library-assets", help="inspect or capture a library's sample assets"
    )
    assets = sp.add_subparsers(dest="assets_command", required=True)

    ap = assets.add_parser("capture", help="capture a file's samples and link rows")
    ap.add_argument("file")
    ap.add_argument("--db", default=None, metavar="PATH", help="library path")
    ap.add_argument(
        "--period-ns",
        type=int,
        default=None,
        metavar="N",
        help="override the 44.1 kHz embedded base period (SDS headers still win)",
    )
    ap.add_argument(
        "--samples",
        default=None,
        metavar="DIR",
        help="directory of captured sampleNN.syx files",
    )

    ap = assets.add_parser("stats", help="summarize the sample asset sidecar")
    ap.add_argument("--db", default=None, metavar="PATH", help="library path")

    ap = assets.add_parser("sets", help="list captured wave sets")
    ap.add_argument("--db", default=None, metavar="PATH", help="library path")

    ap = assets.add_parser("backup", help="copy the library and its sidecar files")
    ap.add_argument("dir")
    ap.add_argument("--db", default=None, metavar="PATH", help="library path")
    ap.add_argument(
        "--force", action="store_true", help="copy into a non-empty directory"
    )

    ap = assets.add_parser("link", help="alias of capture: link rows to assets")
    ap.add_argument("file")
    ap.add_argument("--db", default=None, metavar="PATH", help="library path")
    ap.add_argument(
        "--period-ns",
        type=int,
        default=None,
        metavar="N",
        help="override the 44.1 kHz embedded base period (SDS headers still win)",
    )

    sp = sub.add_parser("sample-info", help="probe the unit's SDS sample slots")
    sp.add_argument("--first", type=int, default=0)
    sp.add_argument("--last", type=int, default=63)
    sp.add_argument("--timeout", type=float, default=1.0)
    sp.add_argument("--json", action="store_true")

    sp = sub.add_parser("sample-backup", help="dump every occupied SDS sample")
    sp.add_argument("dir")
    sp.add_argument("--first", type=int, default=0)
    sp.add_argument("--last", type=int, default=63)
    sp.add_argument("--timeout", type=float, default=2.0)
    sp.add_argument("--force", action="store_true")

    sp = sub.add_parser(
        "sample-bank-send", help="send a directory of SDS samples in number order"
    )
    sp.add_argument("dir")
    sp.add_argument("--gap", type=float, default=0.05)
    sp.add_argument("--settle", type=float, default=0.5)
    sp.add_argument("--initial-settle", type=float, default=1.0)
    sp.add_argument("--verify-delay", type=float, default=2.0)
    sp.add_argument("--first", type=int, default=0)
    sp.add_argument("--last", type=int, default=99)
    sp.add_argument("--no-verify", action="store_true")

    sp = sub.add_parser(
        "sample-import",
        help="send selected WVALL waveforms/keymaps; --records also imports records",
    )
    sp.add_argument("image", help="path to the .G01 or SY85WVALL image")
    sp.add_argument(
        "--wave-disk2",
        default=None,
        metavar="FILE",
        help="wave-data Disk2 of a 1 MB two-disk set (auto-detected beside Disk1)",
    )
    sp.add_argument(
        "--waveform",
        type=int,
        action="append",
        default=None,
        metavar="N",
        help="source waveform number to send (repeatable; default all)",
    )
    sp.add_argument(
        "--waveform-offset",
        type=int,
        default=0,
        metavar="N",
        help="place the referenced waveforms in a dense block starting at N",
    )
    sp.add_argument(
        "--samples",
        default=None,
        metavar="DIR",
        help="directory of captured sampleNN.syx files (default: convert the image)",
    )
    sp.add_argument(
        "--period-ns",
        type=int,
        default=None,
        metavar="N",
        help="SDS sample period for converting image PCM; required without --samples",
    )
    sp.add_argument(
        "--volume",
        type=int,
        default=0,
        help="keymap wire attenuation 0..127 (0 = full volume; default 0)",
    )
    sp.add_argument(
        "--backup",
        default=None,
        metavar="DIR",
        help="destination for the executor's backup marker (default: timestamped)",
    )
    sp.add_argument("--gap", type=float, default=0.05)
    sp.add_argument("--timeout", type=float, default=2.0)
    sp.add_argument(
        "--sample-verify",
        choices=("full", "headers", "off"),
        default="full",
        help="full dump-back, header/range check only, or skip sample checks",
    )
    sp.add_argument(
        "--records",
        default=None,
        metavar="FILE",
        help="also import records from FILE after the sample/keymap phases",
    )
    sp.add_argument(
        "--to",
        default=None,
        metavar="BANK",
        help="record target bank (required with --records)",
    )
    sp.add_argument(
        "--source-bank",
        default=None,
        metavar="BANK",
        help="record source bank inside --records",
    )
    sp.add_argument(
        "--select",
        default=None,
        metavar="N,...",
        help="record source slots inside --records (needs --source-bank)",
    )
    sp.add_argument(
        "--append",
        action="store_true",
        help="append --records to free slots instead of keeping slot numbers",
    )
    sp.add_argument(
        "--allow-missing-samples",
        action="store_true",
        help="write records even when a user waveform is not in the sample plan",
    )
    sp.add_argument(
        "--safety",
        default=None,
        metavar="DIR",
        help="where to put the record phase's pre-write safety backup",
    )
    sp.add_argument(
        "--plan",
        action="store_true",
        help="print the plan and exit without opening the unit",
    )

    sp = sub.add_parser("sample-send", help="send SDS samples to wave RAM")
    sp.add_argument("files", nargs="+")
    sp.add_argument("--safety", default=None, metavar="DIR")
    sp.add_argument("--timeout", type=float, default=2.0)
    sp.add_argument("--no-verify", action="store_true")
    sp.add_argument(
        "--wait-request",
        action="store_true",
        help="wait for the unit's Sample Receive dump request first",
    )
    sp.add_argument(
        "--confirm",
        action="store_true",
        help="press the panel's +1/YES before waiting (Sample Receive Sure?)",
    )

    sp = sub.add_parser(
        "g01-info",
        help="inspect an SY85 .G01 (SY85ALL/SY85WVAL) container",
    )
    sp.add_argument("file", help="path to the .G01 file")
    sp.add_argument("--json", action="store_true", help="machine-readable output")

    sp = sub.add_parser(
        "g01-waves",
        help="decode the SY85WVALL waveform/keymap directory",
    )
    sp.add_argument("file", help="path to the .G01 or SY85WVALL image")
    sp.add_argument("--json", action="store_true", help="machine-readable output")
    sp.add_argument(
        "--panel",
        action="store_true",
        help="print the exact Wave Edit panel worksheet",
    )

    sp = sub.add_parser(
        "panel-assign",
        help="drive the proven Wave Edit Enable/From/To switch sequence",
    )
    sp.add_argument("file", help="path to the .G01 or SY85WVALL image")
    sp.add_argument(
        "--waveform",
        type=int,
        action="append",
        default=None,
        metavar="N",
        help="source waveform number to assign (repeatable; default all)",
    )
    sp.add_argument(
        "--waveform-offset",
        type=int,
        default=0,
        metavar="N",
        help="place the referenced waveforms in a dense block starting at N",
    )
    sp.add_argument(
        "--dry-run", action="store_true", help="print the taps without sending"
    )
    sp.add_argument("--press", type=float, default=0.06)
    sp.add_argument("--release", type=float, default=0.12)
    sp.add_argument("--settle", type=float, default=0.3)

    sp = sub.add_parser(
        "g01-keymap-send",
        help="send SY85WVALL per-sample keymaps to the TG500",
    )
    sp.add_argument("file", help="path to the .G01 or SY85WVALL image")
    sp.add_argument(
        "--dry-run", action="store_true", help="print the frames without sending"
    )
    sp.add_argument("--first", type=int, default=0, metavar="N")
    sp.add_argument("--last", type=int, default=63, metavar="N")
    sp.add_argument(
        "--volume",
        type=int,
        default=0,
        help="wire attenuation 0..127 (0 = full volume, 127 = silence)",
    )
    sp.add_argument("--no-verify", action="store_true")
    sp.add_argument("--timeout", type=float, default=2.0)

    sp = sub.add_parser(
        "g01-convert",
        help="convert SY85 .G01 voices/performances to TG500 SysEx",
    )
    sp.add_argument("file", help="path to the .G01 file")
    sp.add_argument(
        "--out",
        default=".",
        metavar="DIR",
        help="output directory (default: current directory)",
    )

    sp = sub.add_parser(
        "db-reindex", help="recompute library digests after a mask change"
    )

    sp = sub.add_parser("db-dedupe", help="deduplicate library records")
    sp.add_argument("--db", default=None, metavar="PATH", help="library path")

    sp = sub.add_parser("db-capture", help="capture a slot into the library")
    sp.add_argument("bank")
    sp.add_argument("slot", type=int)
    sp.add_argument("--db", default=None, metavar="PATH", help="library path")

    sp = sub.add_parser("db-send", help="send a library record to the unit")
    sp.add_argument("id", type=int)
    sp.add_argument("bank")
    sp.add_argument("slot", type=int)
    sp.add_argument("--db", default=None, metavar="PATH", help="library path")
    sp.add_argument("--preview", action="store_true", help="preview only")
    sp.add_argument(
        "--safety",
        default=None,
        metavar="DIR",
        help="where to put the pre-send safety backup",
    )

    _add_edit_parsers(sub)
    return parser


# --- entry point -------------------------------------------------------------


def _protect_hint(device: Bridge) -> str:
    """Name bulk protect when a read-back failure is caused by it.

    With bulk protect on the unit silently ignores bulk dumps, so the
    read-back guard is the only symptom; say what to turn off.
    """
    try:
        record = device.read_record(dumps.FMT_SETUP, 0, 0)
        if _SETUP_BINDINGS.get(record.data, "bulk_protect_switch"):
            return (
                "\nhint: the unit's bulk protect is on, so it ignores dumps;"
                " run 'tg500cli protect off --allow-write --yes' and retry"
            )
    except Exception:  # pragma: no cover - best-effort hint
        pass
    return ""


def main(argv: list[str] | None = None) -> int:  # noqa: PLR0911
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

    if getattr(args, "spec", False):
        import json

        print(json.dumps({"commands": sorted(_COMMANDS)}, sort_keys=True))
        return 0

    handler = _COMMANDS[args.command]
    try:
        if _is_offline(args):
            result = handler(None, args)
            return result if isinstance(result, int) else 0
        # Bulk protect guards every bulk-dump write, so off/on is a write.
        writes = args.command in _WRITE_COMMANDS or (
            args.command == "protect" and args.protect_command in ("off", "on")
        )
        if writes:
            _require_write(args, args.command)
        if args.command in _CONFIRM_COMMANDS and not args.yes:
            raise CliError(
                f"{args.command} changes the unit; pass --yes to confirm", code=2
            )
        device = _connect(args)
        try:
            handler(device, args)
        except ReadBackMismatch as exc:
            print(f"error: {exc}{_protect_hint(device)}", file=sys.stderr)
            return 1
        finally:
            device.transport.close()
        return 0
    except CliError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.code
    except (backup.BackupError, DeviceError, OSError, UndoError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
