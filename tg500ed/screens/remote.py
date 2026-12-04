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

"""A24: remote panel — the twelve panel switches.

A reusable Textual :class:`ModalScreen` listing the twelve panel switches
(``tg500.messages.PANEL_SWITCHES`` / ``PANEL_SWITCH_LABELS``, the same table
``tg500cli switch`` uses).  Choosing a switch calls ``on_press(number)``;
the caller sends the gated panel sequence
(:func:`tg500.messages.panel_switch_frames`): press, release, then EXIT
(SW12) press+release to cancel any dialog.  No protocol bytes are built
here; no port is opened by this screen; a locked write gate sends nothing
(enforced by the caller).  Shared legend; no native ``Footer``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static

from tg500 import messages
from tg500ed.ui.legend import Legend

__all__ = ["PANEL_SWITCH_COUNT", "RemotePanelScreen", "RemoteScreen"]

#: How many panel switches the panel has.
PANEL_SWITCH_COUNT = len(messages.PANEL_SWITCHES)

#: The screen's own key hints (shared legend; no native Footer).
REMOTE_HINTS: tuple[str, ...] = (
    "↑↓ move",
    "⏎ press",
    "esc close",
    "q close",
)

#: Cancel/refusal note shown when nothing was sent.
_NOT_SENT = "nothing sent"


class RemoteScreen(ModalScreen[None]):
    """Remote panel modal: one row per panel switch; press sends via caller."""

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("escape", "close", "Close", show=True),
        Binding("q", "close", "Close", show=True),
        Binding("backspace", "close", "Back", show=True),
        Binding("enter", "press", "Press", show=True),
    ]

    CSS = """
    RemoteScreen { align: center middle; }
    #remote-dialog { width: 72; height: 80%; padding: 1 2; border: round $panel; }
    #remote-title { text-style: bold; }
    #remote-status { height: auto; padding: 1 0 0 0; }
    DataTable { height: 1fr; }
    """

    def __init__(  # noqa: PLR0913
        self,
        *,
        on_press: Callable[[int], Any] | None = None,
        title: str = "Remote panel",
        name: str = "Remote",
        hint: str = "",
        switches: tuple[str, ...] | None = None,
        labels: tuple[str, ...] | None = None,
    ) -> None:
        super().__init__(name=name)
        self._on_press = on_press
        self._title_text = str(title)
        self._hint = str(hint)
        self._switches = (
            tuple(switches) if switches is not None else messages.PANEL_SWITCHES
        )
        self._labels = (
            tuple(labels) if labels is not None else messages.PANEL_SWITCH_LABELS
        )

    # --- layout ---------------------------------------------------------

    @property
    def title_text(self) -> str:
        return self._title_text

    def compose(self) -> ComposeResult:
        with Vertical(id="remote-dialog"):
            yield Static(self._title_text, id="remote-title")
            if self._hint:
                yield Static(self._hint, id="remote-hint")
            yield DataTable(id="remote-table", cursor_type="row")
            yield Static("", id="remote-status")
            yield Legend(REMOTE_HINTS, cap=10)

    def on_mount(self) -> None:
        table = self.query_one("#remote-table", DataTable)
        try:
            table.add_column("#")
            table.add_column("Switch")
            table.add_column("Label")
        except Exception:  # pragma: no cover - already mounted
            pass
        for number, name in enumerate(self._switches):
            label = self._labels[number] if number < len(self._labels) else ""
            table.add_row(str(number), name, label)
        try:
            table.focus()
        except Exception:  # pragma: no cover - defensive
            pass

    # --- helpers --------------------------------------------------------

    def say(self, message: str) -> None:
        """One sentence on this screen's own status line."""
        try:
            self.query_one("#remote-status", Static).update(message)
        except Exception:  # pragma: no cover - the screen closed under us
            return

    def selected_switch(self) -> int | None:
        """The 0-based panel number on the cursor row, if any."""
        try:
            table = self.query_one("#remote-table", DataTable)
        except Exception:  # pragma: no cover - defensive
            return None
        row = table.cursor_row
        if row is None or not (0 <= row < len(self._switches)):
            return None
        return row

    # --- actions --------------------------------------------------------

    def action_close(self) -> None:
        """Close/back."""
        self.dismiss(None)

    def action_press(self) -> None:
        """Press the switch on the cursor row (caller sends it, gated)."""
        number = self.selected_switch()
        if number is None:
            self.say(f"no switch selected; {_NOT_SENT}")
            return
        name = self._switches[number]
        label = self._labels[number] if number < len(self._labels) else ""
        if self._on_press is None:
            self.say(f"{name} ({label}): no write path; {_NOT_SENT}")
            return
        result = self._on_press(number)
        # A callback may return a status string (sent/refused); show it.
        if isinstance(result, str) and result:
            self.say(result)
        else:
            self.say(f"pressed {name} ({label}); EXIT/cancel sent")


# Friendly alias matching the sibling naming.
RemotePanelScreen = RemoteScreen
