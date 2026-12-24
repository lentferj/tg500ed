# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Modal "resolving the import plan" popup.

Reading every destination bank and resolving dependencies can take several
seconds.  The main status line is too easy to miss, so the planning phase
gets its own modal with a spinner and a line the worker can update.  It is
dismissed by the app immediately before the plan screen opens, or on failure
before the red status.
"""

from __future__ import annotations

from vinsynlib.ui.busy import BusyScreen

__all__ = ["ImportPlanningScreen"]


class ImportPlanningScreen(BusyScreen):
    """Show that the import plan is being resolved."""

    prefix = "import-planning"

    def __init__(self, message: str = "Resolving the import plan ...") -> None:
        # Esc is not swallowed because it must reach the app, which cancels
        # the destination read (``Tg500edApp.on_key``); ``q`` and ``w`` still
        # stop here so neither can quit or start a write underneath.
        super().__init__(
            message,
            title="Import",
            waiting="Still resolving the destination banks; please wait ...",
            swallow=("q", "w"),
        )
