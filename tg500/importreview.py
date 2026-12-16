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

"""Classify one import assignment before anything is sent.

This module is pure: no MIDI, no files, no UI.  Given an assignment and
what the destination slot currently holds, :func:`classify` returns
exactly one of five states, so a caller can show the same review rows
before opening a port that a later write phase will act on.

The states exist so that the consequential cases cannot be mistaken for
harmless ones:

* ``unassigned`` -- there is no destination slot, so nothing may be
  written for this record;
* ``refused`` -- the caller already knows the record may not go into
  the slot, and carries the reason verbatim;
* ``identical`` -- the destination already holds these exact bytes, so
  writing them would change nothing and the step is skipped;
* ``overwrite`` -- writing would replace a slot whose current name
  looks like a real program, which the user must be warned about;
* ``write`` -- writing lands in an empty slot.

Identical is decided by byte equality, not by name: two records with
different names can still be the same bytes, and renaming a record
does not make rewriting it necessary.

Duplicate slot numbers are not this module's concern.  Classifying
each assignment independently keeps collision handling with the
caller that owns the assignment, rather than inventing a second
policy here.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

__all__ = [
    "ReviewCounts",
    "ReviewStep",
    "classify",
    "holds_named_program",
    "summarise",
]


def holds_named_program(name: str) -> bool:
    """Whether ``name`` looks like a named program worth warning about.

    This is a name-based heuristic: it decides whether a differing
    write is shown as an ``overwrite`` or quietly as a ``write`` into
    an empty slot.  A blank name, or the factory ``INIT`` placeholder
    (exactly ``INIT``, or ``INIT `` followed by more text, matched
    case-insensitively after stripping), is not a named program.  The
    prefix is bounded by a single space, so ``INITIAL PATCH`` is a
    named program: ``INITIAL`` is not ``INIT ``.

    Anything else is a named program, including the unknown-name
    sentinels ``?`` and ``unknown``.  That is conservative: when the
    current name cannot be read well enough to tell, the write is
    still presented as overwriting something.
    """
    stripped = name.strip()
    if not stripped:
        return False
    upper = stripped.upper()
    return not (upper == "INIT" or upper.startswith("INIT "))


@dataclass(frozen=True)
class ReviewStep:
    """One record's classification against its destination slot."""

    index: int
    name: str
    bank: str
    slot: int
    state: str
    reason: str
    replaces: str
    payload: bytes


@dataclass(frozen=True)
class ReviewCounts:
    """How many steps fall into each review state."""

    writes: int = 0
    overwrites: int = 0
    identical: int = 0
    refused: int = 0
    unassigned: int = 0

    @property
    def total(self) -> int:
        """The total number of counted steps."""
        return (
            self.writes
            + self.overwrites
            + self.identical
            + self.refused
            + self.unassigned
        )


def classify(  # noqa: PLR0913 - one keyword per assignment/destination fact
    *,
    index: int,
    name: str,
    bank: str,
    slot: int,
    payload: bytes,
    current: bytes | None,
    current_name: str,
    assigned: bool = True,
    refused_reason: str = "",
) -> ReviewStep:
    """Classify one assignment against the destination slot's contents.

    An unassigned record is never written, whatever else is known about
    it.  A non-empty ``refused_reason`` is carried verbatim, because
    the caller that refused the record owns the wording of why.  Next,
    byte equality wins over every name-based rule: if the destination
    already holds these exact bytes the step is ``identical`` even
    when the current name looks like a real program, because writing
    identical bytes would change nothing.  A missing current payload
    (``current is None``) is never identical, not even against an empty
    payload, because there is no held record the bytes could match.

    Only then does the current name separate ``overwrite`` (a named
    program per :func:`holds_named_program`) from ``write`` into an
    empty slot.  ``replaces`` is always ``current_name``: whichever
    state results, the caller still needs to name what the slot held.
    """
    payload_bytes = bytes(payload)
    if not assigned:
        state = "unassigned"
        reason = "unassigned"
    elif refused_reason:
        state = "refused"
        reason = refused_reason
    elif current is not None and payload_bytes == bytes(current):
        state = "identical"
        reason = f"slot {slot} already holds an identical record; nothing to write"
    elif holds_named_program(current_name):
        state = "overwrite"
        reason = f"will overwrite slot {slot} ({current_name})"
    else:
        state = "write"
        reason = f"writes into empty slot {slot}"
    return ReviewStep(
        index=index,
        name=name,
        bank=bank,
        slot=slot,
        state=state,
        reason=reason,
        replaces=current_name,
        payload=payload_bytes,
    )


def summarise(steps: Iterable[ReviewStep]) -> ReviewCounts:
    """Fold steps into per-state counts, accepting any iterable.

    An empty iterable folds to zero counts.  A step in a state outside
    the five-value vocabulary raises :class:`ValueError` rather than
    being silently dropped, because a count that drops a step would
    report a total smaller than the selection it claims to summarise.
    """
    writes = 0
    overwrites = 0
    identical = 0
    refused = 0
    unassigned = 0
    for step in steps:
        if step.state == "write":
            writes += 1
        elif step.state == "overwrite":
            overwrites += 1
        elif step.state == "identical":
            identical += 1
        elif step.state == "refused":
            refused += 1
        elif step.state == "unassigned":
            unassigned += 1
        else:
            raise ValueError(f"unknown review state {step.state!r}")
    return ReviewCounts(
        writes=writes,
        overwrites=overwrites,
        identical=identical,
        refused=refused,
        unassigned=unassigned,
    )
