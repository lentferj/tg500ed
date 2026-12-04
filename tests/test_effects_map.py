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

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tg500 import effects


def synthetic_types() -> dict[str, Any]:
    """A small measured map in the shape tools/fxsweep.py writes."""
    return {
        "1": {
            "name": "Rev. Hall1",
            "parameters": {
                "1": {
                    "name": "Rev.Time [s]",
                    "slots": [3],
                    "raw_min": 30,
                    "raw_max": 3000,
                },
                "2": {"name": "High", "slots": [4], "raw_min": 10, "raw_max": 15},
            },
        },
        "31": {
            "name": "Dly → Rev",
            "parameters": {
                "1": {"name": "L Dly [ms]", "slots": [7], "raw_min": 0, "raw_max": 400},
                "8": {
                    "name": "Rev Lvl [%]",
                    "slots": [12],
                    "raw_min": 0,
                    "raw_max": 100,
                },
            },
        },
        "90": {
            "name": "Pha & Pha",
            "parameters": {
                "1": {"name": "Mod.Freq [Hz]", "slots": [1]},
            },
        },
    }


def document(types: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "version": 1,
        "slots_per_effect": 12,
        "types": synthetic_types() if types is None else types,
    }


def write_map(path: Path, payload: object) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_document_loads_the_measured_rows() -> None:
    mapping = effects.EffectMap.from_document(document())
    assert mapping.version == 1
    assert sorted(mapping.types) == [1, 31, 90]
    measured = mapping.measured_type(31)
    assert measured.number == 31
    assert measured.name == "Dly → Rev"
    assert [parameter.logical for parameter in measured.parameters] == [1, 8]


def test_measurement_uses_the_manual_metadata_not_the_map_labels() -> None:
    payload = document()
    payload["types"]["31"]["name"] = "not the manual's name"
    payload["types"]["31"]["parameters"]["1"]["name"] = "also wrong"
    mapping = effects.EffectMap.from_document(payload)
    measurement = mapping.measurement(31, 1)
    assert measurement.name == "L Dly [ms]"
    assert measurement.printed_range == "0 ~ 400ms"


def test_param_slot_returns_the_one_based_physical_slot() -> None:
    mapping = effects.EffectMap.from_document(document())
    assert mapping.param_slot(1, 1) == 3
    assert mapping.param_slot(1, 2) == 4
    assert mapping.param_slot(31, 1) == 7
    assert mapping.param_slot(31, 8) == 12


def test_module_param_slot_uses_a_supplied_mapping() -> None:
    mapping = effects.EffectMap.from_document(document())
    assert effects.param_slot(1, 2, mapping=mapping) == 4


def test_two_slot_measurement_round_trips_a_16_bit_value() -> None:
    payload = document(
        {
            "17": {
                "parameters": {
                    "1": {
                        "name": "L Dly [ms]",
                        "slots": [1, 2],
                        "raw_min": 0,
                        "raw_max": 680,
                    }
                }
            }
        }
    )
    mapping = effects.EffectMap.from_document(payload)
    measurement = mapping.measurement(17, 1)

    assert mapping.param_slots(17, 1) == (1, 2)
    assert effects.encode_slots(measurement, 680) == (2, 168)
    assert effects.encode_slots(measurement, 400) == (1, 144)


def test_encode_slots_refuses_a_value_that_does_not_fit() -> None:
    one = effects.SlotMeasurement(logical=1, name="X", printed_range="0~1", slots=(5,))
    two = effects.SlotMeasurement(
        logical=2, name="Y", printed_range="0~1", slots=(1, 2)
    )

    assert effects.encode_slots(one, 0x3FFF) == (0x3FFF,)
    assert effects.encode_slots(two, 0xFFFF) == (0xFF, 0xFF)

    with pytest.raises(effects.EffectMapError, match="does not fit one slot"):
        effects.encode_slots(one, 0x4000)
    with pytest.raises(effects.EffectMapError, match="does not fit two slots"):
        effects.encode_slots(two, 0x10000)
    with pytest.raises(effects.EffectMapError, match="does not fit one slot"):
        effects.encode_slots(one, -1)


def test_encode_slots_refuses_an_unsupported_slot_count() -> None:
    measurement = effects.SlotMeasurement(
        logical=3, name="Z", printed_range="0~1", slots=(1, 2, 3)
    )

    with pytest.raises(
        effects.EffectMapError, match="effect parameter 3 measured 3 slots"
    ) as exc:
        effects.encode_slots(measurement, 0)

    assert "effect type" not in str(exc.value)


def test_load_reads_a_map_from_disk(tmp_path: Path) -> None:
    path = write_map(tmp_path / "effects.json", document())
    mapping = effects.EffectMap.load(path)
    assert mapping.path == path
    assert mapping.param_slot(90, 1) == 1


def test_committed_map_is_complete_and_has_provenance() -> None:
    mapping = effects.load_map()

    assert len(mapping.types) == 91
    assert mapping.path == effects.DEFAULT_MAP_PATH
    empty = [
        (type_number, parameter.logical)
        for type_number, measured in mapping.types.items()
        for parameter in measured.parameters
        if not parameter.slots
    ]
    assert empty == []
    assert (
        sum(
            1
            for measured in mapping.types.values()
            for parameter in measured.parameters
            if len(parameter.slots) == 2
        )
        == 139
    )


def test_committed_map_document_carries_provenance() -> None:
    document = json.loads(effects.DEFAULT_MAP_PATH.read_text(encoding="utf-8"))

    assert document["profile"] == "tg500"
    assert document["device_number"] == 15
    assert document["tool"] == "tools/fxsweep.py"
    assert document["note"]


def test_load_stores_the_default_path_constant() -> None:
    assert effects.DEFAULT_MAP_PATH.parts[-3:] == ("tg500", "data", "effects.json")


def test_missing_map_refuses_with_a_pointer_to_the_tool(tmp_path: Path) -> None:
    with pytest.raises(effects.EffectMapMissing, match=r"fxsweep\.py"):
        effects.EffectMap.load(tmp_path / "absent.json")


def test_invalid_json_is_a_map_error(tmp_path: Path) -> None:
    path = tmp_path / "effects.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(effects.EffectMapError, match="invalid JSON"):
        effects.EffectMap.load(path)


def test_document_must_be_an_object() -> None:
    with pytest.raises(effects.EffectMapError, match="JSON object"):
        effects.EffectMap.from_document([])


@pytest.mark.parametrize("version", [None, 0, 2, True, "one"])
def test_version_must_be_the_supported_integer(version: object) -> None:
    payload = document()
    if version is None:
        del payload["version"]
    else:
        payload["version"] = version
    with pytest.raises(effects.EffectMapError, match="version"):
        effects.EffectMap.from_document(payload)


def test_slots_per_effect_must_match_the_manual_block() -> None:
    payload = document()
    payload["slots_per_effect"] = 8
    with pytest.raises(effects.EffectMapError, match="slots_per_effect"):
        effects.EffectMap.from_document(payload)


def test_types_must_be_an_object() -> None:
    payload = document()
    payload["types"] = []
    with pytest.raises(effects.EffectMapError, match="'types'"):
        effects.EffectMap.from_document(payload)


def test_type_numbers_must_be_known_and_unique() -> None:
    payload = document({"91": {"parameters": {}}})
    with pytest.raises(effects.EffectMapError, match="effect type"):
        effects.EffectMap.from_document(payload)

    duplicate = document(
        {
            "1": {"parameters": {}},
            "01": {"parameters": {}},
        }
    )
    with pytest.raises(effects.EffectMapError, match="duplicate effect type"):
        effects.EffectMap.from_document(duplicate)


def test_reserved_manual_slot_cannot_be_assigned() -> None:
    payload = document(
        {
            "23": {
                "parameters": {
                    "5": {"slots": [1]},
                }
            }
        }
    )
    with pytest.raises(effects.EffectMapError, match="reserved"):
        effects.EffectMap.from_document(payload)


def test_parameters_must_be_an_object_with_slot_lists() -> None:
    payload = document({"1": {"parameters": []}})
    with pytest.raises(effects.EffectMapError, match="'parameters'"):
        effects.EffectMap.from_document(payload)

    payload = document({"1": {"parameters": {"1": {"slots": 3}}}})
    with pytest.raises(effects.EffectMapError, match="'slots'"):
        effects.EffectMap.from_document(payload)


@pytest.mark.parametrize("slot", [0, 13, -1, True, "three"])
def test_physical_slots_must_be_integers_one_through_twelve(slot: object) -> None:
    payload = document({"1": {"parameters": {"1": {"slots": [slot]}}}})
    with pytest.raises(effects.EffectMapError, match="physical slot"):
        effects.EffectMap.from_document(payload)


def test_a_parameter_may_not_repeat_a_slot() -> None:
    payload = document({"1": {"parameters": {"1": {"slots": [2, 2]}}}})
    with pytest.raises(effects.EffectMapError, match="repeats slot"):
        effects.EffectMap.from_document(payload)


def test_raw_range_must_be_a_valid_pair() -> None:
    payload = document(
        {"1": {"parameters": {"1": {"slots": [1], "raw_min": 9, "raw_max": 8}}}}
    )
    with pytest.raises(effects.EffectMapError, match="exceeds raw_max"):
        effects.EffectMap.from_document(payload)

    payload = document(
        {"1": {"parameters": {"1": {"slots": [1], "raw_min": 1, "raw_max": None}}}}
    )
    with pytest.raises(effects.EffectMapError, match="raw_max"):
        effects.EffectMap.from_document(payload)


def test_missing_type_refuses_rather_than_guessing() -> None:
    mapping = effects.EffectMap.from_document(document())
    with pytest.raises(effects.EffectTypeNotMeasured, match="not in the measured map"):
        mapping.param_slot(2, 1)
    with pytest.raises(effects.EffectTypeNotMeasured, match="refusing to guess"):
        mapping.param_slot(0, 1)


def test_missing_parameter_refuses_rather_than_falling_back() -> None:
    mapping = effects.EffectMap.from_document(document())
    with pytest.raises(
        effects.EffectParameterNotMeasured, match="no measured parameter"
    ):
        mapping.param_slot(1, 3)


@pytest.mark.parametrize("logical", [0, 9, -1])
def test_logical_parameter_must_be_one_through_eight(logical: int) -> None:
    mapping = effects.EffectMap.from_document(document())
    with pytest.raises(effects.EffectParameterNotMeasured, match=r"1\.\.8"):
        mapping.param_slot(1, logical)


def test_an_empty_slot_list_refuses_instead_of_inventing_a_slot() -> None:
    payload = document({"1": {"parameters": {"1": {"slots": []}}}})
    mapping = effects.EffectMap.from_document(payload)
    with pytest.raises(effects.EffectMapError, match="0 slots"):
        mapping.param_slot(1, 1)


def test_an_ambiguous_multi_slot_measurement_refuses_to_pick() -> None:
    payload = document({"1": {"parameters": {"1": {"slots": [2, 3]}}}})
    mapping = effects.EffectMap.from_document(payload)
    with pytest.raises(effects.EffectMapError, match="2 slots"):
        mapping.param_slot(1, 1)


def test_load_map_accepts_an_explicit_path(tmp_path: Path) -> None:
    path = write_map(tmp_path / "measured.json", document())
    mapping = effects.load_map(path)
    assert mapping.param_slot(31, 8) == 12


def test_through_loads_with_no_parameters_and_still_refuses() -> None:
    mapping = effects.EffectMap.from_document(document({"0": {"parameters": {}}}))
    assert mapping.measured_type(0).parameters == ()
    with pytest.raises(effects.EffectParameterNotMeasured):
        mapping.param_slot(0, 1)
