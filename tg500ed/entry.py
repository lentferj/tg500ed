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

"""Console-script entry points."""

from __future__ import annotations

import sys

MINIMUM = (0, 8, 0)
SOURCE = "vinsynlib[ui]>=0.8.0"


def _release_parts(version: str, width: int) -> tuple[int, ...] | None:
    parts: list[int] = []
    for piece in version.split(".")[:width]:
        digits = ""
        for char in piece:
            if not char.isdigit():
                break
            digits += char
        if not digits:
            return None
        parts.append(int(digits))
    if not parts:
        return None
    return tuple(parts + [0] * (width - len(parts)))


def _diagnose(command: str) -> str | None:
    try:
        import vinsynlib
    except ModuleNotFoundError as exc:
        if exc.name and not exc.name.startswith("vinsynlib"):
            raise
        return _missing(command)
    version = getattr(vinsynlib, "__version__", None)
    if not isinstance(version, str):
        return _missing(command)
    parts = _release_parts(version, len(MINIMUM))
    if parts is None or parts < MINIMUM:
        return _too_old(command, version)
    return None


def _missing(command: str) -> str:
    return (
        f"error: {command} cannot start: the shared library "
        '"vinsynlib" is not installed.\n'
    )


def _too_old(command: str, found: str) -> str:
    wanted = ".".join(str(part) for part in MINIMUM)
    return (
        f"error: {command} needs vinsynlib {wanted} or newer, "
        f"and {found} is installed.\n"
    )


def _run(command: str, target: str) -> int:
    problem = _diagnose(command)
    if problem is not None:
        sys.stderr.write(problem)
        return 1
    from importlib import import_module

    module, _, attribute = target.partition(":")
    entry = getattr(import_module(module), attribute)
    return int(entry() or 0)


def app() -> int:
    return _run("tg500ed", "tg500ed.app:main")


def cli() -> int:
    return _run("tg500cli", "tg500ed.cli:main")
