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

"""A25: export/send/store UI.

A reusable Textual :class:`ModalScreen` for choosing an export target and
output file.  This screen performs no I/O and builds no protocol bytes: it
collects the output path and dismisses an :class:`ExportRequest`; the caller
reads records through the shared bridge, re-emits frames with
:func:`tg500.messages.bulk_dump` and writes the file.  Export is read-only;
the *send* and *store* actions in the app are the gated writes (armed
``SessionGate`` + full safety backup + read-back + undo inverse).  Shared
legend; no native ``Footer``; no port is opened by this screen.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Static

from tg500ed.ui.legend import Legend

__all__ = ["EXPORT_HINTS", "ExportRequest", "ExportScreen"]

#: The screen's own key hints (shared legend; no native Footer).
EXPORT_HINTS: tuple[str, ...] = (
    "⏎ export",
    "esc cancel",
    "q cancel",
)

#: Cancel note shown when nothing was written.
_NOT_SENT = "nothing written"


@dataclass(frozen=True)
class ExportRequest:
    """What to export and where to write it."""

    output: str
    bank_key: str = ""
    slot: int = 0
    whole_bank: bool = False


class ExportScreen(ModalScreen[ExportRequest | None]):
    """Ask for an output path; dismiss ``ExportRequest`` or ``None``."""

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("escape", "cancel", "Cancel", show=True),
        Binding("q", "cancel", "Cancel", show=True),
    ]

    CSS = """
    ExportScreen { align: center middle; }
    #export-dialog { width: 72; height: auto; padding: 1 2; border: round $panel; }
    #export-title { text-style: bold; }
    #export-info { height: auto; padding: 1 0; }
    #export-status { height: auto; padding: 1 0 0 0; }
    """

    def __init__(  # noqa: PLR0913
        self,
        *,
        title: str = "Export",
        info: str = "",
        suggested_output: str = "export.syx",
        bank_key: str = "",
        slot: int = 0,
        whole_bank: bool = False,
    ) -> None:
        super().__init__()
        self._title_text = str(title)
        self._info = str(info)
        self._suggested_output = str(suggested_output)
        self._bank_key = str(bank_key)
        self._slot = int(slot)
        self._whole_bank = bool(whole_bank)

    @property
    def title_text(self) -> str:
        return self._title_text

    def compose(self) -> ComposeResult:
        with Vertical(id="export-dialog"):
            yield Static(self._title_text, id="export-title")
            if self._info:
                yield Static(self._info, id="export-info")
            yield Input(value=self._suggested_output, id="export-output")
            yield Static("", id="export-status")
            yield Legend(EXPORT_HINTS, cap=10)

    def on_mount(self) -> None:
        try:
            self.query_one("#export-output", Input).focus()
        except Exception:  # pragma: no cover - defensive
            pass

    def say(self, message: str) -> None:
        """One sentence on this screen's own status line."""
        try:
            self.query_one("#export-status", Static).update(message)
        except Exception:  # pragma: no cover - the screen closed under us
            return

    def on_input_submitted(self, message: Input.Submitted) -> None:
        output = (message.value or "").strip()
        if not output:
            self.say(f"no output path; {_NOT_SENT}")
            return
        self.dismiss(
            ExportRequest(
                output=output,
                bank_key=self._bank_key,
                slot=self._slot,
                whole_bank=self._whole_bank,
            )
        )

    def action_cancel(self) -> None:
        """Cancel; nothing is written."""
        self.dismiss(None)
