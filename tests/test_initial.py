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

"""The documented initial records: real chart values, not zero-filled data."""

from __future__ import annotations

import pytest

from tg500 import dumps, initial, model

# Values below are read from E1 pp. 283-293; they are the reason the module
# exists.  They are deliberately a small sample of every chart.


def test_initial_voice_uses_the_documented_values() -> None:
    record = initial.initial_record(dumps.VOICE)

    assert record.fmt == dumps.FMT_VOICE
    assert len(record.data) == 206
    assert record.name == "Init Vce"
    assert model.VOICE_BINDINGS.get(record.data, "voice_total_level") == 127
    assert model.VOICE_BINDINGS.get(record.data, "volume_low_limit") == 0
    assert model.VOICE_BINDINGS.get(record.data, "effect_mode") == 2
    assert model.VOICE_BINDINGS.get(record.data, "effect1_type") == 6


def test_initial_performance_uses_the_documented_values() -> None:
    record = initial.initial_record(dumps.PERFORMANCE)

    assert record.fmt == dumps.FMT_PERF
    assert len(record.data) == 256
    assert record.name == "InitPerf"
    common = model.PERF_BINDINGS[0]
    assert common.get(record.data, "performance_total_level") == 80
    assert common.get(record.data, "effect1_type") == 6
    for layer in (1, 2, 3, 4):
        assert model.PERF_BINDINGS[layer].get(record.data, "layer_volume") == 127


def test_initial_multi_uses_the_documented_values() -> None:
    record = initial.initial_record(dumps.MULTI)

    assert record.fmt == dumps.FMT_MULTI
    assert len(record.data) == 254
    assert record.name == "Init Mlt"
    assert model.MULTI_BINDINGS[0].get(record.data, "effect1_type") == 6
    assert model.MULTI_BINDINGS[1].get(record.data, "inst_volume") == 127
    assert model.MULTI_BINDINGS[16].get(record.data, "inst_voice_number") == 63


@pytest.mark.parametrize(
    ("kit", "name", "wave_number", "volume", "effect1_type"),
    [
        ("kit", "DR Kit", 156, 120, 6),
        ("zones", "DR Zones", 151, 127, 47),
        ("gmidi", "DR GMIDI", 151, 127, 47),
        ("efect", "DR Efect", 145, 127, 6),
    ],
)
def test_initial_drum_kits_use_the_documented_values(
    kit: str,
    name: str,
    wave_number: int,
    volume: int,
    effect1_type: int,
) -> None:
    record = initial.initial_record(dumps.DRUM, kit=kit)

    assert record.fmt == dumps.FMT_DRUM
    assert len(record.data) == 675
    assert record.name == name
    assert model.DRUM_BINDINGS[0].get(record.data, "effect1_type") == effect1_type
    key = model.DRUM_BINDINGS[36]
    assert key.get(record.data, "wave_number") == wave_number
    assert key.get(record.data, "volume") == volume


def test_initial_setup_is_refused() -> None:
    with pytest.raises(ValueError, match="no documented initial setup"):
        initial.initial_record(dumps.SETUP)


def test_initial_kit_names_are_refused() -> None:
    with pytest.raises(ValueError, match="drum kit"):
        initial.initial_record(dumps.DRUM, kit="nope")


def test_initial_drum_key_is_refused() -> None:
    """An unknown drum key number is refused."""
    with pytest.raises(ValueError, match="drum key"):
        initial.initial_record(dumps.DRUM, kit="kit", key=999)


class TestDrumKitBoundaries:
    """All four drum kits at every key boundary (36, 84, and a middle key)."""

    @pytest.mark.parametrize("kit", ["kit", "zones", "gmidi", "efect"])
    def test_drum_kit_key_36_lower_boundary(self, kit: str) -> None:
        record = initial.initial_record(dumps.DRUM, kit=kit, key=36)
        assert record.fmt == dumps.FMT_DRUM
        assert len(record.data) == 675
        # Key 36 is the first valid drum key
        key_table = model.DRUM_BINDINGS[36]
        assert key_table.get(record.data, "wave_number") >= 0
        assert key_table.get(record.data, "volume") >= 0

    @pytest.mark.parametrize("kit", ["kit", "zones", "gmidi", "efect"])
    def test_drum_kit_key_84_upper_boundary(self, kit: str) -> None:
        record = initial.initial_record(dumps.DRUM, kit=kit, key=84)
        assert record.fmt == dumps.FMT_DRUM
        assert len(record.data) == 675
        # Key 84 is the last valid drum key
        key_table = model.DRUM_BINDINGS[84]
        assert key_table.get(record.data, "wave_number") >= 0
        assert key_table.get(record.data, "volume") >= 0

    @pytest.mark.parametrize("kit", ["kit", "zones", "gmidi", "efect"])
    def test_drum_kit_key_60_middle_boundary(self, kit: str) -> None:
        record = initial.initial_record(dumps.DRUM, kit=kit, key=60)
        assert record.fmt == dumps.FMT_DRUM
        assert len(record.data) == 675
        # Key 60 (Middle C) is a valid middle key
        key_table = model.DRUM_BINDINGS[60]
        assert key_table.get(record.data, "wave_number") >= 0
        assert key_table.get(record.data, "volume") >= 0


class TestInitialRecordRefusals:
    """Refusal paths for unknown kind/kit/key."""

    def test_unknown_kind_is_refused(self) -> None:
        with pytest.raises(ValueError, match="unknown initial record kind"):
            initial.initial_record("notakind")

    def test_unknown_drum_kit_is_refused(self) -> None:
        with pytest.raises(ValueError, match="drum kit"):
            initial.initial_record(dumps.DRUM, kit="unknown")

    def test_unknown_drum_key_is_refused(self) -> None:
        with pytest.raises(ValueError, match="drum key"):
            initial.initial_record(dumps.DRUM, kit="kit", key=35)  # Below range
        with pytest.raises(ValueError, match="drum key"):
            initial.initial_record(dumps.DRUM, kit="kit", key=85)  # Above range
        with pytest.raises(ValueError, match="drum key"):
            initial.initial_record(dumps.DRUM, kit="kit", key=999)  # Way out

    def test_setup_kind_is_refused(self) -> None:
        with pytest.raises(ValueError, match="no documented initial setup"):
            initial.initial_record(dumps.SETUP)


class TestBindingTableDecodesCleanly:
    """A record whose binding table decodes cleanly for every kind."""

    def test_voice_binding_table_decodes_all_set_fields(self) -> None:
        record = initial.initial_record(dumps.VOICE)
        table = model.VOICE_BINDINGS
        # All fields we set in initial_record should decode cleanly
        assert table.get(record.data, "voice_total_level") == 127
        assert table.get(record.data, "volume_low_limit") == 0
        assert table.get(record.data, "effect_mode") == 2
        assert table.get(record.data, "effect1_type") == 6
        assert table.get(record.data, "effect2_type") == 57
        assert table.get(record.data, "effect_send_level") == 127
        assert table.get(record.data, "effect1_level_a") == 100
        assert table.get(record.data, "effect2_level_b") == 100

    def test_performance_binding_table_decodes_all_set_fields(self) -> None:
        record = initial.initial_record(dumps.PERFORMANCE)
        common = model.PERF_BINDINGS[0]
        assert common.get(record.data, "performance_total_level") == 80
        assert common.get(record.data, "effect_mode") == 2
        assert common.get(record.data, "effect1_type") == 6
        assert common.get(record.data, "effect2_type") == 57
        assert common.get(record.data, "effect1_level_a") == 100
        assert common.get(record.data, "effect2_level_b") == 100
        for layer in (1, 2, 3, 4):
            assert model.PERF_BINDINGS[layer].get(record.data, "layer_volume") == 127

    def test_multi_binding_table_decodes_all_set_fields(self) -> None:
        record = initial.initial_record(dumps.MULTI)
        table0 = model.MULTI_BINDINGS[0]
        assert table0.get(record.data, "effect_mode") == 2
        assert table0.get(record.data, "effect1_type") == 6
        assert table0.get(record.data, "effect2_type") == 57
        assert table0.get(record.data, "effect1_level_a") == 100
        assert table0.get(record.data, "effect2_level_b") == 100
        assert model.MULTI_BINDINGS[1].get(record.data, "inst_volume") == 127
        assert model.MULTI_BINDINGS[16].get(record.data, "inst_voice_number") == 63

    @pytest.mark.parametrize("kit", ["kit", "zones", "gmidi", "efect"])
    def test_drum_binding_table_decodes_all_set_fields(self, kit: str) -> None:
        record = initial.initial_record(dumps.DRUM, kit=kit, key=36)
        common = model.DRUM_BINDINGS[0]
        _kit_name, _page, effect1_type, wave_number, volume = initial._DRUM_KITS[kit]
        assert common.get(record.data, "effect1_type") == effect1_type
        key_table = model.DRUM_BINDINGS[36]
        assert key_table.get(record.data, "wave_number") == wave_number
        assert key_table.get(record.data, "volume") == volume
