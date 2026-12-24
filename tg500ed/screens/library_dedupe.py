# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Library dedupe screen (sysex library)."""

from __future__ import annotations

import re
import sqlite3
import threading
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.coordinate import Coordinate
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static

from tg500 import similarity, waveassets
from tg500ed.ui.legend import Legend
from vinsynlib.ui.library import (
    PREVIEW_FAILED,
    PREVIEW_MISMATCH,
    PREVIEW_REFUSED,
    PREVIEW_REMAP,
    PREVIEW_VERIFIED,
    PreviewResult,
)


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


# --- similar-sounds helpers ---------------------------------------------------


def _open_sidecar(asset_path: str | None) -> waveassets.WaveAssetStore | None:
    """A fresh connection to an existing wave sidecar, or ``None``."""
    if not asset_path or not Path(asset_path).exists():
        return None
    try:
        return waveassets.WaveAssetStore(asset_path)
    except Exception:
        return None


def _wave_resolver(store: waveassets.WaveAssetStore | None) -> Any:
    """What a user-RAM voice plays, read from ``store``; ``None`` without one."""
    if store is None:
        return None

    def resolve(row: Any, wave: Any) -> Any:
        try:
            return store.waveform_signature(row.id, wave.number)
        except Exception:
            return None

    return resolve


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
    confirmation.  ``H`` hides the selected row instead: hiding keeps the row,
    its annotations and its samples, and a later import of the same sound does
    not bring it back.  ``r`` reloads, ``esc``/``q`` closes.  No MIDI port is
    opened.

    ``s`` switches to the *similar sounds* view: voices that share a waveform
    and differ only slightly, ranked by a score out of 100 (a ranking, not a
    probability).  It is review only -- ``enter`` compares a pair, ``H`` hides
    the focused voice, ``1``/``2`` the first or second -- and nothing is merged
    or erased from there.  The scan runs off the UI thread; ``esc`` stops it and
    goes back.

    ``l`` previews the highlighted voice -- it loads into the unit's edit
    buffer through the same previewer as the library window, so a pair can be
    auditioned.  In the similar view ``left``/``right`` (or ``tab``) move
    between the first and second voice of the pair, marked ``▶``; ``l`` and
    the status line follow that side.  A preview writes the edit buffer, so it
    needs the write gate: ``w`` arms it here, ``p`` toggles the audition.
    """

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("k", "keep_best", "Keep best", show=True, priority=True),
        Binding("b", "keep_best", "Keep best", show=True, priority=True),
        Binding("enter", "keep_best", "Keep best", show=True, priority=True),
        Binding("m", "merge", "Merge", show=True),
        Binding("d", "discard", "Discard", show=True),
        Binding("H", "hide", "Hide", show=True),
        Binding("1", "hide_first", "Hide first", show=False),
        Binding("2", "hide_second", "Hide second", show=False),
        Binding("s", "toggle_similar", "Similar sounds", show=True),
        Binding("slash", "search", "Search", show=True),
        Binding("l", "preview", "Preview", show=True),
        Binding("w", "toggle_write_gate", "Write gate", show=True),
        Binding("p", "toggle_auto_play", "Auto-play", show=True),
        Binding("a", "toggle_auto_preview", "Auto-preview", show=True),
        Binding("left", "side_first", "First", show=False, priority=True),
        Binding("right", "side_second", "Second", show=False, priority=True),
        Binding("tab", "switch_side", "Switch side", show=False, priority=True),
        Binding("question_mark", "help", "Help", show=True),
        Binding("r", "reload", "Reload", show=True),
        Binding("escape", "close", "Close", show=True),
        Binding("q", "close", "Close", show=True),
        Binding("backspace", "close", "Back", show=True),
    ]

    CSS = """
    DedupeModal { align: center middle; }
    #dedupe { width: 90; height: 80%; padding: 1 2; border: round $panel; }
    DataTable { height: 1fr; }
    #dedupe-status { height: auto; }
    #dedupe-status.refused { color: $error; text-style: bold; }
    """

    def __init__(  # noqa: PLR0913 -- the screen's injectable seams
        self,
        library: Any = None,
        *,
        db: Any = None,
        path: Any = None,
        name: str = "Library dedupe",
        asset_path: str | None = None,
        previewer: Any = None,
        write_gate: Any = None,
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
        self._asset_path_override = asset_path
        #: ``"exact"`` (duplicate groups) or ``"similar"`` (review only).
        self._mode = "exact"
        self._columns_for: str | None = None
        #: What the scan found (less what was hidden since), and the part of
        #: it the search shows -- ``_pairs`` is what the table lists.
        self._all_pairs: list[similarity.SimilarPair] = []
        self._pairs: list[similarity.SimilarPair] = []
        self._search = ""
        self._scan_summary = ""
        self._scanning = False
        self._scan_token: object | None = None
        self._scan_cancel: threading.Event | None = None
        self._last_report: similarity.SimilarityReport | None = None
        #: The edit-buffer previewer and write gate; built from the app on
        #: first use when not handed in.
        self._previewer = previewer
        self._write_gate = write_gate
        #: Which voice of a pair the preview follows: ``"a"`` or ``"b"``.
        self._side = "a"
        #: Audition after a verified load; ``None`` until read from the
        #: library window's persisted setting.
        self._auto_play: bool | None = None
        #: Preview whatever the cursor lands on, after a short pause.
        self._auto_preview = False
        self._auto_timer: Any = None
        #: ``(row id, side)`` the preview last followed; a highlight that
        #: lands on the same key (a table rebuild, say) is not a cursor move.
        self._preview_anchor: tuple[Any, str | None] | None = None
        self._preview_in_flight = False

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
                "H hide",
                "s similar sounds",
                "l preview",
                "a auto-preview",
                "w gate",
                "p auto-play",
                "r reload",
                "? help",
                "esc close",
            ),
            cap=12,
            id="dedupe-legend",
        )
        yield Legend(
            (
                "enter compare",
                "/ search",
                "←/→ first/second",
                "l preview",
                "a auto-preview",
                "w gate",
                "p auto-play",
                "H hide ▶",
                "1/2 hide first/second",
                "r rescan",
                "? help",
                "s/esc back",
            ),
            cap=12,
            id="dedupe-legend-similar",
        )

    def on_mount(self) -> None:
        table = self.query_one("#dedupe-table", DataTable)
        self._show_legend()
        self._reload()
        self._auto_play = self._persisted_toggle("library.autoplay")
        self._auto_preview = self._persisted_toggle("library.autopreview")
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

    _EXACT_COLUMNS: ClassVar[tuple[str, ...]] = (
        "group",
        "id",
        "kind",
        "name",
        "role",
        "tier",
        "fav",
        "rating",
    )
    _SIMILAR_COLUMNS: ClassVar[tuple[str, ...]] = (
        "score",
        "id",
        "first",
        "id ",
        "second",
        "what differs",
    )

    def _ensure_columns(self, table: DataTable) -> None:
        """Lay out the columns for the current view, once per view change."""
        if self._columns_for == self._mode:
            return
        table.clear(columns=True)
        columns = (
            self._SIMILAR_COLUMNS if self._mode == "similar" else self._EXACT_COLUMNS
        )
        for col in columns:
            table.add_column(col)
        self._columns_for = self._mode

    def _show_legend(self) -> None:
        similar = self._mode == "similar"
        for legend_id, shown in (
            ("#dedupe-legend", not similar),
            ("#dedupe-legend-similar", similar),
        ):
            try:
                self.query_one(legend_id).display = shown
            except Exception:
                pass
        try:
            title = _literal("Similar sounds — review only")
            if similar and self._search:
                title += _literal(f" · search {self._search}")
            self.query_one("#dedupe-title", Static).update(
                title if similar else self.title_text
            )
        except Exception:
            pass

    def _render_table(self) -> None:
        try:
            table = self.query_one("#dedupe-table", DataTable)
        except Exception:
            return
        self._ensure_columns(table)
        self._cancel_auto_timer()
        table.clear()
        if self._mode == "similar":
            self._render_pairs(table)
            self._preview_anchor = self._preview_key()
            return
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
        self._preview_anchor = self._preview_key()

    #: Seconds the cursor must rest before an auto-preview fires.
    _AUTO_DELAY = 0.5

    _SIDE_MARK = "▶ "
    _NO_MARK = "  "

    def _side_cells(self, pair: similarity.SimilarPair) -> tuple[str, str]:
        """The two name cells, the active side marked."""
        first_on = self._side == "a"
        return (
            (self._SIDE_MARK if first_on else self._NO_MARK)
            + _literal(getattr(pair.a, "name", "")),
            (self._NO_MARK if first_on else self._SIDE_MARK)
            + _literal(getattr(pair.b, "name", "")),
        )

    def _render_pairs(self, table: DataTable) -> None:
        for pair in self._pairs:
            first_name, second_name = self._side_cells(pair)
            table.add_row(
                f"{pair.score:5.1f}",
                str(getattr(pair.a, "id", "")),
                first_name,
                str(getattr(pair.b, "id", "")),
                second_name,
                _literal(pair.reason),
            )

    def _mark_side(self) -> None:
        """Move the ``▶`` marker without rebuilding the table or its cursor."""
        try:
            table = self.query_one("#dedupe-table", DataTable)
            for index, pair in enumerate(self._pairs):
                first_name, second_name = self._side_cells(pair)
                table.update_cell_at(Coordinate(index, 2), first_name)
                table.update_cell_at(Coordinate(index, 4), second_name)
        except Exception:
            pass

    def _set_status(self, text: str, *, refused: bool = False) -> None:
        """Say ``text``; ``refused`` styles it as the library's refusals are."""
        self._status = text
        try:
            status = self.query_one("#dedupe-status", Static)
            status.update(_literal(text))
            status.set_class(refused, "refused")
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

    def _selected_pair(self) -> similarity.SimilarPair | None:
        try:
            index = self.query_one("#dedupe-table", DataTable).cursor_row
        except Exception:
            return None
        if index is None or index < 0 or index >= len(self._pairs):
            return None
        return self._pairs[index]

    def _preview_target(self) -> tuple[Any, str] | None:
        """The row ``l`` would load, and how to name its place, or ``None``."""
        if self._mode == "similar":
            pair = self._selected_pair()
            if pair is None:
                return None
            first = self._side == "a"
            return (pair.a if first else pair.b), ("first" if first else "second")
        selected = self._selected()
        if selected is None:
            return None
        return selected.record, "best" if selected.is_best else "duplicate"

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

    def action_help(self) -> None:
        """``?``: what this window does and what each key does."""
        from tg500ed.app import HelpModal
        from tg500ed.screens.help import DEDUPE_HELP_SECTIONS

        self.app.push_screen(HelpModal(DEDUPE_HELP_SECTIONS, title="Dedupe — keys"))

    def action_reload(self) -> None:
        if self._mode == "similar":
            self._start_scan()
            return
        self._reload()

    def action_close(self) -> None:
        if self._mode == "similar":
            if self._search:
                self._set_search("")
                return
            self.action_toggle_similar()
            return
        self._stop_scan()
        self.dismiss(None)

    def on_unmount(self) -> None:
        self._cancel_auto_timer()
        self._stop_scan()

    def _similar_refusal(self) -> bool:
        """Refuse a destructive key in the review-only view."""
        if self._mode != "similar":
            return False
        self._set_status(
            "similar view is review only: enter compares, 1/2 hide a voice, "
            "s goes back to exact duplicates"
        )
        return True

    def action_keep_best(self) -> None:
        if self._mode == "similar":
            self.action_compare()
            return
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
        if self._similar_refusal():
            return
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
        if self._similar_refusal():
            return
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

    # -- preview and sides ------------------------------------------------------

    def _persist_toggles(self) -> None:
        """Save both toggles where the library window keeps them (best effort).

        The two windows share ``library.autopreview`` / ``library.autoplay``,
        so a choice made here is the one the library opens with, and back.
        """
        config_path = getattr(self.app, "_config_path", None)
        if config_path is None:
            return
        try:
            from tg500 import config

            settings = config.settings()
            settings.save_ui_state(
                "library.autopreview", bool(self._auto_preview), config_path
            )
            settings.save_ui_state(
                "library.autoplay", bool(self._auto_play), config_path
            )
        except Exception:
            pass

    def _persisted_toggle(self, key: str) -> bool:
        """A toggle the library window saved (``library.autoplay`` ...), else off."""
        config_path = getattr(self.app, "_config_path", None)
        if config_path is None:
            return False
        try:
            from tg500 import config

            return config.settings().load_ui_bool(key, config_path) is True
        except Exception:
            return False

    def _get_previewer(self) -> Any:
        if self._previewer is None:
            from tg500ed.screens.library_send import Tg500LibraryPreviewer

            self._previewer = Tg500LibraryPreviewer(self.app)
        return self._previewer

    def _get_gate(self) -> Any:
        if self._write_gate is None:
            from tg500ed.screens.library_send import AppWriteGate

            self._write_gate = AppWriteGate(self.app)
        return self._write_gate

    def action_preview(self) -> None:
        """``l``: load the highlighted voice into the edit buffer."""
        self._cancel_auto_timer()
        self._run_preview(auto=False)

    def _preview_key(self) -> tuple[Any, str | None] | None:
        """What a preview would load: ``(row id, side)``, or ``None``."""
        target = self._preview_target()
        if target is None:
            return None
        side = self._side if self._mode == "similar" else None
        return getattr(target[0], "id", None), side

    def _run_preview(self, *, auto: bool) -> None:
        """Preview the target; an auto-preview refusal is a status, not a toast."""
        target = self._preview_target()
        if target is None:
            if not auto:
                self._set_status("preview: no row selected", refused=True)
            return
        record, place = target
        if self._preview_in_flight:
            if not auto:
                self._set_status("preview: busy", refused=True)
            return
        self._preview_anchor = self._preview_key()
        self._preview_in_flight = True
        try:
            result = self._get_previewer().preview(
                bytes(record.record), record.kind, play=bool(self._auto_play)
            )
        except Exception as exc:
            result = PreviewResult(
                PREVIEW_FAILED, detail=str(exc) or type(exc).__name__
            )
        finally:
            self._preview_in_flight = False
        label = (
            f"{place} (id {getattr(record, 'id', '?')} "
            f"'{_literal(getattr(record, 'name', '?'))}')"
        )
        message = f"{label}: {self._preview_message(result)}"
        refused = getattr(result, "outcome", "") in (
            PREVIEW_REFUSED,
            PREVIEW_FAILED,
            PREVIEW_MISMATCH,
        )
        self._set_status(message, refused=refused)
        if refused and not auto:
            # The status line is one easy-to-miss row under the table; a
            # refused preview (a locked write gate above all) gets a toast.
            self._warn(message)
        elif refused and auto:
            # Every cursor move would repeat the toast; say it once and stop.
            self._auto_preview = False
            self._warn(f"auto-preview turned off. {message}")

    # -- auto-preview -------------------------------------------------------

    def action_toggle_auto_preview(self) -> None:
        """``a``: preview whatever the cursor lands on, after a short pause."""
        self._auto_preview = not self._auto_preview
        self._persist_toggles()
        self._cancel_auto_timer()
        # Measured from here: turning it on does not preview the current row.
        self._preview_anchor = self._preview_key()
        self._set_status(
            "auto-preview on: the voice under the cursor loads after a pause "
            "(needs the write gate: w)"
            if self._auto_preview
            else "auto-preview off"
        )

    def _cancel_auto_timer(self) -> None:
        timer = self._auto_timer
        self._auto_timer = None
        if timer is not None:
            try:
                timer.stop()
            except Exception:
                pass

    def _schedule_auto_preview(self) -> None:
        """Debounce: restart the timer whenever the target changes again."""
        if not self._auto_preview:
            return
        key = self._preview_key()
        if key is None or key == self._preview_anchor:
            return
        self._cancel_auto_timer()
        self._auto_timer = self.set_timer(self._AUTO_DELAY, self._fire_auto_preview)

    def _fire_auto_preview(self) -> None:
        self._auto_timer = None
        if not self._auto_preview or self._preview_key() == self._preview_anchor:
            return
        self._run_preview(auto=True)

    def on_data_table_row_highlighted(self, event: Any) -> None:
        """A cursor move (not a rebuild: those keep the anchor's key)."""
        self._schedule_auto_preview()

    def _warn(self, message: str) -> None:
        try:
            self.app.notify(_literal(message), title="Preview", severity="warning")
        except Exception:
            pass

    @staticmethod
    def _preview_message(result: Any) -> str:
        """One status sentence for a structured preview verdict."""
        detail = _literal(getattr(result, "detail", "") or "")
        outcome = getattr(result, "outcome", "")
        if outcome == PREVIEW_VERIFIED:
            note = (
                f"; {detail}" if detail and not getattr(result, "played", False) else ""
            )
            return "preview loaded and verified" + note
        if outcome == PREVIEW_REMAP:
            return f"preview loaded; {detail}"
        if outcome == PREVIEW_MISMATCH:
            return f"preview mismatch: {detail}"
        if outcome == PREVIEW_REFUSED:
            return f"preview refused: {detail}"
        if outcome == PREVIEW_FAILED:
            return f"preview failed: {detail}"
        return f"preview: {outcome}: {detail}"

    def action_toggle_write_gate(self) -> None:
        """``w``: arm the write gate (with the safety backup) or lock it."""
        gate = self._get_gate()

        def done() -> None:
            describe = getattr(gate, "describe", None)
            armed = bool(getattr(gate, "armed", False))
            self._set_status(
                str(describe())
                if callable(describe)
                else ("write gate ARMED" if armed else "write gate locked")
            )

        arm = getattr(self.app, "arm_write_with_popup", None)
        if getattr(gate, "armed", False) or not callable(arm):
            toggle = getattr(gate, "toggle", None)
            if not callable(toggle):
                self._set_status("no write gate")
                return
            toggle()
            done()
            return
        arm(done)

    def action_toggle_auto_play(self) -> None:
        """``p``: audition a short phrase after a verified load."""
        self._auto_play = not self._auto_play
        self._persist_toggles()
        self._set_status(
            "auto-play on: a preview auditions after it loads"
            if self._auto_play
            else "auto-play off: a preview only loads the edit buffer"
        )

    def _choose_side(self, side: str) -> None:
        if self._mode != "similar":
            self._set_status(
                "←/→ choose the first or second voice in the similar view (s)"
            )
            return
        self._side = side
        self._mark_side()
        self._schedule_auto_preview()
        pair = self._selected_pair()
        place = "first" if side == "a" else "second"
        if pair is None:
            self._set_status(f"{place} voice selected")
            return
        record = pair.a if side == "a" else pair.b
        self._set_status(
            f"{place} voice: id {getattr(record, 'id', '?')} "
            f"'{_literal(getattr(record, 'name', '?'))}' — l previews it"
        )

    def action_side_first(self) -> None:
        self._choose_side("a")

    def action_side_second(self) -> None:
        self._choose_side("b")

    def action_switch_side(self) -> None:
        self._choose_side("b" if self._side == "a" else "a")

    # -- search ---------------------------------------------------------------

    def _filtered(
        self, pairs: list[similarity.SimilarPair]
    ) -> list[similarity.SimilarPair]:
        """The pairs where either voice's name matches the search.

        The same spelling as the library window's search: a regular
        expression, case-insensitive, read against the names.
        """
        if not self._search:
            return list(pairs)
        pattern = re.compile(self._search, re.IGNORECASE)
        return [
            pair
            for pair in pairs
            if pattern.search(str(getattr(pair.a, "name", "")))
            or pattern.search(str(getattr(pair.b, "name", "")))
        ]

    def _search_status(self) -> str:
        """The status line for an active search, or ``""`` without one."""
        if not self._search:
            return ""
        needle = _literal(self._search)
        if not self._all_pairs:
            return f"search {needle}: nothing to search yet"
        if not self._pairs:
            return (
                f"no pair matches {needle} (0 of {len(self._all_pairs)}); "
                "/ changes it, esc clears it"
            )
        return (
            f"search {needle}: {len(self._pairs)} of {len(self._all_pairs)} "
            "pair(s); esc clears it"
        )

    def _set_search(self, needle: str) -> None:
        """Apply ``needle`` (empty clears it) to the pairs already found."""
        self._search = needle
        self._pairs = self._filtered(self._all_pairs)
        self._show_legend()
        self._render_table()
        if needle:
            self._set_status(self._search_status())
        else:
            self._set_status(
                "search cleared"
                + (f"; {self._scan_summary}" if self._scan_summary else "")
            )

    def action_search(self) -> None:
        """``/``: narrow the similar pairs by voice name (regex)."""
        if self._mode != "similar":
            self._set_status("search narrows the similar sounds view: press s first")
            return
        from vinsynlib.ui.prompt import PromptScreen

        def done(text: str | None) -> None:
            if text is None:
                return
            needle = text.strip()
            try:
                re.compile(needle, re.IGNORECASE)
            except re.error as exc:
                self._set_status(
                    f"{needle!r} is not a valid regular expression: {exc}",
                    refused=True,
                )
                return
            self._set_search(needle)

        self.app.push_screen(
            PromptScreen("Search voice names (regex):", self._search), done
        )

    # -- hiding ---------------------------------------------------------------

    def _hide_record(self, record: Any) -> bool:
        """Hide one row (reversible); ``False`` when the store refused."""
        record_id = getattr(record, "id", None)
        if self.library is None or record_id is None:
            self._set_status("hide: no row selected")
            return False
        try:
            self.library.hide(record_id)
        except (KeyError, ValueError, sqlite3.Error) as exc:
            self._set_status(f"hide refused: {_literal(exc)}")
            return False
        return True

    _HIDE_HINT = "restore it from the library: v to the hidden view, then H"

    def action_hide(self) -> None:
        """``H``: hide the selected duplicate row without erasing it.

        In the similar view it hides the voice the ``▶`` marker is on (the
        focused side); ``1``/``2`` hide the first or second voice directly.
        """
        if self._mode == "similar":
            self._hide_pair_member(self._side)
            return
        selected = self._selected()
        if selected is None:
            self._set_status("hide: no row selected")
            return
        record = selected.record
        name = _literal(getattr(record, "name", "?"))
        if self._hide_record(record):
            self._reload()
            self._set_status(
                f"hid row {getattr(record, 'id', '?')} '{name}'; {self._HIDE_HINT}"
            )

    def action_hide_first(self) -> None:
        self._hide_pair_member("a")

    def action_hide_second(self) -> None:
        self._hide_pair_member("b")

    def _hide_pair_member(self, which: str) -> None:
        if self._mode != "similar":
            self._set_status("1/2 hide a voice in the similar sounds view (s)")
            return
        pair = self._selected_pair()
        if pair is None:
            self._set_status("hide: no pair selected")
            return
        record = pair.a if which == "a" else pair.b
        name = _literal(getattr(record, "name", "?"))
        if not self._hide_record(record):
            return
        hidden_id = getattr(record, "id", None)
        try:
            table = self.query_one("#dedupe-table", DataTable)
            place = table.cursor_row or 0
        except Exception:
            place = 0

        def without(
            pairs: list[similarity.SimilarPair],
        ) -> list[similarity.SimilarPair]:
            return [
                p
                for p in pairs
                if hidden_id not in (getattr(p.a, "id", None), getattr(p.b, "id", None))
            ]

        self._all_pairs = without(self._all_pairs)
        self._pairs = without(self._pairs)
        self._render_table()
        try:
            if self._pairs:
                table.move_cursor(row=min(place, len(self._pairs) - 1))
            # Landing on the next pair after a hide is not the user moving.
            self._preview_anchor = self._preview_key()
        except Exception:
            pass
        self._set_status(f"hid row {hidden_id} '{name}'; {self._HIDE_HINT}")

    # -- similar sounds -------------------------------------------------------

    def action_toggle_similar(self) -> None:
        """``s``: switch between exact duplicates and similar sounds."""
        if self._mode == "similar":
            self._stop_scan()
            self._mode = "exact"
            self._all_pairs = []
            self._pairs = []
            self._search = ""
            self._show_legend()
            self._reload()
            return
        self._mode = "similar"
        self._side = "a"
        self._all_pairs = []
        self._pairs = []
        self._search = ""
        self._show_legend()
        self._render_table()
        self._start_scan()

    def _asset_path(self) -> str | None:
        """The wave sidecar beside the library, when there is a real one."""
        if self._asset_path_override is not None:
            return self._asset_path_override
        library_path = getattr(self.library, "path", None)
        if not isinstance(library_path, str) or not library_path:
            return None
        if library_path == ":memory:":
            return None
        from tg500ed import libraryassets

        return libraryassets.asset_path_for(library_path)

    def _stop_scan(self) -> None:
        """Ask a running scan to stop and ignore whatever it reports later."""
        if self._scan_cancel is not None:
            self._scan_cancel.set()
        self._scan_cancel = None
        self._scan_token = None
        self._scanning = False

    def _start_scan(self) -> None:
        self._stop_scan()
        if self.library is None:
            self._set_status("no library")
            return
        try:
            rows = list(self.library.list_records(kind="voice"))
        except Exception as exc:
            self._set_status(f"similar scan refused: {_literal(exc)}")
            return
        token = object()
        cancel = threading.Event()
        self._scan_token = token
        self._scan_cancel = cancel
        self._scanning = True
        self._all_pairs = []
        self._pairs = []
        self._render_table()
        self._set_status(f"scanning {len(rows)} voice(s) for similar sounds… esc stops")
        try:
            self.run_worker(
                partial(self._scan_worker, rows, self._asset_path(), token, cancel),
                name="similar-scan",
                thread=True,
                exclusive=True,
                exit_on_error=False,
            )
        except Exception as exc:
            self._scanning = False
            self._set_status(f"similar scan failed to start: {_literal(exc)}")

    def _post(self, callback: Any, *args: Any) -> None:
        """Run ``callback`` on the UI thread; the screen may be gone by now."""
        try:
            self.app.call_from_thread(callback, *args)
        except Exception:
            pass

    def _scan_worker(
        self,
        rows: list[Any],
        asset_path: str | None,
        token: object,
        cancel: threading.Event,
    ) -> None:
        """Score the voices off the UI thread.

        The sidecar belongs to the UI thread's connection, so the worker opens
        its own read connection (when a sidecar exists) to resolve what a
        user-RAM voice really plays.  Nothing is written anywhere.
        """
        store = _open_sidecar(asset_path)
        last = [0]

        def progress(done: int, total: int) -> None:
            if done - last[0] >= 100 or done == total:
                last[0] = done
                self._post(self._scan_progress, token, done, total)

        try:
            report = similarity.find_similar(
                rows,
                resolve_user_wave=_wave_resolver(store),
                cancel=cancel.is_set,
                progress=progress,
            )
        except Exception as exc:
            self._post(self._scan_failed, token, str(exc) or exc.__class__.__name__)
            return
        finally:
            if store is not None:
                try:
                    store.close()
                except Exception:
                    pass
        self._post(self._scan_done, token, report)

    def _scan_progress(self, token: object, done: int, total: int) -> None:
        if token is self._scan_token and self._scanning:
            self._set_status(f"scanning for similar sounds: {done}/{total}… esc stops")

    def _scan_failed(self, token: object, message: str) -> None:
        if token is not self._scan_token:
            return
        self._scanning = False
        self._set_status(f"similar scan failed: {_literal(message)}")

    def _scan_done(self, token: object, report: similarity.SimilarityReport) -> None:
        if token is not self._scan_token:
            return
        self._scanning = False
        self._last_report = report
        self._all_pairs = list(report.pairs)
        self._pairs = self._filtered(self._all_pairs)
        self._render_table()
        parts = [
            f"{len(report.pairs)} similar pair(s) among {report.scanned} voice(s)"
            if report.pairs
            else f"no similar sounds found among {report.scanned} voice(s)"
        ]
        if report.truncated:
            parts.append(f"{report.truncated} lower-ranked pair(s) not shown")
        if report.unverified:
            parts.append(f"{report.unverified} voice(s) skipped: wave not verifiable")
        if report.cancelled:
            parts.append("scan stopped")
        self._scan_summary = "; ".join(parts)
        self._set_status(self._search_status() or self._scan_summary)

    def action_compare(self) -> None:
        """``enter`` in the similar view: every parameter that differs."""
        pair = self._selected_pair()
        if pair is None:
            self._set_status("compare: no pair selected")
            return
        from tg500ed.recorddetail import RecordDetailScreen

        self.app.push_screen(
            RecordDetailScreen(
                self.compare_lines(pair),
                title=(
                    f"Compare {getattr(pair.a, 'id', '?')} and "
                    f"{getattr(pair.b, 'id', '?')}"
                ),
            )
        )

    @staticmethod
    def compare_lines(pair: similarity.SimilarPair) -> list[str]:
        """The full comparison of one pair, as plain lines."""

        def describe(label: str, row: Any) -> str:
            source = str(getattr(row, "source_path", "") or "")
            slot = getattr(row, "source_slot", None)
            where = f" · {source}" + (f" · slot {slot}" if slot is not None else "")
            ident = f"id {getattr(row, 'id', '?')} '{getattr(row, 'name', '')}'"
            return f"{label}: {ident}{where if source else ''}"

        lines = [
            describe("A", pair.a),
            describe("B", pair.b),
            "",
            f"Similarity {pair.score:.1f} / 100 — a ranking, not a probability.",
            "Both voices play the same waveform.",
            "",
        ]
        if not pair.differences:
            lines.append("No parameter differs.")
            return lines
        lines.append(f"{len(pair.differences)} parameter(s) differ (A → B):")
        for diff in sorted(pair.differences, key=lambda d: -d.weight):
            lines.append(f"  {diff.text()}")
        if pair.has_invalid:
            lines.append("")
            lines.append(
                "A value marked out of range is outside what the manual allows; "
                "what the unit does with it is not documented."
            )
        return lines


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
