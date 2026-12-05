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

"""ROM/preset names read off the unit, cached between runs.

Preset banks are ROM: their contents never change, so reading all their names
is a one-time effort. The names are kept in their own sidecar (beside the
generated catalog) keyed by profile, because the same bank keys mean different
ROM contents on a TG500 and an SY85.

The reader is lenient: a missing file is normal, and a damaged one is ignored
rather than preventing the browser from opening. The writer is atomic
(temp file + ``os.replace``).
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from datetime import UTC, datetime

from tg500 import catalog

__all__ = ["FILE_NAME", "default_path", "load", "save"]

FILE_NAME = "preset-names.json"
#: Bumped if the document shape changes.
SCHEMA_VERSION = 1


def default_path() -> str:
    """The sidecar beside the generated catalog."""
    return os.path.join(
        os.path.dirname(os.path.abspath(catalog.DEFAULT_PATH)), FILE_NAME
    )


def _read_document(path: str | None) -> dict[str, object]:
    target = path or default_path()
    try:
        with open(target, encoding="utf-8") as handle:
            document = json.load(handle)
    except (OSError, ValueError):
        return {}
    return document if isinstance(document, dict) else {}


def load(profile: str, path: str | None = None) -> dict[str, str]:
    """The cached names for ``profile`` as a flat ``{"BANK:NNN": name}`` map."""
    document = _read_document(path)
    profiles = document.get("profiles")
    if not isinstance(profiles, dict):
        return {}
    entry = profiles.get(profile)
    if not isinstance(entry, dict):
        return {}
    names = entry.get("names")
    if not isinstance(names, dict):
        return {}
    return {
        str(key): str(value)
        for key, value in names.items()
        if isinstance(key, str) and isinstance(value, str) and value.strip()
    }


def save(
    profile: str,
    names: Mapping[str, str],
    path: str | None = None,
) -> None:
    """Merge ``names`` into the profile's cache, atomically."""
    target = path or default_path()
    document = _read_document(target)
    profiles = document.get("profiles")
    if not isinstance(profiles, dict):
        profiles = {}
    entry = profiles.get(profile)
    if not isinstance(entry, dict):
        entry = {}
    existing = entry.get("names")
    merged: dict[str, str] = (
        {str(k): str(v) for k, v in existing.items() if isinstance(k, str)}
        if isinstance(existing, dict)
        else {}
    )
    merged.update({str(k): str(v) for k, v in names.items() if str(v).strip()})
    profiles[profile] = {
        "read_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "names": merged,
    }
    document = {
        "version": SCHEMA_VERSION,
        "profiles": profiles,
    }
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    temporary = ""
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=os.path.dirname(os.path.abspath(target)),
            prefix=".preset-names-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = handle.name
            json.dump(document, handle, indent=1, ensure_ascii=False)
            handle.write("\n")
        os.replace(temporary, target)
    except BaseException:
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        raise
