# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Library dedupe screen (sysex library)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static

from tg500ed.ui.legend import Legend


def _literal(text: object) -> str:
    """Pass unit-derived strings through unchanged before Textual markup."""
    return str(text)


def _groups_from(library: Any) -> list[Any]:
    if library is None:
        return []
    try:
        return list(library.duplicate_groups())
    except Exception:
        pass
    for method in ("duplicate_groups", "dedupe_groups", "groups"):
        try:
            attr = getattr(library, method, None)
            if callable(attr):
                return list(attr())
            if attr is not None and not callable(attr):
                return list(attr)
        except Exception:
            continue
    return []


def _records_from(library: Any) -> list[Any]:
    if library is None:
        return []
    for method in ("list_records", "list", "records"):
        try:
            attr = getattr(library, method, None)
            if callable(attr):
                return list(attr())
            if attr is not None and not callable(attr):
                return list(attr)
        except Exception:
            continue
    try:
        return list(library)
    except Exception:
        return []


@dataclass
class LibraryDedupeScreen:
    """Lightweight holder for the library dedupe page."""

    library: Any = None
    db: Any = None
    path: Any = None
    groups: list[Any] = field(default_factory=list)
    records: list[Any] = field(default_factory=list)
    name: str = "Library dedupe"
    bindings_list: list[Any] = field(default_factory=list)

    BINDINGS: ClassVar[list[Any]] = [
        Binding("enter", "dedupe", "Dedupe", show=True),
        Binding("m", "merge", "Merge", show=True),
        Binding("r", "reload", "Reload", show=True),
        Binding("u", "undo", "Undo", show=True),
        Binding("w", "arm_write", "Arm write", show=True),
    ]

    def __post_init__(self) -> None:
        if self.library is None and self.db is not None:
            self.library = self.db
        if self.library is None and self.path is not None:
            try:
                from tg500 import syxdb

                self.library = syxdb.SyxLibrary(str(self.path))
            except Exception:
                self.library = None
        if not self.groups and self.library is not None:
            self.groups = _groups_from(self.library)
        if not self.records and self.library is not None:
            self.records = _records_from(self.library)
        if not self.bindings_list:
            self.bindings_list = (
                list(self.groups) if self.groups else list(self.records)
            )

    @property
    def title(self) -> str:
        return _literal(self.name)

    def rows(self) -> list[str]:
        out: list[str] = []
        for group in self.groups:
            try:
                digest = getattr(group, "digest", None)
                if digest is not None:
                    out.append(_literal(digest))
                    continue
            except Exception:
                pass
            try:
                out.append(_literal(group))
            except Exception:
                out.append(_literal("group"))
        if not out:
            for rec in self.records:
                try:
                    out.append(_literal(getattr(rec, "name", rec)))
                except Exception:
                    out.append(_literal(rec))
        if not out:
            out = [_literal("dedupe")]
        return out

    def values(self) -> list[int]:
        out: list[int] = []
        for group in self.groups:
            try:
                others = getattr(group, "others", None)
                out.append(len(list(others)) if others is not None else 1)
            except Exception:
                out.append(0)
        if not out:
            for rec in self.records:
                try:
                    out.append(int(getattr(rec, "rating", 0)))
                except Exception:
                    out.append(0)
        if not out:
            out = [0]
        return out

    def _literal(self, text: object) -> str:
        return _literal(text)


# --- shared dedupe operations -------------------------------------------------
#
# The sysex library is the shared store; nothing here touches the TG500 unit.
# Grouping, tiering and annotation folding are ``vinsynlib.syxdb``'s; these
# helpers only name the three library operations the task exposes --
# keep-best, merge and discard -- at one call site each.


def duplicate_groups(library: Any) -> list[Any]:
    """Duplicate groups from a library, or ``[]`` when it cannot report."""
    return _groups_from(library)


def keep_best(library: Any, group: Any) -> int:
    """Keep ``group.best``; discard every duplicate, merging annotations.

    Each duplicate is folded into the survivor with
    :meth:`vinsynlib.syxdb.SyxLibrary.discard` ``merge_into=best.id`` (higher
    rating, favourite, tags/note/earlier import where the survivor has none).
    Returns how many duplicate rows were discarded. A refused discard is
    skipped, not fatal; the survivor is never discarded.
    """
    best = getattr(group, "best", None)
    others = getattr(group, "others", None) or ()
    if library is None or best is None:
        return 0
    best_id = getattr(best, "id", None)
    discarded = 0
    for other in others:
        other_id = getattr(other, "id", None)
        if other_id is None or other_id == best_id:
            continue
        try:
            library.discard(other_id, merge_into=best_id)
        except (KeyError, ValueError):
            continue
        discarded += 1
    return discarded


def merge(library: Any, record_id: int, merge_into: int) -> None:
    """Discard ``record_id`` folding its annotations into ``merge_into``."""
    library.discard(record_id, merge_into=merge_into)


def discard(library: Any, record_id: int) -> None:
    """Discard ``record_id`` with no merge; annotations are not folded."""
    library.discard(record_id)


def dedupe(library: Any) -> int:
    """Keep-best + merge every duplicate group; returns rows discarded.

    The same operation the CLI ``db-dedupe`` performs, sharing the library's
    own grouping and merge logic.
    """
    total = 0
    for group in duplicate_groups(library):
        total += keep_best(library, group)
    return total


# --- reachable Textual modal -------------------------------------------------


@dataclass
class _DupRow:
    """One row in the dedupe table: a record inside a duplicate group."""

    group: int
    record: Any
    is_best: bool
    tier: str


class DedupeModal(ModalScreen[None]):
    """Reachable sysex-library dedupe screen (``D``).

    Lists duplicate groups (kind + sound digest, survivor marked, tier shown);
    nothing touches the TG500 unit.  ``k``/``enter`` keep-best (merge every
    duplicate into the survivor), ``m`` merge one duplicate into the survivor,
    ``d`` discard one row without merging; each hard delete asks for a danger
    confirmation.  ``r`` reloads, ``esc``/``q`` closes.  No MIDI port is opened.
    """

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("k", "keep_best", "Keep best", show=True, priority=True),
        Binding("b", "keep_best", "Keep best", show=True, priority=True),
        Binding("enter", "keep_best", "Keep best", show=True, priority=True),
        Binding("m", "merge", "Merge", show=True),
        Binding("d", "discard", "Discard", show=True),
        Binding("r", "reload", "Reload", show=True),
        Binding("escape", "close", "Close", show=True),
        Binding("q", "close", "Close", show=True),
        Binding("backspace", "close", "Back", show=True),
    ]

    CSS = """
    DedupeModal { align: center middle; }
    #dedupe { width: 90; height: 80%; padding: 1 2; border: round $panel; }
    DataTable { height: 1fr; }
    """

    def __init__(
        self,
        library: Any = None,
        *,
        db: Any = None,
        path: Any = None,
        name: str = "Library dedupe",
        **kwargs: Any,
    ) -> None:
        super().__init__()
        if library is None and db is not None:
            library = db
        if library is None and path is not None:
            try:
                from tg500 import syxdb

                library = syxdb.SyxLibrary(str(path))
            except Exception:
                library = None
        self.library = library
        self._name = name
        self._groups: list[Any] = []
        self._rows: list[_DupRow] = []
        self._status = ""

    @property
    def title_text(self) -> str:
        return _literal(self._name)

    def compose(self) -> ComposeResult:
        yield Static(self.title_text, id="dedupe-title")
        yield DataTable(id="dedupe-table", cursor_type="row")
        yield Static("", id="dedupe-status")
        yield Legend(
            (
                "k keep best",
                "m merge",
                "d discard",
                "r reload",
                "esc close",
            ),
            cap=10,
        )

    def on_mount(self) -> None:
        table = self.query_one("#dedupe-table", DataTable)
        try:
            for col in (
                "group",
                "id",
                "kind",
                "name",
                "role",
                "tier",
                "fav",
                "rating",
            ):
                table.add_column(col)
        except Exception:
            pass
        self._reload()
        try:
            table.focus()
        except Exception:
            pass

    # -- data -----------------------------------------------------------------

    def _reload(self) -> None:
        """Recompute duplicate groups and refill the table."""
        self._groups = duplicate_groups(self.library)
        codec = getattr(self.library, "codec", None)
        rows: list[_DupRow] = []
        for index, group in enumerate(self._groups):
            best = getattr(group, "best", None)
            best_id = getattr(best, "id", None)
            pairs: list[tuple[Any, str]] = []
            try:
                if codec is not None and hasattr(group, "with_tiers"):
                    pairs = list(group.with_tiers(codec))
            except (KeyError, ValueError):
                pairs = []
            if not pairs:
                pairs = [(best, "full")]
                pairs.extend(
                    (other, "") for other in (getattr(group, "others", None) or ())
                )
            for record, tier in pairs:
                if record is None:
                    continue
                rows.append(
                    _DupRow(
                        group=index,
                        record=record,
                        is_best=getattr(record, "id", None) == best_id,
                        tier=tier,
                    )
                )
        self._rows = rows
        self._render_table()
        self._set_status(
            "no duplicates"
            if not self._groups
            else f"{len(self._groups)} duplicate group(s); {len(self._rows)} row(s)"
        )

    def _render_table(self) -> None:
        try:
            table = self.query_one("#dedupe-table", DataTable)
        except Exception:
            return
        table.clear()
        for row in self._rows:
            rec = row.record
            table.add_row(
                str(row.group),
                str(getattr(rec, "id", "")),
                _literal(getattr(rec, "kind", "")),
                _literal(getattr(rec, "name", rec)),
                "best" if row.is_best else "dup",
                _literal(row.tier),
                "♥" if getattr(rec, "favourite", False) else "",
                str(getattr(rec, "rating", 0)),
            )

    def _set_status(self, text: str) -> None:
        self._status = text
        try:
            self.query_one("#dedupe-status", Static).update(_literal(text))
        except Exception:
            pass

    def _selected(self) -> _DupRow | None:
        try:
            table = self.query_one("#dedupe-table", DataTable)
            index = table.cursor_row
        except Exception:
            return None
        if index is None or index < 0 or index >= len(self._rows):
            return None
        return self._rows[index]

    def _group_at(self, index: int | None) -> Any | None:
        if index is None or index < 0 or index >= len(self._groups):
            return None
        return self._groups[index]

    # -- operations -----------------------------------------------------------

    def reload(self) -> None:
        """Reload duplicate groups."""
        self._reload()

    def keep_best(self, group_index: int | None = None) -> int:
        """Keep the group's survivor; discard + merge every duplicate."""
        if group_index is None:
            selected = self._selected()
            group_index = selected.group if selected is not None else None
        group = self._group_at(group_index)
        if self.library is None or group is None:
            self._set_status("no duplicate group selected")
            return 0
        count = keep_best(self.library, group)
        self._reload()
        self._set_status(f"keep best: discarded {count} duplicate(s)")
        return count

    def merge(
        self, record_id: int | None = None, merge_into: int | None = None
    ) -> bool:
        """Discard one duplicate merging its annotations into the survivor."""
        selected = self._selected()
        if record_id is None and selected is not None:
            record_id = getattr(selected.record, "id", None)
        if merge_into is None:
            group = self._group_at(selected.group if selected else None)
            merge_into = getattr(getattr(group, "best", None), "id", None)
        if (
            self.library is None
            or record_id is None
            or merge_into is None
            or record_id == merge_into
        ):
            self._set_status("merge: select a duplicate to merge into the survivor")
            return False
        try:
            merge(self.library, record_id, merge_into)
        except (KeyError, ValueError) as exc:
            self._set_status(f"merge refused: {_literal(exc)}")
            return False
        self._reload()
        self._set_status(f"merged row {record_id} into {merge_into}")
        return True

    def discard(self, record_id: int | None = None) -> bool:
        """Discard one row with no merge."""
        selected = self._selected()
        if record_id is None and selected is not None:
            record_id = getattr(selected.record, "id", None)
        if self.library is None or record_id is None:
            self._set_status("discard: no row selected")
            return False
        try:
            discard(self.library, record_id)
        except (KeyError, ValueError) as exc:
            self._set_status(f"discard refused: {_literal(exc)}")
            return False
        self._reload()
        self._set_status(f"discarded row {record_id}")
        return True

    # -- actions --------------------------------------------------------------

    def action_reload(self) -> None:
        self._reload()

    def action_close(self) -> None:
        self.dismiss(None)

    def action_keep_best(self) -> None:
        selected = self._selected()
        group = self._group_at(selected.group if selected else None)
        best = getattr(group, "best", None)
        name = _literal(getattr(best, "name", "?"))
        count = len(getattr(group, "others", None) or ())
        if self.library is None or group is None or count == 0:
            self._set_status("no duplicate group selected")
            return
        group_index = selected.group if selected else None

        def decided(answer: bool | None) -> None:
            if answer:
                self.keep_best(group_index)

        from vinsynlib.ui.confirm import ConfirmScreen

        self.app.push_screen(
            ConfirmScreen(
                f"Keep best row {getattr(best, 'id', '?')} '{name}', "
                f"discard {count} duplicate(s)?",
                confirm="Discard",
                cancel="Keep",
                danger=True,
            ),
            decided,
        )

    def action_merge(self) -> None:
        selected = self._selected()
        if selected is None or selected.is_best:
            self._set_status("merge: select a duplicate, not the survivor")
            return
        record = selected.record
        group = self._group_at(selected.group)
        best = getattr(group, "best", None)
        rid = getattr(record, "id", None)
        best_id = getattr(best, "id", None)

        def decided(answer: bool | None) -> None:
            if answer:
                self.merge(rid, best_id)

        from vinsynlib.ui.confirm import ConfirmScreen

        self.app.push_screen(
            ConfirmScreen(
                f"Merge row {rid} '{_literal(getattr(record, 'name', '?'))}' "
                f"into survivor {best_id}? Annotations are folded in.",
                confirm="Merge",
                cancel="Keep",
                danger=True,
            ),
            decided,
        )

    def action_discard(self) -> None:
        selected = self._selected()
        if selected is None:
            self._set_status("discard: no row selected")
            return
        record = selected.record
        rid = getattr(record, "id", None)

        def decided(answer: bool | None) -> None:
            if answer:
                self.discard(rid)

        from vinsynlib.ui.confirm import ConfirmScreen

        self.app.push_screen(
            ConfirmScreen(
                f"Discard row {rid} '{_literal(getattr(record, 'name', '?'))}'? "
                "This cannot be undone.",
                confirm="Discard",
                cancel="Keep",
                danger=True,
            ),
            decided,
        )


# aliases
LibraryDedupe = LibraryDedupeScreen
LibraryDedupeView = LibraryDedupeScreen
LibraryDedupePage = LibraryDedupeScreen
DedupeScreen = LibraryDedupeScreen
DedupeView = LibraryDedupeScreen
DedupePage = LibraryDedupeScreen
LibraryMerge = LibraryDedupeScreen
MergeScreen = LibraryDedupeScreen
# aliases for the reachable Textual modal
DedupeScreenModal = DedupeModal
LibraryDedupeModal = DedupeModal

__all__ = [
    "DedupeModal",
    "DedupePage",
    "DedupeScreen",
    "DedupeScreenModal",
    "DedupeView",
    "LibraryDedupe",
    "LibraryDedupeModal",
    "LibraryDedupePage",
    "LibraryDedupeScreen",
    "LibraryDedupeView",
    "LibraryMerge",
    "MergeScreen",
    "_literal",
    "dedupe",
    "discard",
    "duplicate_groups",
    "keep_best",
    "merge",
]
