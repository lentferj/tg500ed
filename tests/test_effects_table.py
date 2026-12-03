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

import re

import pytest

from tg500 import effects


def test_e1_prints_ninety_one_types_numbered_zero_through_ninety() -> None:
    assert effects.TYPE_COUNT == 91
    assert len(effects.EFFECT_TYPES) == 91
    assert [effect.number for effect in effects.EFFECT_TYPES] == list(range(91))


def test_every_type_has_eight_numbered_slots() -> None:
    for effect in effects.EFFECT_TYPES:
        assert len(effect.parameters) == effects.SLOT_COUNT == 8
        assert [parameter.number for parameter in effect.parameters] == list(
            range(1, 9)
        )


def test_every_type_name_is_unique() -> None:
    names = [effect.name for effect in effects.EFFECT_TYPES]
    assert len(names) == len(set(names))


def test_through_has_no_editable_slots() -> None:
    through = effects.effect_type(0)
    assert through.name == "Through"
    assert through.editable is False
    assert all(parameter.reserved for parameter in through.parameters)
    assert all(parameter.name == "—" for parameter in through.parameters)
    assert all(parameter.range == "—" for parameter in through.parameters)


def test_rev_hall1_matches_the_printed_table() -> None:
    effect = effects.effect_type(1)
    assert effect.name == "Rev. Hall1"
    assert effect.parameter_names == (
        "Rev.Time [s]",
        "High",
        "Dffusion",
        "Density",
        "ER/Rev [%]",
        "Low Gain [dB]",
        "Hi Gain [dB]",
        "LPF [kHz]",
    )
    assert effect.parameter(1).range == "0.3 ~ 30.0s"
    assert effect.parameter(1).qe is True
    assert effect.parameter(3).qe is False
    assert effect.parameter(8).range == "1.0 ~ 16.0kHz, thru"
    assert effect.parameter(8).qe is True


def test_rev_hall2_differs_from_hall1_in_the_documented_slots() -> None:
    hall1 = effects.effect_type(1)
    hall2 = effects.effect_type(2)
    assert hall2.parameter(4).name == "Init Dly [ms]"
    assert hall2.parameter(4).range == "0 ~ 150ms"
    assert hall2.parameter(5).name == "Rev. Dly [ms]"
    assert hall2.parameter(5).range == "0 ~ 100ms"
    assert hall1.parameter(4).name == "Density"


def test_room_types_share_the_heading_and_the_table() -> None:
    # E1 groups 03-05 and 06-07 under single headings; 09-12 under another.
    room = effects.effect_type(3)
    for number in (4, 5):
        assert effects.effect_type(number).parameters == room.parameters
    stage = effects.effect_type(6)
    for number in (7,):
        assert effects.effect_type(number).parameters == stage.parameters
    canyon = effects.effect_type(11)
    for number in (9, 10, 12):
        assert effects.effect_type(number).parameters == canyon.parameters


def test_rev_whroom_and_tunnel_keep_their_own_names() -> None:
    assert effects.effect_type(9).name == "Rev. WhRoom"
    assert effects.effect_type(10).name == "Rev. Tunnel"
    assert effects.effect_type(11).name == "Rev. Canyon"
    assert effects.effect_type(12).name == "Rev. Basmnt"


def test_delay_types_keep_the_comma_in_their_printed_names() -> None:
    assert effects.effect_type(17).name == "Dly L, R"
    assert effects.effect_type(18).name == "Dly L, C, R"
    assert effects.effect_type(17).parameter(7).name == "FB High"
    assert effects.effect_type(18).parameter(4).name == "FB Sync"


def test_early_reflection_type_range_is_not_truncated() -> None:
    expected = "Smll, Lrge, Rnd, Rvrs, Plte, Sprg"
    for number, slot in ((13, 1), (14, 1), (52, 5)):
        parameter = effects.effect_type(number).parameter(slot)
        assert parameter.name == "Type"
        assert parameter.range == expected


def test_aural_exciter_marks_its_four_unused_slots_reserved() -> None:
    effect = effects.effect_type(23)
    assert effect.name == "Aural Exc."
    assert [parameter.reserved for parameter in effect.parameters] == [
        False,
        False,
        False,
        False,
        True,
        True,
        True,
        True,
    ]
    assert effect.parameter(1).name == "HPF [kHz]"
    assert effect.parameter(4).name == "Init Dly [ms]"


def test_reserved_slot_in_the_middle_does_not_shift_the_later_rows() -> None:
    # 43, 65 and 75 print a dash at slot 3; 4..8 keep their printed names.
    for number in (43, 65, 75):
        effect = effects.effect_type(number)
        assert effect.parameter(3).reserved is True
        assert effect.parameter(3).name == "—"
        assert effect.parameter(4).name == "Hi Gain [dB]"
        assert effect.parameter(4).reserved is False


def test_cascade_delay_to_reverb_matches_the_printed_table() -> None:
    effect = effects.effect_type(31)
    assert effect.name == "Dly → Rev"
    assert effect.parameter_names == (
        "L Dly [ms]",
        "R Dly [ms]",
        "FB Gain [%]",
        "Rev.Time [s]",
        "High",
        "ER/Rev [%]",
        "LPF [kHz]",
        "Rev Lvl [%]",
    )
    assert effect.parameter(1).range == "0 ~ 400ms"
    assert effect.parameter(4).qe is False
    assert effect.parameter(8).qe is True


def test_sym_and_pha_has_its_own_rows_not_a_voice_list() -> None:
    effect = effects.effect_type(89)
    assert effect.name == "Sym & Pha"
    assert effect.parameter_names == (
        "Mod.Freq [Hz]",
        "Mod.Dpth [%]",
        "Init Dly [ms]",
        "Hi Gain [dB]",
        "Mod.Freq [Hz]",
        "Mod.Dpth [%]",
        "Mod.Dly [ms]",
        "Hi Gain [dB]",
    )
    assert effect.parameter(7).range == "0.1 ~ 5.0ms"
    assert effect.parameter(7).qe is True
    assert "Piano" not in effect.parameter_names


def test_pha_and_pha_matches_the_final_printed_type() -> None:
    effect = effects.effect_type(90)
    assert effect.name == "Pha & Pha"
    assert effect.parameter(3).name == "Mod.Dly [ms]"
    assert effect.parameter(7).name == "Mod.Dly [ms]"
    assert effect.parameter(7).range == "0.1 ~ 5.0ms"
    assert effect.parameter(2).qe is True


def test_dly_and_dly_keeps_the_manuals_hi_gain_percent_spelling() -> None:
    # E1's slot 4 prints "Hi Gain [%]" with a dB range; slot 8 is the
    # correctly labelled twin.  The transcription preserves both.
    effect = effects.effect_type(72)
    assert effect.parameter(4).name == "Hi Gain [%]"
    assert effect.parameter(4).range == "-12 ~ +12dB"
    assert effect.parameter(8).name == "Hi Gain [dB]"


def test_editable_rows_have_a_name_and_a_range() -> None:
    for effect in effects.EFFECT_TYPES:
        for parameter in effect.parameters:
            assert parameter.name
            assert parameter.range
            if parameter.reserved:
                assert parameter.name == "—"
                assert parameter.range == "—"
                assert parameter.qe is False
            else:
                assert parameter.name != "—"
                assert parameter.range != "—"


def test_ranges_have_no_column_merge_artifacts() -> None:
    for effect in effects.EFFECT_TYPES:
        for parameter in effect.parameters:
            assert parameter.range == parameter.range.strip()
            if parameter.reserved:
                continue
            assert " ." not in parameter.range
            assert re.search(r"\S~|~\S", parameter.range) is None
            assert not parameter.range.endswith(",")


def test_every_effect_except_through_has_an_editable_slot() -> None:
    for effect in effects.EFFECT_TYPES:
        assert effect.editable is (effect.number != 0)


def test_effect_type_lookup_rejects_unknown_numbers() -> None:
    for number in (-1, 91, 100):
        with pytest.raises(KeyError, match="unknown effect type"):
            effects.effect_type(number)


def test_parameter_lookup_rejects_slots_outside_one_through_eight() -> None:
    effect = effects.effect_type(1)
    for number in (0, 9, -1):
        with pytest.raises(KeyError, match="effect parameter"):
            effect.parameter(number)


def test_effect_parameter_helper_combines_both_lookups() -> None:
    parameter = effects.effect_parameter(31, 4)
    assert parameter.name == "Rev.Time [s]"
    assert parameter.range == "0.3 ~ 30.0s"
    with pytest.raises(KeyError):
        effects.effect_parameter(91, 1)
