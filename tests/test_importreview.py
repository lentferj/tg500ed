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

"""Synthetic tests for the pure import-review classifier.

Every payload is built in memory.  No MIDI port is opened, no file is
read from the device side, and no UI is constructed: the tests pin
only the mapping from an assignment plus destination bytes/name to
one of the five review states, the bounded ``INIT`` name rule behind
``overwrite`` versus ``write``, and the counts folded from the steps.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from tg500.importreview import (
    ReviewCounts,
    ReviewStep,
    classify,
    holds_named_program,
    summarise,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

#: The complete review-state vocabulary; classify produces nothing else.
STATES = {"unassigned", "write", "overwrite", "identical", "refused"}


def _classify(  # noqa: PLR0913 - mirrors classify, one keyword per fact
    *,
    index: int = 0,
    name: str = "New Voice",
    bank: str = "int1-voices",
    slot: int = 4,
    payload: bytes = b"new-bytes",
    current: bytes | None = b"old-bytes",
    current_name: str = "",
    assigned: bool = True,
    refused_reason: str = "",
) -> ReviewStep:
    return classify(
        index=index,
        name=name,
        bank=bank,
        slot=slot,
        payload=payload,
        current=current,
        current_name=current_name,
        assigned=assigned,
        refused_reason=refused_reason,
    )


# --- holds_named_program -----------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("", False),
        ("   ", False),
        (" \t\n", False),
        ("INIT", False),
        ("init", False),
        ("Init", False),
        ("  INIT  ", False),
        ("INIT VOICE", False),
        ("INIT PERF", False),
        ("init voice", False),
        ("  INIT VOICE  ", False),
        ("INITIAL PATCH", True),
        ("INITPATCH", True),
        ("?", True),
        ("unknown", True),
        ("Unknown", True),
        ("Real Name", True),
    ],
)
def test_holds_named_program(name: str, expected: bool) -> None:
    assert holds_named_program(name) is expected


# --- classify: field preservation --------------------------------------------


def test_classify_preserves_assignment_fields() -> None:
    step = _classify(
        index=7,
        name="Incoming",
        bank="int2-voices",
        slot=42,
        payload=b"incoming-bytes",
        current=b"held-bytes",
        current_name="Held Name",
    )
    assert step.index == 7
    assert step.name == "Incoming"
    assert step.bank == "int2-voices"
    assert step.slot == 42
    assert step.payload == b"incoming-bytes"
    assert step.replaces == "Held Name"


# --- classify: unassigned -----------------------------------------------------


def test_unassigned_when_not_assigned() -> None:
    step = _classify(assigned=False, current_name="Real Name")
    assert step.state == "unassigned"
    assert step.reason == "unassigned"
    assert step.replaces == "Real Name"


def test_unassigned_wins_over_identical_and_refusal() -> None:
    # With no destination slot there is nothing to compare bytes
    # against and nothing a refusal could refuse: unassigned first.
    identical = _classify(
        assigned=False,
        payload=b"same",
        current=b"same",
        current_name="Real Name",
    )
    assert identical.state == "unassigned"
    refused = _classify(
        assigned=False,
        refused_reason="slot out of range",
        current_name="Real Name",
    )
    assert refused.state == "unassigned"
    assert refused.reason == "unassigned"


# --- classify: refused ---------------------------------------------------------


def test_refused_reason_carried_verbatim() -> None:
    step = _classify(
        refused_reason="slot 4 is outside the bank",
        current_name="Real Name",
    )
    assert step.state == "refused"
    assert step.reason == "slot 4 is outside the bank"
    assert step.replaces == "Real Name"


def test_refused_wins_over_identical_and_overwrite() -> None:
    identical = _classify(
        refused_reason="wrong kind for the bank",
        payload=b"same",
        current=b"same",
        current_name="Real Name",
    )
    assert identical.state == "refused"
    assert identical.reason == "wrong kind for the bank"
    overwrite = _classify(
        refused_reason="wrong kind for the bank",
        current_name="Real Name",
    )
    assert overwrite.state == "refused"
    assert overwrite.reason == "wrong kind for the bank"


def test_empty_refused_reason_is_not_a_refusal() -> None:
    step = _classify(refused_reason="", current_name="INIT VOICE")
    assert step.state == "write"


# --- classify: identical -------------------------------------------------------


def test_identical_when_bytes_match_but_names_differ() -> None:
    step = _classify(
        name="Incoming Name",
        payload=b"same-bytes",
        current=b"same-bytes",
        current_name="Different Held Name",
    )
    assert step.state == "identical"
    assert "4" in step.reason
    assert step.replaces == "Different Held Name"


def test_identical_when_current_name_is_a_named_program() -> None:
    # Bytes win: holding the exact record is identical even though the
    # slot's name would otherwise make a differing write an overwrite.
    step = _classify(
        payload=b"same-bytes",
        current=b"same-bytes",
        current_name="Real Name",
    )
    assert step.state == "identical"


def test_one_changed_byte_is_not_identical() -> None:
    named = _classify(
        payload=b"aaab",
        current=b"aaaa",
        current_name="Real Name",
    )
    assert named.state == "overwrite"
    empty = _classify(
        payload=b"aaab",
        current=b"aaaa",
        current_name="INIT VOICE",
    )
    assert empty.state == "write"


# --- classify: overwrite -------------------------------------------------------


@pytest.mark.parametrize("current_name", ["Real Name", "?", "unknown", "INITIAL PATCH"])
def test_overwrite_when_slot_holds_a_named_program(
    current_name: str,
) -> None:
    step = _classify(
        payload=b"new-bytes",
        current=b"old-bytes",
        current_name=current_name,
    )
    assert step.state == "overwrite"
    assert current_name in step.reason
    assert step.replaces == current_name


# --- classify: write -----------------------------------------------------------


def test_write_into_empty_slot_when_current_is_none() -> None:
    step = _classify(current=None, current_name="")
    assert step.state == "write"
    assert "empty slot" in step.reason
    assert "4" in step.reason
    assert step.replaces == ""


@pytest.mark.parametrize(
    "current_name", ["", "   ", "INIT", "init", "INIT VOICE", "INIT PERF"]
)
def test_write_when_current_name_is_not_a_named_program(
    current_name: str,
) -> None:
    step = _classify(
        payload=b"new-bytes",
        current=b"old-bytes",
        current_name=current_name,
    )
    assert step.state == "write"
    assert "empty slot" in step.reason
    assert step.replaces == current_name


def test_empty_slot_is_never_identical() -> None:
    # current=None means no held record exists to match, even against
    # an empty payload.
    empty_payload = _classify(payload=b"", current=None, current_name="")
    assert empty_payload.state == "write"
    named_payload = _classify(payload=b"anything", current=None, current_name="")
    assert named_payload.state == "write"


# --- state vocabulary ------------------------------------------------------------


def test_state_vocabulary_is_exactly_the_five_states() -> None:
    steps = [
        _classify(assigned=False, current_name="Real Name"),
        _classify(refused_reason="no room in the bank"),
        _classify(payload=b"same", current=b"same", current_name="Real Name"),
        _classify(current_name="Real Name"),
        _classify(current_name="INIT VOICE"),
    ]
    assert {step.state for step in steps} == STATES
    for step in steps:
        assert step.state in STATES
        assert step.replaces is not None


def test_review_step_is_frozen() -> None:
    step = _classify()
    with pytest.raises(FrozenInstanceError):
        step.state = "write"  # type: ignore[misc]


# --- ReviewCounts and summarise --------------------------------------------------


def test_review_counts_defaults_and_total() -> None:
    counts = ReviewCounts()
    assert counts == ReviewCounts(
        writes=0, overwrites=0, identical=0, refused=0, unassigned=0
    )
    assert counts.total == 0
    assert (
        ReviewCounts(writes=2, overwrites=1, identical=3, refused=4, unassigned=5).total
        == 15
    )


def test_summarise_empty_iterable_is_zeroes() -> None:
    counts = summarise([])
    assert counts == ReviewCounts()
    assert counts.total == 0


def test_summarise_folds_any_iterable() -> None:
    steps = [
        _classify(current_name="INIT VOICE"),
        _classify(current_name=""),
        _classify(current_name="Real Name"),
        _classify(payload=b"same", current=b"same", current_name="Real Name"),
        _classify(refused_reason="refused for a reason"),
        _classify(assigned=False, current_name="Real Name"),
        _classify(current_name="?"),
    ]
    counts = summarise(step for step in steps)
    assert counts.writes == 2
    assert counts.overwrites == 2
    assert counts.identical == 1
    assert counts.refused == 1
    assert counts.unassigned == 1
    assert counts.total == len(steps)


def test_summarise_rejects_an_unknown_state() -> None:
    bogus = ReviewStep(
        index=0,
        name="Bogus",
        bank="int1-voices",
        slot=1,
        state="bogus",
        reason="",
        replaces="",
        payload=b"",
    )
    with pytest.raises(ValueError, match="bogus"):
        summarise([bogus])


def test_review_counts_is_frozen() -> None:
    counts = ReviewCounts(writes=1)
    with pytest.raises(FrozenInstanceError):
        counts.writes = 2  # type: ignore[misc]


# --- purity -----------------------------------------------------------------------


def test_module_imports_only_the_standard_library() -> None:
    source = (REPO_ROOT / "tg500" / "importreview.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            roots.add(node.module.split(".")[0])
    assert roots == {"__future__", "collections", "dataclasses"}
    assert roots <= sys.stdlib_module_names


def test_fresh_import_pulls_in_no_forbidden_module() -> None:
    program = (
        "import sys\n"
        "import tg500.importreview\n"
        "forbidden = ('textual', 'rtmidi', 'sqlite3', 'tg500.bridge', 'tg500ed')\n"
        "bad = [m for m in sys.modules if any(\n"
        "    m == f or m.startswith(f + '.') for f in forbidden)]\n"
        "print(bad)\n"
    )
    result = subprocess.run(  # noqa: S603 - fixed interpreter/program, no shell
        [sys.executable, "-c", program],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        shell=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "[]"
