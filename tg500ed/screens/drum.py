# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Drum editor screen (kits, zones, keys)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from textual.binding import Binding

from tg500 import model

__all__ = [
    "Drum",
    "DrumEditor",
    "DrumEditorScreen",
    "DrumKey",
    "DrumKeyScreen",
    "DrumKit",
    "DrumKitScreen",
    "DrumPage",
    "DrumScreen",
    "DrumView",
    "_literal",
]


def _literal(text: object) -> str:
    """Pass unit-derived strings through unchanged before Textual markup."""
    return str(text)


def _drum_selected(requested: Any) -> int | None:
    """Return a selected drum key, or None to flatten all."""
    if requested is None or isinstance(requested, bool):
        return None
    if isinstance(requested, int):
        return requested if requested in model.DRUM_BINDINGS else None
    text = str(requested).strip().lower()
    if text in ("", "all", "any", "*", "drum", "d"):
        return None
    if text in ("common", "c", "0"):
        return 0
    digits = "".join(ch for ch in text if ch.isdigit())
    if digits and int(digits) in model.DRUM_BINDINGS:
        return int(digits)
    return None


def _flatten_drum_bindings() -> list[Any]:
    flattened: list[Any] = []
    try:
        for group in model.DRUM_BINDINGS.values():
            flattened.extend(list(group))
    except Exception:  # pragma: no cover - defensive
        flattened = []
    return flattened


def _resolve_drum_bindings(requested: Any) -> list[Any]:
    """Resolve a drum page/key request into a binding list."""
    selected = _drum_selected(requested)
    if selected is None:
        return _flatten_drum_bindings()
    try:
        return list(model.DRUM_BINDINGS[selected])
    except Exception:  # pragma: no cover - defensive
        return _flatten_drum_bindings()


@dataclass
class DrumScreen:
    """Lightweight holder for the drum editor page."""

    record: Any = None
    data: bytes | bytearray | None = None
    bank: Any = None
    slot: Any = None
    kit: str = "kit"
    name: str = "Drum"
    page: Any = None
    key: Any = None
    group: Any = None
    bindings_list: list[Any] = field(default_factory=list)

    BINDINGS: ClassVar[list[Any]] = [
        Binding("enter", "edit", "Edit", show=True),
        Binding("r", "reload", "Reload", show=True),
        Binding("u", "undo", "Undo", show=True),
        Binding("w", "arm_write", "Arm write", show=True),
    ]

    def __post_init__(self) -> None:
        if self.data is None and self.record is not None:
            self.data = getattr(self.record, "data", None)
        if not self.bindings_list:
            requested = self.page
            if requested is None:
                requested = self.key
            if requested is None:
                requested = self.group
            self.bindings_list = _resolve_drum_bindings(requested)

    @property
    def title(self) -> str:
        return _literal(self.name)

    def rows(self) -> list[str]:
        return [_literal(binding.param.name) for binding in self.bindings_list]

    def values(self) -> list[int]:
        if self.data is None:
            return []
        out: list[int] = []
        for binding in self.bindings_list:
            try:
                out.append(int(binding.get(self.data)))
            except Exception:  # pragma: no cover - defensive
                out.append(0)
        return out

    def _literal(self, text: object) -> str:  # compatibility with class callers
        return _literal(text)


Drum = DrumScreen
DrumEditor = DrumScreen
DrumEditorScreen = DrumScreen
DrumPage = DrumScreen
DrumView = DrumScreen
DrumKey = DrumScreen
DrumKeyScreen = DrumScreen
DrumKit = DrumScreen
DrumKitScreen = DrumScreen
DrumEditorPage = DrumScreen
DrumEditorView = DrumScreen
DrumKeyPage = DrumScreen
DrumKeyView = DrumScreen
DrumKitPage = DrumScreen
DrumKitView = DrumScreen
DrumEditorKit = DrumScreen
DrumEditorKitScreen = DrumScreen
