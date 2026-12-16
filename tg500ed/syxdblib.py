# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""TG500 adapters for the shared sysex-library screen.

The store, the screen and the duplicate policy are
:mod:`vinsynlib.ui.library`'s; this module supplies the instrument's half:
the capture source, the digest note the detail line and duplicate prompts
show, and the previewer's view of the screen's auto-play toggle. The write
adapters live in :mod:`tg500ed.screens.library_send` and are re-exported here
so an application factory imports one module.

Capture copies a slot's annotations out of the application's favourites
database at capture time. Duplicate detection prefers a favourited, higher
rated row as the survivor and folds annotations into it when a duplicate is
discarded, so a captured row that dropped those facts would make the
survivor choice blind. Nothing here touches the wire.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from tg500 import banks, dumps
from tg500ed.screens.library_send import (
    AppWriteGate,
    Tg500LibraryPreviewer,
    Tg500LibrarySender,
)
from vinsynlib.ui.library import CaptureItem

__all__ = [
    "AppWriteGate",
    "Tg500CaptureSource",
    "Tg500LibraryPreviewer",
    "Tg500LibrarySender",
    "autoplay_reader",
    "row_note",
]


def _normalised_kind(kind: str) -> str:
    """Treat the TUI's drum-kit label as the TG500 drum bank kind."""
    return banks.Kind.DRUM if kind == "drum kit" else kind


def _favourite_for(app: Any, bank: Any, number: int) -> Any:
    """The slot's live favourites entry, or ``None``.

    A missing or refusing favourites store is not fatal: the captured row
    simply carries no annotations, exactly as a device capture without a
    store would.
    """
    favourites = getattr(app, "favourites", None)
    if favourites is None:
        return None
    try:
        bank_id = app._favourite_bank_id(bank)
        return favourites.get(bank_id, int(number))
    except Exception:
        return None


def _annotations(entry: Any) -> dict[str, Any]:
    """The four annotation fields a capture copies verbatim."""
    if entry is None:
        return {"favourite": False, "rating": 0, "tags": "", "note": ""}
    return {
        "favourite": True,
        "rating": int(getattr(entry, "rating", 0) or 0),
        "tags": str(getattr(entry, "tags", "") or ""),
        "note": str(getattr(entry, "note", "") or ""),
    }


def _profile_bank_for(profile: Any, bank: Any) -> Any:
    """Resolve a TUI bank to its profile ``banks.Bank``, or ``None``."""
    key = str(getattr(bank, "key", "") or "")
    if key:
        try:
            return banks.bank(profile, key)
        except KeyError:
            pass
    kind = str(getattr(bank, "kind", "") or "")
    name = str(getattr(bank, "name", "") or "")
    for choice in banks.banks(profile, kind or None):
        if key and choice.key == key:
            return choice
        if name and name in (choice.key, choice.label):
            return choice
    return None


class Tg500CaptureSource:
    """The shared screen's ``CaptureSource`` over the TG500 browser.

    Reads the focused slot's bytes through the project's device adapter and
    copies the slot's favourites annotations onto the captured row. A slot
    that cannot be read yields no rows; the screen reports "nothing to
    capture" rather than inventing bytes.
    """

    def __init__(self, app: Any) -> None:
        self._app = app
        #: Set by the most recent :meth:`items` call when slots failed.
        self.failures: list[tuple[int, str]] = []

    def label(self) -> str:
        app = self._app
        try:
            return str(app.banks[app.current_bank_index].name)
        except Exception:
            return "capture"

    def items(self) -> list[CaptureItem]:  # noqa: C901, PLR0911, PLR0912
        from tg500ed.demo import DemoDevice

        self.failures = []
        app = self._app
        device = getattr(app, "device", None)
        if device is None:
            return []

        target = app._current_favourite_target()
        if isinstance(device, DemoDevice):
            if target is None:
                return []
            bank, slot, _bank_id, number = target
            kind = _normalised_kind(str(bank.kind).lower())
            data = getattr(device, kind, None)
            if not isinstance(data, (bytes, bytearray)):
                return []
            return [
                CaptureItem(
                    slot=number,
                    name=slot.name,
                    record=bytes(data),
                    kind=kind,
                    **_annotations(_favourite_for(app, bank, number)),
                )
            ]

        if not hasattr(device, "read_record"):
            return []
        if target is None:
            try:
                bank = app.banks[app.current_bank_index]
            except Exception:
                return []
            slot_index = 0
        else:
            bank, _slot, _bank_id, slot_index = target
        fmt_map = {
            "voice": ("voice", dumps.FMT_VOICE),
            "performance": ("performance", dumps.FMT_PERF),
            "multi": ("multi", dumps.FMT_MULTI),
            "drum": ("drum", dumps.FMT_DRUM),
            "drum kit": ("drum", dumps.FMT_DRUM),
            "setup": ("setup", dumps.FMT_SETUP),
        }
        mapped = fmt_map.get(str(bank.kind).lower())
        if mapped is None:
            return []
        kind_name = mapped[0]
        profile_bank = _profile_bank_for(getattr(app, "profile_obj", None), bank)
        if profile_bank is None or getattr(profile_bank, "memory_type", None) is None:
            return []
        try:
            record = device.read_record(
                profile_bank.format,
                profile_bank.memory_type,
                profile_bank.first + int(slot_index),
            )
        except Exception as exc:
            self.failures.append((int(slot_index), str(exc)))
            return []
        data = getattr(record, "data", None)
        if data is None:
            data = getattr(record, "raw", None)
        if data is None:
            return []
        name = getattr(record, "name", f"{bank.name} {slot_index:03d}")
        return [
            CaptureItem(
                slot=int(slot_index),
                name=str(name),
                record=bytes(data),
                kind=kind_name,
                **_annotations(_favourite_for(app, bank, int(slot_index))),
            )
        ]


def autoplay_reader(config_path: str | None) -> Callable[[], bool]:
    """The previewer's view of the screen's auto-play toggle.

    The screen persists the toggle into the application's ui-state file on
    every flip, so the file is the channel the adapter can read the decision
    from at call time. Without a path there is no channel; autoplay stays off.
    """

    def autoplay() -> bool:
        if config_path is None:
            return False
        from tg500 import config

        return config.settings().load_ui_bool("library.autoplay", config_path) is True

    return autoplay


#: Raw record widths the digest note can map to a kind without a match row.
_WIDTHS: dict[int, str] = {
    206: dumps.VOICE,
    675: dumps.DRUM,
    256: dumps.PERFORMANCE,
    254: dumps.MULTI,
    288: dumps.SETUP,
}


def row_note(record: Any, match: Any | None = None) -> str:
    """The record's sound and full digest prefixes.

    A store row carries both as attributes. A duplicate prompt may hand in
    the incoming record as raw bytes; the kind comes from the match's stored
    row when present, otherwise from the record width. Any other width
    returns the empty string rather than guessing.
    """
    from tg500 import syxdb

    sound = getattr(record, "sound_digest", None)
    full = getattr(record, "full_digest", None)
    if (sound is None or full is None) and isinstance(record, (bytes, bytearray)):
        kind = getattr(getattr(match, "row", None), "kind", None)
        if kind not in _WIDTHS.values():
            kind = _WIDTHS.get(len(record))
        if kind is not None:
            raw = bytes(record)
            try:
                sound = syxdb.library_sound_digest(raw, kind)
                full = syxdb.full_digest(raw)
            except (KeyError, ValueError):
                sound = full = None
    if sound is None or full is None:
        return ""
    return f"sound {str(sound)[:16]} · full {str(full)[:16]}"
