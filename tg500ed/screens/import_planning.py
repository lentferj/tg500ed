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

from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import LoadingIndicator, Static

from tg500ed.ui.legend import Legend

__all__ = ["ImportPlanningScreen"]


class ImportPlanningScreen(ModalScreen[None]):
    """Show that the import plan is being resolved."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "wait", "Please wait"),
        Binding("q", "wait", "Please wait"),
        # Consume ``w``: falling through to the app would take a full safety
        # backup while the plan is still being resolved.
        Binding("w", "wait", "Please wait"),
    ]

    CSS = """
    ImportPlanningScreen { align: center middle; }
    #import-planning-dialog {
        width: 68; height: auto; padding: 1 2; border: thick $accent;
    }
    #import-planning-title { height: auto; text-style: bold; }
    #import-planning-spinner { height: 3; }
    #import-planning-status { height: auto; color: $text-muted; }
    #import-planning-status.attention {
        background: $warning; color: #101010; text-style: bold;
    }
    #import-planning-status.refused {
        background: $error; color: $text; text-style: bold;
    }
    """

    def __init__(self, message: str = "Resolving the import plan ...") -> None:
        super().__init__()
        self._message = str(message)

    def compose(self) -> ComposeResult:
        with Vertical(id="import-planning-dialog"):
            yield Static("Import", id="import-planning-title")
            yield LoadingIndicator(id="import-planning-spinner")
            yield Static(
                self._message,
                id="import-planning-status",
                classes="attention",
                markup=False,
            )
            yield Legend(("please wait",), cap=10)

    def set_message(self, text: str) -> None:
        self._message = str(text)
        try:
            self.query_one("#import-planning-status", Static).update(self._message)
        except Exception:
            pass

    def action_wait(self) -> None:
        self.set_message("Still resolving the destination banks; please wait ...")
