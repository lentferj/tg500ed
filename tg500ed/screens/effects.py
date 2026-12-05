# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Effects editor screen (measured map required; refuses otherwise)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from textual.binding import Binding

from tg500 import effects, messages, model

__all__ = [
    "EffectsEditor",
    "EffectsEditorScreen",
    "EffectsPage",
    "EffectsScreen",
    "EffectsView",
    "MeasuredField",
    "_literal",
]

#: Physical base of each effect block inside a voice/drum/perf/multi record.
_FX_BASE = {1: 10, 2: 36}

#: Which parameter table holds ``effectN_type`` for each record kind.
_EFFECT_TABLES = {
    "voice": model.VOICE_BINDINGS,
    "drum": model.DRUM_BINDINGS[0],
    "performance": model.PERF_BINDINGS[0],
    "multi": model.MULTI_BINDINGS[0],
}


def _literal(text: object) -> str:
    return str(text)


_REFUSAL = "no measured effect map; run tools/fxsweep.py against a unit first"

#: Widest a raw effect slot can be when the map gives no explicit range.
_RAW_MAX = 16383


@dataclass
class MeasuredField:
    """One measured effect parameter as an editable field.

    ``get``/``set`` read and write the one- or two-slot measurement in the
    record payload, so the generic editor can step and save it like any
    model binding.
    """

    label: str
    base: int
    slots: tuple[int, ...]
    low: int = 0
    high: int = _RAW_MAX

    @property
    def display_name(self) -> str:
        return self.label

    def _offset(self, slot: int) -> int:
        return self.base + (slot - 1) * 2

    def get(self, data: bytes | bytearray) -> int:
        values = []
        for slot in self.slots:
            offset = self._offset(slot)
            values.append(messages.decode_14bit(data[offset], data[offset + 1]))
        value = 0
        for part in values:
            value = (value << 14) | part
        return value

    def set(self, data: bytearray, value: int) -> None:
        value = min(self.high, max(self.low, int(value)))
        parts: tuple[int, ...]
        if len(self.slots) == 1:
            parts = (value,)
        elif len(self.slots) == 2:
            parts = ((value >> 14) & _RAW_MAX, value & _RAW_MAX)
        else:  # pragma: no cover - refused when the map is built
            raise ValueError(f"cannot encode {len(self.slots)} effect slots")
        for slot, part in zip(self.slots, parts, strict=True):
            offset = self._offset(slot)
            ms7, ls7 = messages.encode_14bit(part)
            data[offset] = ms7
            data[offset + 1] = ls7


@dataclass
class EffectsScreen:
    record: Any = None
    data: bytes | bytearray | None = None
    bank: Any = None
    slot: Any = None
    effect: int = 1
    kind: str = "voice"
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
            self.bindings_list = self._measured_fields()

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

    def _measured_fields(self) -> list[Any]:
        """Editable fields for both effect blocks, when the map knows them."""
        if self.data is None or self.mapping is None:
            return []
        table = _EFFECT_TABLES.get(str(self.kind or "").lower())
        if table is None:
            return []
        fields_list: list[Any] = []
        for slot in (1, 2):
            try:
                type_number = int(table.get(self.data, f"effect{slot}_type"))
                measured = self.mapping.measured_type(type_number)
            except Exception:
                continue
            base = _FX_BASE[slot]
            for parameter in measured.parameters:
                if len(parameter.slots) not in (1, 2):
                    continue
                low = parameter.raw_min if parameter.raw_min is not None else 0
                high = parameter.raw_max if parameter.raw_max is not None else _RAW_MAX
                fields_list.append(
                    MeasuredField(
                        label=f"FX{slot} {parameter.name}",
                        base=base,
                        slots=tuple(parameter.slots),
                        low=int(low),
                        high=int(high),
                    )
                )
        return fields_list

    def rows(self) -> list[str]:
        if self.bindings_list:
            return [_literal(field.display_name) for field in self.bindings_list]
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
        if self.data is None:
            return []
        out: list[int] = []
        for entry in self.bindings_list:
            try:
                out.append(int(entry.get(self.data)))
            except Exception:  # pragma: no cover - defensive
                out.append(0)
        return out

    def _literal(self, text: object) -> str:
        return _literal(text)


EffectsEditor = EffectsScreen
EffectsEditorScreen = EffectsScreen
EffectsPage = EffectsScreen
EffectsView = EffectsScreen
Effects = EffectsScreen
