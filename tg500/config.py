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

"""The local settings cache for tg500ed: port, device number and UI state."""

from __future__ import annotations

import json
import os
import shutil
import tomllib
from typing import Any

from vinsynlib.config import DEFAULT_PATH, Settings, bind

__all__ = [
    "DEFAULT_PATH",
    "Settings",
    "device_number",
    "load_channel",
    "load_import_folder",
    "load_library_folder",
    "load_ui_state",
    "port",
    "repair_config",
    "save_channel",
    "save_import_folder",
    "save_library_folder",
    "save_ui_state",
    "settings",
]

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


def load_import_folder(path: str | None = None) -> str:
    """The last folder used by the import file picker, or ``""``."""
    value = _settings.load_ui_str("import.folder", path, default="")
    return value if isinstance(value, str) else ""


def save_import_folder(value: str, path: str | None = None) -> None:
    """Remember the last folder used by the import file picker."""
    if not isinstance(value, str):
        raise TypeError(f"import folder must be str, not {type(value).__name__}")
    _settings.save_ui_state("import.folder", value, path)


def load_library_folder(path: str | None = None) -> str:
    """The last folder used by the sysex library's file picker."""
    value = _settings.load_ui_str("library.import.folder", path, default="")
    return value if isinstance(value, str) else ""


def save_library_folder(value: str, path: str | None = None) -> None:
    """Remember the sysex library's import folder separately from ``I``."""
    if not isinstance(value, str):
        raise TypeError(f"library folder must be str, not {type(value).__name__}")
    _settings.save_ui_state("library.import.folder", value, path)


def _flatten_tables(
    prefix: str,
    value: Any,
    out: dict[str, Any],
) -> None:
    """Flatten nested TOML tables into quoted dotted keys.

    ``import.folder = "x"`` written without quotes parses as the table
    ``import = {folder = "x"}``. The settings writer refuses any file with
    a table, so a legacy line would freeze every later UI-state save. A list
    (or an array of tables) is left alone: it is not one of this file's
    scalars.
    """
    if isinstance(value, dict):
        for key, item in value.items():
            _flatten_tables(f"{prefix}.{key}" if prefix else str(key), item, out)
        return
    if isinstance(value, list):
        raise ValueError("a list is not a scalar settings value")
    out[prefix] = value


def _toml_key(key: str) -> str:
    if key and all(
        "a" <= char <= "z" or "A" <= char <= "Z" or "0" <= char <= "9" or char in "_-"
        for char in key
    ):
        return key
    return json.dumps(key, ensure_ascii=False)


_HEADER = "# tg500ed local config - gitignored, safe to delete."


def _write_config(target: str, data: dict[str, Any]) -> bool:
    """Rewrite a settings file with every dotted key quoted."""
    lines = [_HEADER]
    for key, value in data.items():
        if isinstance(value, bool):
            rendered = "true" if value else "false"
        elif isinstance(value, (int, float)):
            rendered = str(value)
        elif isinstance(value, str):
            rendered = json.dumps(value, ensure_ascii=False)
        else:
            continue
        lines.append(f"{_toml_key(key)} = {rendered}")
    temporary = f"{target}.{os.getpid()}.tmp"
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        os.replace(temporary, target)
    except OSError:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        return False
    return True


def _update_config(target: str, changes: dict[str, Any]) -> bool:  # noqa: C901
    """Merge scalars into the settings file, keeping dotted keys quoted.

    ``vinsynlib.Settings.update`` writes each key verbatim.  A legacy quoted
    ``"import.folder"`` therefore came back as the unquoted ``import.folder``
    -- a TOML table -- and every later save refused the file.  This writer
    uses :func:`_toml_key`, the same rule the ui-state writer uses.
    """
    try:
        with open(target, encoding="utf-8") as handle:
            first = handle.readline()
    except OSError:
        first = ""
    if first.startswith("#") and first.strip() and "tg500ed" not in first:
        return False
    try:
        with open(target, "rb") as handle:
            data = tomllib.load(handle)
    except FileNotFoundError:
        data = {}
    except (OSError, tomllib.TOMLDecodeError):
        return False
    if any(isinstance(value, (dict, list)) for value in data.values()):
        # Heal an old unquoted dotted key first, then merge into the flat map.
        if not repair_config(target):
            return False
        try:
            with open(target, "rb") as handle:
                data = tomllib.load(handle)
        except (OSError, tomllib.TOMLDecodeError):
            return False
        if any(isinstance(value, (dict, list)) for value in data.values()):
            return False
    for key, value in changes.items():
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
    return _write_config(target, data)


def repair_config(path: str | None = None) -> bool:
    """Flatten legacy unquoted dotted keys in the settings file.

    An unquoted ``import.folder`` is a TOML table, which makes every later
    scalar save refuse the file. Rewriting it as the quoted flat key heals
    both the remembered import folder and the rest of the UI state. The
    original file is kept as ``<path>.bak``; anything unreadable or holding a
    list is left alone. Returns True when the file was rewritten.
    """
    target = path or DEFAULT_PATH
    try:
        with open(target, "rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return False
    flat: dict[str, Any] = {}
    try:
        for key, value in data.items():
            _flatten_tables(str(key), value, flat)
    except ValueError:
        return False
    if flat == data:
        return False
    try:
        shutil.copy2(target, f"{target}.bak")
    except OSError:
        # A backup failure must not block the repair; the write is atomic.
        pass
    return _write_config(target, flat)


def load_ui_state(path: str | None = None) -> dict[str, Any]:
    """The persisted browser state, validated; unknown keys are dropped.

    Only scalars are stored (the settings writer refuses tables and lists), so
    the category set is a comma-separated string here.
    """
    data = _settings.read(path)[0]
    state: dict[str, Any] = {}
    bank = data.get("ui_bank")
    if isinstance(bank, str) and bank:
        state["bank"] = bank
    slot = data.get("ui_slot")
    if isinstance(slot, int) and not isinstance(slot, bool) and slot >= 0:
        state["slot"] = slot
    view = data.get("ui_view")
    if isinstance(view, str) and view:
        state["view"] = view
    rating = data.get("ui_rating")
    if isinstance(rating, int) and not isinstance(rating, bool) and 0 <= rating <= 5:
        state["rating"] = rating
    at_least = data.get("ui_rating_at_least")
    if isinstance(at_least, bool):
        state["rating_at_least"] = at_least
    categories = data.get("ui_categories")
    if isinstance(categories, str):
        chosen = [part.strip() for part in categories.split(",") if part.strip()]
        if chosen:
            state["categories"] = chosen
    autoload = data.get("ui_autoload")
    if isinstance(autoload, bool):
        state["autoload"] = autoload
    return state


def save_ui_state(  # noqa: PLR0913 -- one keyword per persisted scalar
    *,
    bank: str | None = None,
    slot: int | None = None,
    view: str | None = None,
    rating: int | None = None,
    rating_at_least: bool | None = None,
    categories: list[str] | None = None,
    autoload: bool | None = None,
    path: str | None = None,
) -> None:
    """Persist browser state; ``None`` unsets a key (settings writer contract)."""
    changes: dict[str, Any] = {
        "ui_bank": bank,
        "ui_slot": slot,
        "ui_view": view,
        "ui_rating": rating,
        "ui_rating_at_least": rating_at_least,
        "ui_categories": ",".join(sorted(categories)) if categories else None,
        "ui_autoload": autoload,
    }
    _update_config(path or DEFAULT_PATH, changes)
