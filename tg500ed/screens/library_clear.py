# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Prompts and counts for the library screen's three-step clear.

The screen itself owns the key binding and the modal chain; this module
only names the exact phrase the final step demands and builds the three
prompt texts, so the wording -- database path, counts, what is removed,
what remains, and that the operation cannot be undone from the library --
lives in one place.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "CLEAR_LIBRARY_PHRASE",
    "asset_stats",
    "consequence_prompt",
    "final_prompt",
    "record_count",
    "scope_prompt",
]

#: The exact, case-sensitive text the final step requires.
CLEAR_LIBRARY_PHRASE = "CLEAR LIBRARY"

#: Canonical asset-stat names, in display order.
_ASSET_ORDER = ("samples", "keymaps", "sets", "links")


def record_count(library: Any) -> int:
    """How many records ``library`` holds, inactive ones included."""
    count = getattr(library, "count", None)
    if callable(count):
        for kwargs in ({"inactive": True}, {}):
            try:
                return int(count(**kwargs))
            except TypeError:
                continue
            except Exception:
                break
    list_records = getattr(library, "list_records", None)
    if callable(list_records):
        for kwargs in ({"inactive": True}, {}):
            try:
                return len(list(list_records(**kwargs)))
            except TypeError:
                continue
            except Exception:
                break
    return 0


def asset_stats(store: Any) -> dict[str, int]:
    """The store's ``{samples, keymaps, sets, links}`` counts, or ``{}``."""
    stats = getattr(store, "stats", None)
    if not callable(stats):
        return {}
    try:
        raw = stats()
    except Exception:
        return {}
    if not isinstance(raw, dict):
        return {}
    try:
        return {str(key): int(value) for key, value in raw.items()}
    except (TypeError, ValueError):
        return {}


def _asset_summary(assets: dict[str, int]) -> str:
    """Asset counts in canonical order, or ``none`` when there are none."""
    if not assets:
        return "none"
    ordered = [name for name in _ASSET_ORDER if name in assets]
    ordered.extend(sorted(name for name in assets if name not in _ASSET_ORDER))
    return ", ".join(f"{name} {assets[name]}" for name in ordered)


def scope_prompt(library_path: str, records: int, assets: dict[str, int]) -> str:
    """Step 1: what will be removed, and what will remain."""
    return (
        f"Clear the library at {library_path} (step 1 of 3)?\n"
        f"This will remove {records} record(s): records, metadata, "
        "assets and links will be removed.\n"
        f"Assets: {_asset_summary(assets)}.\n"
        "Existing backups and device state will remain."
    )


def consequence_prompt() -> str:
    """Step 2: the consequence, separately confirmed."""
    return (
        "Clear the library anyway (step 2 of 3)?\n"
        "This operation cannot be undone from this library.\n"
        "A backup copy is made before anything is removed."
    )


def final_prompt() -> str:
    """Step 3: type the exact phrase to proceed."""
    return (
        "Final confirmation (step 3 of 3): type "
        f"{CLEAR_LIBRARY_PHRASE} exactly to clear the library."
    )
