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

When the app also supplies a write target ``(fmt, mt, mn)``, the page becomes
editable: ``+``/``-`` step the focused parameter inside its encoded range,
``enter`` commits the whole record through the shared
:class:`~tg500.undo.WriteSession` (armed gate, fresh backup, read-back and a
kept undo inverse), ``u`` undoes the last commit, ``r`` reverts unsaved edits
and ``w`` arms the app's gate.  Without a target every page stays a viewer.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.coordinate import Coordinate
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static

from tg500 import dumps, messages, model
from tg500.undo import WriteSession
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
        Binding("plus", "bump_up", "+1", show=True),
        Binding("equals", "bump_up", "+1", show=False),
        Binding("minus", "bump_down", "-1", show=True),
        Binding("enter", "commit", "Save", show=True),
        Binding("r", "revert", "Revert", show=True),
        Binding("u", "undo_edit", "Undo", show=True),
        Binding("w", "arm_write", "Arm write", show=True),
        Binding("n", "edit_name", "Name", show=True),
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
        target: tuple[str, int, int] | None = None,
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
        #: ``(fmt, mt, mn)`` of the stored record this page edits, or ``None``
        #: for a viewer (import preview, effects map, demo without a unit).
        self.target = target
        self._baseline: bytes | None = None
        self._edited: bytearray | None = None
        self._dirty = False
        self._seed_buffer()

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

    @property
    def editable(self) -> bool:
        """True when this page can change its stored record.

        Editing the buffer needs only a target; committing additionally needs
        the shared :class:`WriteSession`, checked again in ``action_commit``.
        """
        return self.target is not None

    def _seed_buffer(self) -> None:
        """Copy the record payload into the edit buffer (never into the unit)."""
        if self.target is None:
            return
        sd = self.screen_data
        raw = getattr(sd, "data", None) if sd is not None else None
        if raw is None:
            raw = self._data
        if raw is None:
            return
        try:
            self._baseline = bytes(raw)
            self._edited = bytearray(raw)
            self._dirty = False
        except Exception:
            self._baseline = None
            self._edited = None

    def _sync_data(self) -> None:
        """Show the edit buffer (or read-back) on the holder."""
        sd = self.screen_data
        if sd is None or self._edited is None:
            return
        try:
            sd.data = bytes(self._edited)
        except Exception:
            pass

    def _status(self, text: str) -> None:
        try:
            self.query_one("#editor-status", Static).update(str(text))
        except Exception:
            pass

    def _set_cell(self, row: int, value: Any) -> None:
        try:
            table = self.query_one("#editor-table", DataTable)
            table.update_cell_at(Coordinate(row, 1), str(value), update_width=False)
        except Exception:
            pass

    def _current_binding(self) -> tuple[int, Any] | None:
        if not self.editable or self._edited is None:
            return None
        sd = self.screen_data
        bindings = list(getattr(sd, "bindings_list", ()) or ())
        if not bindings:
            return None
        try:
            row = self.query_one("#editor-table", DataTable).cursor_row
        except Exception:
            return None
        if not isinstance(row, int) or not 0 <= row < len(bindings):
            return None
        return row, bindings[row]

    def _bump(self, delta: int) -> None:
        current = self._current_binding()
        if current is None:
            if not self.editable:
                self._status("this page is read-only; no write target")
            return
        row, binding = current
        name = getattr(binding, "display_name", None) or binding.param.name
        try:
            low = getattr(binding, "low", None)
            high = getattr(binding, "high", None)
            if low is None or high is None:
                low, high = model.scheme_range(binding.encoding, binding.param.bits)
            value = int(binding.get(self._edited))
            value = min(high, max(low, value + delta))
            binding.set(self._edited, value)
        except Exception as exc:
            self._status(f"cannot change {name}: {exc}")
            return
        self._dirty = True
        self._sync_data()
        self._set_cell(row, value)
        self._status(f"{name} = {value} (unsaved; enter saves, r reverts)")

    def action_bump_up(self) -> None:
        self._bump(1)

    def action_bump_down(self) -> None:
        self._bump(-1)

    def action_commit(self) -> None:
        """``enter``: write the edited record through the shared session."""
        if not self.editable or self.target is None:
            self._status("this page is read-only; no write target")
            return
        if not self.armed:
            self._status("write gate is not armed; press w to take a backup first")
            return
        session = self.session
        if not isinstance(session, WriteSession):  # pragma: no cover - guarded above
            self._status("no shared write session; nothing sent")
            return
        fmt, mt, mn = self.target
        try:
            record = dumps.parse_dump(
                messages.bulk_dump(0, fmt, mt, mn, bytes(self._edited or b""))
            )
        except Exception as exc:
            self._status(f"cannot build the record: {exc}; nothing sent")
            return
        try:
            written = session.write(
                record, action=f"edit {self.title_text} mt={mt} mn={mn}"
            )
        except Exception as exc:
            explain = getattr(self.app, "_write_failure", None)
            text = explain(exc) if callable(explain) else str(exc)
            self._status(f"save failed: {text}; the previous record stays undoable")
            return
        self._edited = bytearray(written.data)
        self._baseline = bytes(written.data)
        self._dirty = False
        self._sync_data()
        self._fill_table()
        self._status(
            f"saved {self.title_text} mt={mt} mn={mn:03d}; read-back verified; "
            "u undoes it"
        )

    def action_revert(self) -> None:
        """``r``: drop unsaved edits, back to the record as opened/saved."""
        if self.target is None:
            self._status("this page is read-only")
            return
        if self._baseline is None:
            self._status("nothing to revert to")
            return
        self._edited = bytearray(self._baseline)
        self._dirty = False
        self._sync_data()
        self._fill_table()
        self._status("reverted to the last read record")

    def action_undo_edit(self) -> None:
        """``u``: undo the most recent gated write through the shared log."""
        session = self.session
        if not isinstance(session, WriteSession):
            self._status("undo: no shared write session")
            return
        try:
            entry = session.undo()
        except Exception as exc:
            self._status(f"undo failed: {exc}")
            return
        if entry is None:
            self._status("undo: nothing to undo")
            return
        self._edited = bytearray(entry.before.data)
        self._baseline = bytes(entry.before.data)
        self._dirty = False
        self._sync_data()
        self._fill_table()
        self._status(f"undid {entry.action}; restored the previous record")

    def action_arm_write(self) -> None:
        """``w``: arm the app's shared gate (fresh full backup) in place."""
        action = getattr(self.app, "action_arm_write", None)
        if callable(action):
            action()
        self._status("write gate armed" if self.armed else "write gate is still locked")

    @property
    def current_name(self) -> str:
        """The record's eight-character name, decoded from the edit buffer."""
        if self._edited is None:
            return ""
        try:
            return dumps.decode_name(bytes(self._edited[dumps.NAME_SLICE]))
        except Exception:
            return ""

    def action_edit_name(self) -> None:
        """``n``: rename the record (bulk bytes 73..80), then save with enter."""
        buffer = self._edited
        if self.target is None or buffer is None:
            self._status("this page is read-only; no record name")
            return
        from vinsynlib.ui.prompt import PromptScreen

        def apply(value: str | None) -> None:
            if value is None:
                return
            name = str(value)[: dumps.NAME_LENGTH]
            try:
                encoded = dumps.encode_name(name)
            except ValueError as exc:
                self._status(f"name refused: {exc}")
                return
            buffer[dumps.NAME_SLICE] = encoded
            self._dirty = True
            self._sync_data()
            self._status(f"name = {name!r} (unsaved; enter saves, r reverts)")

        self.app.push_screen(
            PromptScreen("Name (up to 8 characters):", self.current_name),
            apply,
        )

    def compose(self) -> ComposeResult:
        yield Static(self.title_text, id="editor-title")
        yield DataTable(id="editor-table", cursor_type="row")
        yield Static("", id="editor-status")
        hints: tuple[str, ...]
        if self.target is not None:
            hints = (
                "esc close",
                "⌫ close",
                "+/- value",
                "enter save",
                "r revert",
                "u undo",
                "w arm",
                "n name",
                "] page",
                "[ page",
            )
        else:
            hints = ("esc close", "q close", "⌫ close", "] page", "[ page")
        yield Legend(hints, cap=10)

    def on_mount(self) -> None:
        table = self.query_one("#editor-table", DataTable)
        try:
            table.add_column("Parameter")
            table.add_column("Value")
        except Exception:
            pass
        if self._edited is None:
            self._seed_buffer()
        self._sync_data()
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
        if self._dirty:
            self._page_status("save (enter) or revert (r) before changing page")
            return
        self._page_index = (self._page_index + delta) % len(self._pages)
        try:
            self.screen_data = self._page_loader(self._pages[self._page_index])
        except Exception as exc:
            self._page_status(f"page failed: {exc}")
            return
        self._baseline = None
        self._edited = None
        if self.target is not None:
            self._seed_buffer()
        self._sync_data()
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
