#!/usr/bin/env python3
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

"""Build tg500ed's name catalog from your own backup or unit.

The output is ``tg500/data/catalog.json``, which is gitignored. The names
belong to Yamaha or to the user's own saved work; this project does not
redistribute them, and the tool never fetches anything.

Two read-only sources:

``--backup DIR`` reads the manifest of a backup made by ``tg500cli backup``.
No ``.syx`` file is reopened -- the manifest already records each slot's
bank, index and decoded name.

``--port SUBSTRING`` reads the internal banks the unit answers directly.
ROM and card banks need a bank select before their edit buffer can be
dumped; that changes the unit's current selection and is left to the live
scan, not done by a catalog generator.

Usage::

    python tools/extract_catalog.py --backup ~/backups/tg500-2026-12-03
    python tools/extract_catalog.py --port "ESI M4U XT MIDI 4"

The tool writes nothing to the unit and opens no port unless ``--port`` is
given. Without a catalog the browser still shows slot numbers.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

# Running a tool directly puts tools/ on sys.path, not the repository root.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tg500 import backup, banks, catalog  # noqa: E402
from tg500.bridge import Bridge, DeviceError, RtMidiTransport  # noqa: E402

#: The generated file, gitignored along with the rest of ``tg500/data``.
DEFAULT_OUTPUT = catalog.DEFAULT_PATH

#: Recorded in the generated document so a stale catalog is recognisable.
NOTE = (
    "Generated locally by tools/extract_catalog.py from the user's own "
    "backup or unit. Not distributed with tg500ed."
)


def build_parser() -> argparse.ArgumentParser:
    """The command line: exactly one name source, and where to write."""
    parser = argparse.ArgumentParser(
        description="Build tg500ed's name catalog from a backup or the unit.",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--backup",
        metavar="DIR",
        help="read a tg500ed backup directory's manifest",
    )
    source.add_argument(
        "--port",
        metavar="SUBSTRING",
        help="read the unit on the first MIDI port matching this name",
    )
    parser.add_argument(
        "--profile",
        choices=("tg500", "sy85"),
        default="tg500",
        help="instrument profile for a unit read (default: tg500)",
    )
    parser.add_argument(
        "--device-number",
        type=int,
        default=15,
        help="MIDI device number for a unit read, 0..15 (default: 15)",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=DEFAULT_OUTPUT,
        help=f"where to write the catalog (default: {DEFAULT_OUTPUT})",
    )
    return parser


def from_port(
    port: str,
    profile: banks.Profile,
    device_number: int = 15,
) -> catalog.Catalog:
    """Read the internal banks from the unit on ``port``, then close it."""
    transport = RtMidiTransport(port)
    try:
        device = Bridge(profile, transport, device_number=device_number)
        return catalog.from_device(
            device,
            profile=profile,
            source=f"unit {port} ({profile.name})",
        )
    finally:
        transport.close()


def main(argv: list[str] | None = None) -> int:
    """Run the extractor; return 0 on success, 1 on a read or write error."""
    args = build_parser().parse_args(argv)
    profile = banks.SY85 if args.profile == "sy85" else banks.TG500
    try:
        if args.backup is not None:
            result = catalog.from_backup(args.backup, profile=profile)
        else:
            result = from_port(args.port, profile, args.device_number)
    except (backup.ManifestError, DeviceError, catalog.CatalogError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if not result:
        print(
            "error: no names found; the browser still works without a "
            "catalog, showing slot numbers only.",
            file=sys.stderr,
        )
        return 1

    try:
        catalog.dump(
            result,
            args.output,
            source=result.source,
            generated=date.today().isoformat(),
            note=NOTE,
        )
    except OSError as exc:
        print(f"error: cannot write {args.output}: {exc}", file=sys.stderr)
        return 1

    print(f"wrote {args.output}: {len(result)} name(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
