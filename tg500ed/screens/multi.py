# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Multi editor screen (common + parts)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from textual.binding import Binding

from tg500 import model

__all__ = [
    "Multi",
    "MultiEditor",
    "MultiEditorScreen",
    "MultiPage",
    "MultiPartScreen",
    "MultiScreen",
    "MultiView",
    "_literal",
]


def _literal(text: object) -> str:
    """Pass unit-derived strings through unchanged before Textual markup."""
    return str(text)


@dataclass
class MultiScreen:
    """Lightweight holder for the multi editor page."""

    record: Any = None
    data: bytes | bytearray | None = None
    bank: Any = None
    slot: Any = None
    name: str = "Multi"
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
            flattened: list[Any] = []
            try:
                for group in model.MULTI_BINDINGS.values():
                    flattened.extend(list(group))
            except Exception:  # pragma: no cover - defensive
                flattened = []
            self.bindings_list = flattened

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


Multi = MultiScreen
MultiEditor = MultiScreen
MultiEditorScreen = MultiScreen
MultiPage = MultiScreen
MultiView = MultiScreen
MultiPartScreen = MultiScreen
MultiPart = MultiScreen
MultiPartEditor = MultiScreen
MultiPartEditorScreen = MultiScreen
MultiPartPage = MultiScreen
MultiPartView = MultiScreen
MultiEditorPage = MultiScreen
MultiEditorView = MultiScreen
