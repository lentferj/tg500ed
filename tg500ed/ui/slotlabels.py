# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Browser-style slot ids and source-provenance labels.

Pure string helpers shared by the mapping, review, fence and report
screens.  They deliberately take plain strings (and a duck-typed record)
and import nothing from the app or the TUI framework, so every screen
renders the same slot name the browser shows: ``I2-05``, ``I1P-03``,
``M-02``, ``I1-63`` for a drum voice.
"""

from __future__ import annotations

__all__ = ["bank_prefix", "slot_id", "source_label"]


def bank_prefix(key: str, kind: str) -> str:
    """The compact bank id in the browser's slot column.

    ``key`` is a bank key such as ``"int2-voices"`` or ``"multi"`` and
    ``kind`` is the bank kind.  The group letter comes from the key head
    before the first ``-``: ``int`` -> ``I``, ``pre`` -> ``P`` and
    ``card`` -> ``C``; any other head falls back to its first letter,
    upper-cased (``"multi"`` -> ``M``, ``"setup"`` -> ``S``).  Only the
    trailing digit of the head is kept, so ``int1`` -> ``I1`` and a drum
    bank such as ``int1-drum`` keeps its voice bank's prefix ``I1``.
    Performances get a trailing ``P`` so ``I1P-00`` is never mistaken
    for voice ``I1-00``.
    """
    head = str(key or "").split("-", 1)[0]
    if head.startswith("int"):
        group = "I"
    elif head.startswith("pre"):
        group = "P"
    elif head.startswith("card"):
        group = "C"
    else:
        group = (head[:1] or "?").upper()
    number = head[-1] if head[-1:].isdigit() else ""
    suffix = "P" if str(kind or "") == "performance" else ""
    return f"{group}{number}{suffix}"


def slot_id(key: str, kind: str, number: int) -> str:
    """``I1-00``-style identifier for one slot of a bank.

    This is the same rendering as the browser's ``_slot_id`` for every
    real bank: the bank prefix plus the zero-padded memory number, e.g.
    ``slot_id("int2-voices", "voice", 5) == "I2-05"``.  Drum banks keep
    their voice bank's prefix, so ``("int1-drum", "drum", 63)`` renders
    ``"I1-63"``; ``"multi"`` renders ``"M-02"``-style ids and ``"setup"``
    renders ``"S-00"``.
    """
    return f"{bank_prefix(key, kind)}-{number:02d}"


def source_label(record: object) -> str:
    """Where ``record`` came from, as a short provenance label.

    ``record`` is a :class:`tg500.importer.SourceRecord`-like object;
    its ``source_bank``, ``mn`` and ``index`` attributes are read with
    :func:`getattr` so any duck-typed record works.  The rules, in order:

    * Stored-slot rule: when ``source_bank`` is set and ``mn`` is not
      ``None``, render ``"{source_bank} {mn:02d}"`` -- the slot the
      record occupied inside its source bank.
    * Library-root rule: when ``source_bank`` is set but ``mn`` is
      ``None`` (library roots carry the record kind as ``source_bank``
      and have no memory number), fall back to the record's 0-based
      file ``index``: ``"{source_bank} {index:02d}"``.
    * File-position rule: otherwise there is no source bank to name, so
      render the 1-based position in the file: ``"#{index + 1}"``.
    """
    source_bank = getattr(record, "source_bank", None)
    mn = getattr(record, "mn", None)
    index = getattr(record, "index", 0) or 0
    if source_bank and mn is not None:
        return f"{source_bank} {mn:02d}"
    if source_bank:
        return f"{source_bank} {index:02d}"
    return f"#{index + 1}"
