# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The TG500 status palette: the shared classifier plus TG500 refusal phrases.

The classifier and its device-neutral word lists are ``vinsynlib.ui.status``:
a status line is either ordinary, a transient operation the user should
notice, or a refusal/failure.  This module adds the TG500's own refusal
phrases and binds them into the warning words, so every screen keeps calling
``status_class(text)`` unchanged.  Each screen supplies the CSS for the
``attention`` and ``refused`` classes.
"""

from __future__ import annotations

from vinsynlib.ui import status as _shared
from vinsynlib.ui.status import ATTENTION_WORDS

__all__ = [
    "ATTENTION_WORDS",
    "TG500_WARNING_WORDS",
    "WARNING_WORDS",
    "status_class",
]

#: The unit's own refusals, which the shared list leaves to each project.
TG500_WARNING_WORDS: tuple[str, ...] = (
    "no tg500 answered",
    "protect is on",
    "bulkpr is on",
    "bulk writes are ignored",
)

#: The shared refusal words plus the TG500's own refusals.
WARNING_WORDS: tuple[str, ...] = (*_shared.WARNING_WORDS, *TG500_WARNING_WORDS)


def status_class(
    text: str,
    *,
    refused: bool = False,
    attention: bool = False,
) -> str:
    """Return ``"refused"``, ``"attention"`` or ``""`` for a status line."""
    return _shared.status_class(
        text,
        refused=refused,
        attention=attention,
        warning_words=WARNING_WORDS,
    )
