# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""A reusable Textual screen that renders a screen dataclass.

The 22 ``*Screen`` classes under :mod:`tg500ed.screens` are lightweight
holders exposing ``rows()``/``values()``.  This module turns any of them into
a real, pushable Textual :class:`ModalScreen` with a title, a close/back
binding and the shared legend.
"""

from __future__ import annotations

from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static

from tg500ed.ui.legend import Legend

__all__ = [
    "DataclassScreen",
    "EditorModal",
    "EditorScreen",
    "GenericEditorScreen",
]


class EditorScreen(ModalScreen[None]):
    """Render a screen dataclass's ``rows()``/``values()`` in a table."""

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("escape", "close", "Close", show=True),
        Binding("q", "close", "Close", show=True),
        Binding("backspace", "close", "Back", show=True),
    ]

    CSS = """
    EditorScreen { align: center middle; }
    #editor { width: 80; height: 80%; padding: 1 2; border: round $panel; }
    DataTable { height: 1fr; }
    """

    def __init__(  # noqa: PLR0913
        self,
        screen: Any = None,
        *,
        data: Any = None,
        record: Any = None,
        title: str | None = None,
        gate: Any = None,
        session: Any = None,
        **kwargs: Any,
    ) -> None:
        super().__init__()
        if screen is None and "screen_data" in kwargs:
            screen = kwargs.pop("screen_data")
        self.screen_data = screen
        if self.screen_data is None and (data is not None or record is not None):
            # Accept a bare data/record and wrap nothing; rows() may be empty.
            self.screen_data = None
        self._record = record
        self._data = data
        self._title_override = title
        self.gate = gate
        # The same shared WriteSession as the app; editors never write without
        # an armed gate, a backup, read-back and a kept undo inverse.
        self.session = session

    @property
    def title_text(self) -> str:
        if self._title_override is not None:
            return str(self._title_override)
        sd = self.screen_data
        if sd is not None and hasattr(sd, "title"):
            try:
                return str(sd.title)
            except Exception:
                pass
        if sd is not None and hasattr(sd, "name"):
            try:
                return str(sd.name)
            except Exception:
                pass
        return "Editor"

    @property
    def armed(self) -> bool:
        gate = self.gate
        if gate is None:
            return False
        try:
            return bool(getattr(gate, "armed", False))
        except Exception:
            return False

    def compose(self) -> ComposeResult:
        yield Static(self.title_text, id="editor-title")
        yield DataTable(id="editor-table", cursor_type="row")
        yield Static("", id="editor-status")
        yield Legend(("esc close", "q close"), cap=10)

    def on_mount(self) -> None:
        table = self.query_one("#editor-table", DataTable)
        try:
            table.add_column("Parameter")
            table.add_column("Value")
        except Exception:
            pass
        sd = self.screen_data
        rows: list[Any] = []
        values: list[Any] = []
        if sd is not None and hasattr(sd, "rows"):
            try:
                rows = list(sd.rows())
            except Exception:
                rows = []
        if sd is not None and hasattr(sd, "values"):
            try:
                values = list(sd.values())
            except Exception:
                values = []
        for i, row in enumerate(rows):
            value = values[i] if i < len(values) else ""
            table.add_row(str(row), str(value))
        try:
            table.focus()
        except Exception:
            pass

    def action_close(self) -> None:
        self.dismiss(None)


# Aliases for callers/tests that use a different spelling.
EditorModal = EditorScreen
DataclassScreen = EditorScreen
GenericEditorScreen = EditorScreen
ScreenEditor = EditorScreen
ModalEditorScreen = EditorScreen
