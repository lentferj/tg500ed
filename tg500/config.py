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

"""The local settings cache for tg500ed: port and device number."""

from __future__ import annotations

from vinsynlib.config import DEFAULT_PATH, Settings, bind

__all__ = ["DEFAULT_PATH", "Settings", "device_number", "port", "settings"]

_settings = bind("tg500ed", DEFAULT_PATH)


def settings() -> Settings:
    """The module's own :class:`Settings` object."""
    return _settings


def port(path: str | None = None) -> str:
    """The configured port name, or ``""`` when none is remembered."""
    value = _settings.read(path)[0].get("port")
    return value if isinstance(value, str) else ""


def device_number(path: str | None = None) -> int:
    """The configured device number, defaulting to 15."""
    value = _settings.read(path)[0].get("device_number")
    if isinstance(value, bool) or not isinstance(value, int):
        return 15
    if not 0 <= value <= 15:
        return 15
    return value


def load_channel(path: str | None = None) -> int | None:
    """The persisted MIDI channel, zero-based, or None when unset."""
    return _settings.load_channel(path)


def save_channel(channel: int, path: str | None = None) -> None:
    """Persist a zero-based MIDI channel."""
    _settings.save_channel(channel, path)


def channel(path: str | None = None) -> int:
    """The persisted MIDI channel as a 1-based number, defaulting to 1."""
    value = load_channel(path)
    return 1 if value is None else value + 1
