# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Effects editor tests."""

from __future__ import annotations

import json
from pathlib import Path

from tg500 import dumps, initial
from tg500ed.screens.effects import EffectsScreen, _literal


def _synthetic_map(path: Path) -> Path:
    payload = {
        "version": 1,
        "slots_per_effect": 12,
        "types": {
            "1": {
                "name": "ignored name",
                "parameters": {
                    "1": {
                        "name": "ignored param",
                        "slots": [3],
                        "raw_min": 30,
                        "raw_max": 3000,
                    }
                },
            }
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_effects_literal_and_refusal(tmp_path: Path) -> None:
    record = initial.initial_record(dumps.VOICE)
    screen = EffectsScreen(record=record, map_path=tmp_path / "absent.json")
    assert _literal("abc") == "abc"
    assert screen.refused is True
    assert "no measured" in screen.refusal
    assert screen.rows() == [screen.refusal]
    assert screen.values() == []


def test_effects_synthetic_map_success(tmp_path: Path) -> None:
    mappath = _synthetic_map(tmp_path / "effects.json")
    screen = EffectsScreen(map_path=mappath)
    assert screen.refused is False
    rows = screen.rows()
    assert rows
    assert rows[0].startswith("1: ")
    assert screen.measured_map is not None


def test_effects_bindings() -> None:
    screen = EffectsScreen()
    assert screen.BINDINGS
