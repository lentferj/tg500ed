# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""One status palette for the TUI: orange attention, red refusal.

A status line is either ordinary, a transient operation the user should
notice (connecting, scanning, reading, resolving, importing, probing), or a
refusal/failure.  The screens share this classifier so the same sentence is
coloured the same way everywhere; each screen only supplies the CSS for the
``attention`` and ``refused`` classes.
"""

from __future__ import annotations

__all__ = ["ATTENTION_WORDS", "WARNING_WORDS", "status_class"]

#: Work is in progress; the user should not think the app is idle.
ATTENTION_WORDS: tuple[str, ...] = (
    "connecting",
    "scanning",
    "reading",
    "reloading",
    "loading",
    "importing",
    "resolving",
    "probing",
    "preparing",
    "writing",
    "taking",
    "checking",
    "cancelling",
    "please wait",
    "still resolving",
    "found ",
)

#: Something was refused or failed; this is the red alarm.
WARNING_WORDS: tuple[str, ...] = (
    "refused",
    "failed",
    "failure",
    "error",
    "locked",
    "offline",
    "cannot",
    "no tg500 answered",
    "protect is on",
    "bulkpr is on",
    "bulk writes are ignored",
    "mismatch",
    "timeout",
    "not ready",
    "not armed",
)


def status_class(
    text: str,
    *,
    refused: bool = False,
    attention: bool = False,
) -> str:
    """Return ``"refused"``, ``"attention"`` or ``""`` for a status line.

    Explicit flags win over the wording so a caller can force a red refusal
    or an orange operation.  Otherwise a refusal word is checked first: a
    sentence such as "import refused: reading ..." must stay red.
    """
    if refused:
        return "refused"
    if attention:
        return "attention"
    lowered = str(text).lower()
    if any(word in lowered for word in WARNING_WORDS):
        return "refused"
    if any(word in lowered for word in ATTENTION_WORDS):
        return "attention"
    return ""
