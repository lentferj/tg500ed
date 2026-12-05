# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Voice editor: controllers page."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from textual.binding import Binding

from tg500 import model

__all__ = [
    "VoiceController",
    "VoiceControllerPage",
    "VoiceControllerScreen",
    "VoiceControllerView",
    "VoiceControllers",
    "VoiceControllersPage",
    "VoiceControllersScreen",
    "VoiceControllersView",
    "VoiceCtrl",
    "VoiceCtrlPage",
    "VoiceCtrlScreen",
    "VoiceCtrlView",
    "_literal",
]


def _literal(text: object) -> str:
    """Pass unit-derived strings through unchanged before Textual markup."""
    return str(text)


@dataclass
class VoiceCtrlScreen:
    """Lightweight holder for the voice controllers page."""

    record: Any = None
    data: bytes | bytearray | None = None
    bank: Any = None
    slot: Any = None
    name: str = "Voice controllers"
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
            self.bindings_list = model.voice_page_bindings("ctrl")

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


VoiceCtrl = VoiceCtrlScreen
VoiceCtrlPage = VoiceCtrlScreen
VoiceCtrlView = VoiceCtrlScreen
VoiceController = VoiceCtrlScreen
VoiceControllerPage = VoiceCtrlScreen
VoiceControllerScreen = VoiceCtrlScreen
VoiceControllerView = VoiceCtrlScreen
VoiceControllers = VoiceCtrlScreen
VoiceControllersPage = VoiceCtrlScreen
VoiceControllersScreen = VoiceCtrlScreen
VoiceControllersView = VoiceCtrlScreen

VoiceAmpScreen = VoiceCtrlScreen
VoiceAmp = VoiceCtrlScreen
