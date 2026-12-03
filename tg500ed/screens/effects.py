# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Effects editor screen (measured map required; refuses otherwise)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from textual.binding import Binding

from tg500 import effects

__all__ = [
    "EffectsEditor",
    "EffectsEditorScreen",
    "EffectsPage",
    "EffectsScreen",
    "EffectsView",
    "_literal",
]


def _literal(text: object) -> str:
    return str(text)


_REFUSAL = "no measured effect map; run tools/fxsweep.py against a unit first"


@dataclass
class EffectsScreen:
    record: Any = None
    data: bytes | bytearray | None = None
    bank: Any = None
    slot: Any = None
    effect: int = 1
    map_path: Any = None
    mapping: Any = None
    name: str = "Effects"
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
        if self.map_path is None:
            self.map_path = effects.DEFAULT_MAP_PATH
        if self.mapping is None:
            try:
                self.mapping = effects.EffectMap.load(self.map_path)
            except Exception as exc:
                self.mapping = None
                self._refusal = str(exc) or _REFUSAL
        if not hasattr(self, "_refusal"):
            self._refusal = "" if self.mapping is not None else _REFUSAL
        if not self.bindings_list:
            self.bindings_list = []

    @property
    def measured_map(self) -> Any:
        return self.mapping

    @property
    def refused(self) -> bool:
        return self.mapping is None

    @property
    def refusal(self) -> str:
        return getattr(self, "_refusal", "") or _REFUSAL

    @property
    def refusal_message(self) -> str:
        return self.refusal

    @property
    def title(self) -> str:
        return _literal(self.name)

    def rows(self) -> list[str]:
        if self.mapping is None:
            return [_literal(self.refusal)]
        out: list[str] = []
        for type_number in sorted(self.mapping.types):
            measured = self.mapping.measured_type(type_number)
            out.append(_literal(f"{measured.number}: {measured.name}"))
        if not out:
            out.append(_literal(self.refusal))
        return out

    def values(self) -> list[int]:
        if self.data is None or self.mapping is None:
            return []
        return []

    def _literal(self, text: object) -> str:
        return _literal(text)


EffectsEditor = EffectsScreen
EffectsEditorScreen = EffectsScreen
EffectsPage = EffectsScreen
EffectsView = EffectsScreen
Effects = EffectsScreen
