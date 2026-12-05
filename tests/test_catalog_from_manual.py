# ruff: noqa: E501 -- the fixture keeps the manual's column layout
"""The manual parser turns the printed voice/performance tables into entries."""

from __future__ import annotations

from tools.catalog_from_manual import build_catalog, parse_manual

SAMPLE = """\
■ Voice List
● Preset Voice Lists 1             ● Preset Voice Lists 2          ● Preset Voice Lists 3
 No.    Voice Name   No.    Voice Name    No.    Voice Name    No.    Voice Name    No.    Voice Name   No.    Voice Name
 00    AP Grand      32    BR Tpts        00    Fl Lip        32    KY Hrpsi       00    SC Digi2      32    SE Pops
 01    AP Chors      33    BR TpSfz       01    Fl Sitar      33    KY Acrdn       01    SC Digi3      33    SE Rain
 62    SP Nehan      63    DR Kit         62    SP Mello      63    DR Zones      62    SP Nasty      63    DR GMIDI

● Preset Performance Lists 1       ● Preset Performance Lists 2   ● Internal Performance Lists
 No.    Voice Name   No.    Voice Name     No.    Voice Name     No.       Voice Name    No.    Voice Name    No.    Voice Name
 00    CO Dream      32    CO Jazzr        00    CO Ncert        32       CO Gospl       00    CO Aster       32    SP Atrio
 01    KY Piano      33    OR Gimme        01    KY Loud         33       OR Cheap       01    AP Piano       33    SC Woody
"""


def test_parse_preset_voice_banks() -> None:
    parsed = parse_manual(SAMPLE)
    assert parsed["pre1-voices"][0] == "AP Grand"
    assert parsed["pre1-voices"][1] == "AP Chors"
    assert parsed["pre1-voices"][32] == "BR Tpts"
    assert parsed["pre2-voices"][0] == "Fl Lip"
    assert parsed["pre3-voices"][0] == "SC Digi2"
    assert parsed["pre3-voices"][33] == "SE Rain"


def test_parse_preset_performances() -> None:
    parsed = parse_manual(SAMPLE)
    assert parsed["pre1-performances"][0] == "CO Dream"
    assert parsed["pre2-performances"][1] == "KY Loud"


def test_internal_names_are_opt_in() -> None:
    assert "int1-performances" not in parse_manual(SAMPLE)
    with_internal = parse_manual(SAMPLE, include_internal=True)
    assert with_internal["int1-performances"][0] == "CO Aster"
    assert with_internal["int1-performances"][32] == "SP Atrio"


def test_build_catalog_skips_slot_63_of_voice_banks() -> None:
    parsed = parse_manual(SAMPLE)
    built = build_catalog(parsed, source="sample")
    assert built.name("pre1-voices", 0) == "AP Grand"
    assert built.name("pre1-voices", 62) == "SP Nehan"
    # Voice banks have 63 slots (000..062); slot 63 is the drum kit.
    assert built.name("pre1-voices", 63) is None
    # The voice list's slot 63 is the drum kit, stored in the sibling bank.
    assert built.name("pre1-drum", 0) == "DR Kit"
    assert built.name("pre1-performances", 0) == "CO Dream"
