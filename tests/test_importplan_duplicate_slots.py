# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""Duplicate target slots: proposals avoid them, explicit plans refuse them."""

from __future__ import annotations

from dataclasses import replace

import pytest

from tests.test_importplan_proposals import make_source, tg500_bank, voice
from tg500 import banks, importplan


def _records() -> tuple:
    return (
        voice("A", 0, "int1"),
        voice("B", 1, "int1"),
        voice("C", 0, "int2"),
        voice("D", 1, "int2"),
    )


def test_propose_whole_multi_bank_source_has_no_shared_slot() -> None:
    proposal = importplan.propose_whole(_records(), tg500_bank("int1-voices"))

    slots = [slot for _position, slot in proposal.pairs]
    assert len(slots) == 4
    assert len(set(slots)) == 4
    assert proposal.unplaced == 0
    assert proposal.pairs[:2] == ((0, 0), (1, 1))
    # Colliding records fall back to the next free slot after the cursor.
    assert slots[2:] == [2, 3]


def test_propose_whole_collision_skips_used_slots_and_overflows() -> None:
    tiny = replace(tg500_bank("int1-voices"), count=3, first=0)
    records = (
        voice("A", 2, "int1"),
        voice("B", 2, "int2"),
        voice("C", 2, "int3"),
        voice("D", 2, "int4"),
    )
    proposal = importplan.propose_whole(records, tiny)

    # The cursor sits past slot 2, so every collision overflows.
    assert proposal.pairs == ((0, 2),)
    assert proposal.unplaced == 3


def test_plan_single_refuses_duplicate_slots() -> None:
    records = _records()
    planner = importplan.Planner(
        make_source(*records), importplan.Destination.from_profile(banks.TG500, {})
    )
    with pytest.raises(importplan.PlanError, match="slot 5"):
        planner.plan_single([("int1", 0), ("int2", 0)], "int1-voices", slots=[5, 5])


def test_plan_single_distinct_slots_still_plans() -> None:
    planner = importplan.Planner(
        make_source(*_records()),
        importplan.Destination.from_profile(banks.TG500, {}),
    )
    plan = planner.plan_single([("int1", 0), ("int2", 0)], "int1-voices", slots=[5, 6])
    assert [step.target.slot for step in plan.steps] == [5, 6]
