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

"""A reusable Textual screen that renders a screen dataclass.

The 22 ``*Screen`` classes under :mod:`tg500ed.screens` are lightweight
holders exposing ``rows()``/``values()``.  This module turns any of them into
a real, pushable Textual :class:`ModalScreen` with a title, a close/back
binding and the shared legend.  When the app supplies a page list and a
loader, ``[``/``]`` cycle the editor's pages (voice osc/pitch/LFO/..., layer,
part, drum key) without losing the title or the table.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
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
    "ImportPreviewScreen",
]


class EditorScreen(ModalScreen[None]):
    """Render a screen dataclass's ``rows()``/``values()`` in a table."""

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("escape", "close", "Close", show=True),
        Binding("q", "close", "Close", show=True),
        Binding("backspace", "close", "Back (close)", show=True),
        Binding("right_square_bracket", "next_page", "Next page", show=True),
        Binding("left_square_bracket", "prev_page", "Previous page", show=True),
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
        pages: Sequence[Any] | None = None,
        page_loader: Callable[[Any], Any] | None = None,
        page: Any = None,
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
        self._pages = tuple(pages or ())
        self._page_loader = page_loader
        self._page_index = 0
        if page is not None and self._pages:
            try:
                self._page_index = self._pages.index(page)
            except ValueError:
                self._page_index = 0

    @property
    def title_text(self) -> str:
        if self._title_override is not None and not self._pages:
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
        if self._title_override is not None:
            return str(self._title_override)
        return "Editor"

    @property
    def title(self) -> str:
        """Alias matching the ``title`` property on every screen dataclass."""
        return self.title_text

    @title.setter
    def title(self, value: str | None) -> None:
        # Textual's Screen.__init__ assigns ``self.title = self.TITLE``.
        self._title_override = None if value is None else str(value)

    @property
    def pages(self) -> tuple[Any, ...]:
        """The editor's page list (empty when navigation is not supplied)."""
        return self._pages

    @property
    def page(self) -> Any:
        """The page currently shown, or ``None`` for a single-page editor."""
        if not self._pages:
            return None
        return self._pages[self._page_index]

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
        hints = ("esc close", "q close", "⌫ close", "] page", "[ page")
        yield Legend(hints, cap=10)

    def on_mount(self) -> None:
        table = self.query_one("#editor-table", DataTable)
        try:
            table.add_column("Parameter")
            table.add_column("Value")
        except Exception:
            pass
        self._fill_table()
        pending = getattr(self, "_pending_status", "")
        if pending:
            try:
                self.query_one("#editor-status", Static).update(str(pending))
            except Exception:
                pass
        try:
            table.focus()
        except Exception:
            pass

    def _fill_table(self) -> None:
        """Rebuild the table from the current dataclass."""
        try:
            table = self.query_one("#editor-table", DataTable)
        except Exception:
            return
        try:
            table.clear()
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
            self.query_one("#editor-title", Static).update(self.title_text)
        except Exception:
            pass

    def _change_page(self, delta: int) -> None:
        if not self._pages or self._page_loader is None:
            self._page_status("this page has no further pages")
            return
        self._page_index = (self._page_index + delta) % len(self._pages)
        try:
            self.screen_data = self._page_loader(self._pages[self._page_index])
        except Exception as exc:
            self._page_status(f"page failed: {exc}")
            return
        self._fill_table()
        self._page_status(f"page {self._page_index + 1}/{len(self._pages)}")

    def _page_status(self, text: str) -> None:
        try:
            self.query_one("#editor-status", Static).update(text)
        except Exception:
            pass

    def action_next_page(self) -> None:
        self._change_page(1)

    def action_prev_page(self) -> None:
        self._change_page(-1)

    def action_close(self) -> None:
        self.dismiss(None)


class ImportPreviewScreen(EditorScreen):
    """Import preview with one extra action: write the parsed records.

    The screen only invokes the app's callback.  The callback owns the target
    prompt, the armed ``SessionGate``, the safety backup, the shared
    ``WriteSession`` read-back and the undo inverse, so no protocol or write
    logic lives in a screen.
    """

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        *EditorScreen.BINDINGS,
        Binding("w", "arm_write", "Arm write", show=True),
        Binding("i", "write_import", "Write import", show=True),
    ]

    def __init__(
        self,
        screen: Any = None,
        *,
        on_write: Callable[[], Any] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(screen, **kwargs)
        self._on_write = on_write

    def action_arm_write(self) -> None:
        """``w``: arm the app's shared gate without leaving the preview."""
        action = getattr(self.app, "action_arm_write", None)
        if callable(action):
            action()

    def action_write_import(self) -> None:
        if self._on_write is None:
            self._page_status("import: no write path")
            return
        self._on_write()


# Aliases for callers/tests that use a different spelling.
EditorModal = EditorScreen
DataclassScreen = EditorScreen
GenericEditorScreen = EditorScreen
ScreenEditor = EditorScreen
ModalEditorScreen = EditorScreen
