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
from textual.containers import Vertical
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
            documented_range = getattr(binding, "documented_range", None)
            if callable(documented_range):
                documented = documented_range()
                if documented is not None:
                    low, high = documented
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

        # Check if the undone record matches this editor's target.
        before = entry.before
        target_matches = False
        if self.target is not None:
            try:
                before_target = (before.fmt, before.mt, before.mn)
                target_matches = before_target == self.target
            except Exception:
                # before has no target fields; treat as non-matching.
                target_matches = False

        if target_matches:
            self._edited = bytearray(before.data)
            self._baseline = bytes(before.data)
            self._dirty = False
            self._sync_data()
            self._fill_table()
            self._status(f"undid {entry.action}; restored the previous record")
        else:
            # The undo happened on a different record; this editor is unchanged.
            self._status(
                f"undid {entry.action} on a different record; this editor is unchanged"
            )

    def action_arm_write(self) -> None:
        """``w``: arm the app's shared gate (fresh full backup) in place."""

        def report() -> None:
            self._status(
                "write gate armed" if self.armed else "write gate is still locked"
            )

        arm = getattr(self.app, "arm_write_with_popup", None)
        if callable(arm):
            arm(report)
            return
        action = getattr(self.app, "action_arm_write", None)
        if callable(action):
            action()
        report()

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
        try:
            table = self.query_one("#editor-table", DataTable)
        except Exception:
            # A subclass with its own layout (the import preview) owns its
            # table and columns; Textual calls both MRO handlers, so the
            # generic one must stand down rather than query a missing node.
            return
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
    """Import preview: the source records and the target hand-off.

    This is deliberately not the generic editor table.  An import carries a
    list of source records -- one per voice/performance/etc. -- and the useful
    facts are the source slot/bank, the name, the kind and the target choice.
    The app still owns the target prompt, the armed ``SessionGate``, the
    safety backup, the shared ``WriteSession`` read-back and the undo inverse;
    this screen only presents the source and calls the app's callback.
    """

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("escape", "close", "Close", show=True),
        Binding("q", "close", "Close", show=True),
        Binding("backspace", "close", "Back", show=True),
        Binding("w", "arm_write", "Arm write", show=True),
        Binding("i", "write_import", "Map / write", show=True),
    ]

    CSS = """
    ImportPreviewScreen { align: center middle; }
    #import-preview {
        width: 100; height: 85%; max-height: 92%;
        padding: 1 2; border: round $panel;
    }
    #import-preview-title { height: auto; text-style: bold; }
    #import-preview-summary {
        height: auto; color: $text-muted; padding: 0 0 1 0;
    }
    #import-preview-table { height: 1fr; }
    #import-preview-detail {
        height: 3; padding: 0 1; border-top: solid $panel;
    }
    #import-preview-status { height: auto; color: $warning; }
    """

    def __init__(
        self,
        screen: Any = None,
        *,
        on_write: Callable[[], Any] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(screen, **kwargs)
        self._on_write = on_write

    # --- layout ---------------------------------------------------------

    def compose(self) -> ComposeResult:
        with Vertical(id="import-preview"):
            yield Static(self.title_text, id="import-preview-title")
            yield Static("", id="import-preview-summary", markup=False)
            yield DataTable(
                id="import-preview-table",
                cursor_type="row",
                zebra_stripes=True,
            )
            yield Static("", id="import-preview-detail", markup=False)
            yield Static("", id="import-preview-status", markup=False)
            yield Legend(
                ("↑↓ move", "i map/write", "w arm", "esc close"),
                cap=10,
            )

    def on_mount(self) -> None:
        table = self.query_one("#import-preview-table", DataTable)
        for column in ("#", "Source", "Name", "Kind", "Target", "Action"):
            table.add_column(column)
        self._fill_preview()
        try:
            table.focus()
        except Exception:
            pass

    # --- data -----------------------------------------------------------

    def _records(self) -> list[Any]:
        sd = self.screen_data
        if sd is None:
            return []
        try:
            return list(getattr(sd, "records", ()) or ())
        except Exception:
            return []

    def _source(self) -> Any:
        return getattr(self.screen_data, "source", None)

    def _source_slot(self, record: Any, index: int) -> str:
        bank = getattr(record, "source_bank", None)
        number = getattr(record, "mn", None)
        if bank:
            if isinstance(number, int):
                return f"{bank}:{number:03d}"
            return str(bank)
        slot = getattr(record, "index", index)
        return f"{slot:03d}" if isinstance(slot, int) else str(slot)

    def _summary_text(self) -> str:
        source = self._source()
        sd = self.screen_data
        path = (
            getattr(source, "path", None)
            or getattr(sd, "file", None)
            or getattr(sd, "path", None)
            or "(no path)"
        )
        container = getattr(source, "container", "?")
        records = self._records()
        parts = [str(path), str(container), f"{len(records)} record(s)"]
        try:
            kinds = getattr(source, "kinds", None)
            if callable(kinds):
                kinds = kinds()
            if kinds:
                parts.append("kinds: " + ", ".join(str(kind) for kind in kinds))
        except Exception:
            pass
        banks = sorted(
            {
                str(record.source_bank)
                for record in records
                if getattr(record, "source_bank", None)
            }
        )
        if banks:
            parts.append("source banks: " + ", ".join(banks))
        return " · ".join(parts)

    def _fill_preview(self) -> None:
        try:
            table = self.query_one("#import-preview-table", DataTable)
        except Exception:
            return
        table.clear()
        records = self._records()
        source = self._source()
        is_g01 = str(getattr(source, "container", "")) == "g01"
        for index, record in enumerate(records):
            table.add_row(
                str(index),
                self._source_slot(record, index),
                str(getattr(record, "name", record)),
                str(getattr(record, "kind", "")),
                "choose with i",
                "bank?" if is_g01 else "ready",
            )
        try:
            self.query_one("#import-preview-summary", Static).update(
                self._summary_text()
            )
        except Exception:
            pass
        if not records:
            self._say("no records in this file")
        else:
            self._show_detail(0)
        if is_g01:
            self._say("G01: press i to choose a source bank, then the target")
        else:
            self._say("press i to choose the target bank/slot; w arms the gate")

    def _show_detail(self, index: int) -> None:
        records = self._records()
        if not (0 <= index < len(records)):
            return
        record = records[index]
        raw = getattr(record, "raw", b"") or b""
        fmt = getattr(record, "fmt", "") or "?"
        mt = getattr(record, "mt", None)
        mn = getattr(record, "mn", None)
        text = (
            f"{self._source_slot(record, index)}  {getattr(record, 'name', record)!r}"
            f"  {getattr(record, 'kind', '?')}  fmt {fmt}"
            f"  mt {mt if mt is not None else '-'}  mn {mn if mn is not None else '-'}"
            f"  {len(raw)} byte(s)"
        )
        try:
            self.query_one("#import-preview-detail", Static).update(text)
        except Exception:
            pass

    def _say(self, text: str) -> None:
        try:
            self.query_one("#import-preview-status", Static).update(str(text))
        except Exception:
            pass

    # --- events / actions ----------------------------------------------

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.data_table.id == "import-preview-table":
            self._show_detail(event.cursor_row)

    def action_arm_write(self) -> None:
        """``w``: arm the app's shared gate without leaving the preview."""

        def report() -> None:
            self._say("write gate armed" if self.armed else "write gate locked")

        arm = getattr(self.app, "arm_write_with_popup", None)
        if callable(arm):
            arm(report)
            return
        action = getattr(self.app, "action_arm_write", None)
        if callable(action):
            action()
        report()

    def action_write_import(self) -> None:
        if self._on_write is None:
            self._say("import: no write path")
            return
        self._on_write()


# Aliases for callers/tests that use a different spelling.
EditorModal = EditorScreen
DataclassScreen = EditorScreen
GenericEditorScreen = EditorScreen
ScreenEditor = EditorScreen
ModalEditorScreen = EditorScreen
