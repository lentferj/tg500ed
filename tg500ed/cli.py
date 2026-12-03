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

"""The tg500ed command line (skeleton)."""

from __future__ import annotations

import argparse
import sys

from vinsynlib.cli import add_common_arguments, make_parser, validate_common
from vinsynlib.midi import list_ports, render_ports

__all__ = ["build_parser", "main"]


def build_parser() -> argparse.ArgumentParser:
    parser = make_parser("tg500cli", "tg500ed command line", version="0.1.0")
    add_common_arguments(
        parser,
        port=True,
        allow_write=True,
        yes=True,
        demo=True,
        config=True,
        channel=False,
        scan=False,
        recv_port=False,
        device_channel=False,
        device_id=False,
        exclusive_channel=False,
        timeout=False,
        catalog=False,
        favorites=False,
    )
    parser.add_argument("--device-number", dest="device_number", type=int, default=None)
    parser.add_argument("--profile", choices=["tg500", "sy85"], default="tg500")
    parser.add_argument("--db", default=None)
    parser.add_argument("--json", action="store_true", default=False)
    parser.add_argument("--render", action="store_true", default=False)

    sub = parser.add_subparsers(dest="command")
    sub.add_parser("ports", help="List MIDI ports")

    return parser


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)

    command: str | None = None
    for token in args_list:
        if not token.startswith("-"):
            command = token
            break

    if command is None:
        if "--version" in args_list:
            build_parser().parse_args(args_list)
            return 0
        build_parser().print_help(sys.stderr)
        return 2
    if command != "ports":
        print(
            f"tg500cli: {command}: not implemented in this card",
            file=sys.stderr,
        )
        return 2

    args = build_parser().parse_args(args_list)
    validate_common(args)

    ins, outs = list_ports()
    print(render_ports(ins, outs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
