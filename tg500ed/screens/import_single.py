# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Single / multiple import mapping screen.

Two independently scrolling panes: the source records on the left
(``#``, ``name``, ``target``, ``state``, ``non-ROM`` and ``source``) and
every slot of the destination bank on the right (``#`` and
``current program``).  The source ``#`` is the 1-based row number and
the ``source`` column is the row's provenance, which never changes when
a row is assigned.
The destination pane replaces the old single bank range line, so the
slot a record will land on -- and what it currently holds -- stays in
sight while a long source list is scrolled.  The old ``target now``
column is not restored: the destination pane shows every slot's
current program name, which is strictly more information than the
single same-lot cell it replaced.

``tab`` / ``shift+tab`` move between the panes.  Moving the source
cursor onto an assigned row moves the destination cursor to its slot
without taking focus; an unassigned row leaves it where it is.  In
either pane, ``space`` assigns the highlighted source row to the lowest
unused free slot, ``u`` unassigns it, typed digits buffer a target
slot number that ``enter`` commits, ``enter`` with nothing buffered in
the destination pane assigns the highlighted destination slot, and
``A`` / ``U`` assign all visible rows / clear the map.  ``ctrl+s``
answers with the map as ``(record, slot)`` pairs in source order; the
app builds the real plan, takes the safety backup and writes through
the shared gate and session.

Slot numbers are formatted with ``:02d`` throughout by default: at
least two digits wide (``00`` ... ``62`` for a voice bank, ``63`` for
the single drum-bank slot), naturally widening to three digits for a
bank whose slot numbers reach three digits.  When ``bank_kind`` is
given, slot references instead use the browser slot id
(:func:`tg500ed.ui.slotlabels.slot_id`, e.g. ``I2-05``) in the
destination ``#``, the target column, status sentences and refusal
messages; the pairs dismissed on ``ctrl+s`` still carry the plain
integer slot.

This screen sends nothing itself.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar

from rich.markup import escape as markup_escape
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static

from tg500 import sampleplan
from tg500.importreview import ReviewStep, classify, holds_named_program
from tg500ed.ui import slotlabels
from tg500ed.ui.legend import Legend
from tg500ed.ui.status import status_class

__all__ = ["ImportSingleScreen", "SingleImportScreen"]


def _record_name(record: Any) -> str:
    return str(getattr(record, "name", record))


class ImportSingleScreen(ModalScreen[list[tuple[Any, int]] | None]):
    """Assign source records to explicit destination slots."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "cancel", "Cancel"),
        Binding("q", "cancel", "Cancel"),
        Binding("tab", "switch_pane", "Switch pane", priority=True),
        Binding("shift+tab", "switch_pane", "Switch pane", priority=True),
        # ``home``/``end`` are priority bindings so they move the
        # cursor itself, not just the viewport, in the focused pane.
        Binding("home", "cursor_home", "First row", priority=True),
        Binding("end", "cursor_end", "Last row", priority=True),
        Binding("space", "assign", "Assign", show=True),
        Binding("enter", "commit_entry", "Commit target", show=False, priority=True),
        Binding("u", "unassign", "Unassign", show=True),
        Binding("A", "assign_all", "All", show=True),
        Binding("U", "clear_all", "Clear", show=True),
        Binding("F", "cycle_source_view", "Favourites", show=True),
        Binding("s", "cycle_sort", "Sort", show=True),
        Binding("/", "begin_search", "Search", show=True),
        Binding("l", "preview", "Preview", show=True),
        Binding("L", "prelisten_overwrite", "Pre-listen (overwrite)", show=True),
        Binding("w", "toggle_gate", "Write gate", show=True),
        Binding("p", "protect_off", "BulkPr off", show=True),
        Binding("ctrl+s", "confirm", "review", show=True, priority=True),
    ]

    CSS = """
    ImportSingleScreen { align: center middle; }
    #single-import {
        width: 96%; max-width: 98%; height: 90%; max-height: 92%;
        padding: 1 2; border: thick $accent;
    }
    #single-import-title { height: auto; text-style: bold; }
    #single-import-source { height: auto; color: $text-muted; }
    #single-import-gate { height: auto; text-style: bold; }
    #single-import-gate.locked {
        background: $error; color: $text; text-style: bold;
    }
    ImportSingleScreen #single-import-panes { height: 1fr; width: 100%; }
    ImportSingleScreen #source-table {
        width: 62%; height: 1fr; border: solid #7a7a7a;
    }
    ImportSingleScreen #slot-table {
        width: 38%; height: 1fr; border: solid #7a7a7a;
    }
    ImportSingleScreen #source-table:focus { border: solid $accent; }
    ImportSingleScreen #slot-table:focus { border: solid $accent; }
    #single-import-status { height: auto; color: $warning; padding-top: 1; }
    #single-import-search {
        height: auto; padding: 0 1; color: $text;
        background: $boost; text-style: bold;
    }
    #single-import-search.hidden { display: none; }
    #single-import-status.attention {
        background: $warning; color: #101010; text-style: bold;
    }
    #single-import-status.refused {
        background: $error; color: $text; text-style: bold;
    }
    """

    def __init__(  # noqa: PLR0913 - the presentation seams are optional
        self,
        records: list[Any],
        *,
        bank_key: str,
        bank_label: str,
        first: int,
        count: int,
        bank_kind: str = "",
        slot_names: list[str] | None = None,
        slot_payloads: list[bytes | None] | None = None,
        source_label: str = "",
        gate: Any = None,
        on_preview: Any = None,
        title: str = "Import single / multiple records",
        protect_check: Callable[[], bool] | None = None,
        on_protect_off: Callable[[], bool] | None = None,
        initial_assignments: dict[int, int] | None = None,
    ) -> None:
        super().__init__()
        self._records = list(records)
        self._bank_key = str(bank_key)
        self._bank_label = str(bank_label)
        self._bank_kind = str(bank_kind or "")
        self._first = int(first)
        self._count = int(count)
        self._slot_names = list(slot_names or [])
        self._slot_payloads = (
            list(slot_payloads) if slot_payloads is not None else None
        )
        self._source_label = str(source_label)
        self._gate = gate
        self._on_preview = on_preview
        self._title = str(title)
        self._protect_check = protect_check
        self._on_protect_off = on_protect_off
        self._protect = False
        self._source_view = "all"
        self._search_query = ""
        self._search_active = False
        self._sort_mode = "source"
        #: ``#n`` suffixes for names that repeat among the source records,
        #: ranked in source order like the library window's display names.
        #: Display only: searching, sorting and plans use the real name.
        self._display_names = self._numbered_names(self._records)
        self._visible_indices: list[int] = list(range(len(self._records)))
        self._assignments: dict[int, int] = {}
        for key, value in (initial_assignments or {}).items():
            try:
                index = int(key)
                slot = int(value)
            except (TypeError, ValueError):
                continue
            # An out-of-bank slot is kept (not dropped) so its row can
            # show the ``refused`` state instead of silently vanishing.
            if 0 <= index < len(self._records):
                self._assignments[index] = slot
        self._entry = ""
        self._entry_index: int | None = None
        self._notice = ""
        self._notice_refused = False
        #: What each visible source row's target/state cells last showed,
        #: keyed by source index, so a change can patch only the cells
        #: that moved instead of rebuilding the source pane.
        self._source_cache: dict[int, tuple[str, str]] = {}
        #: What each destination ``#`` cell last showed (plain text,
        #: style), keyed by slot, for the same in-place patching.
        self._slot_cache: dict[int, tuple[str, str]] = {}

    # --- helpers --------------------------------------------------------

    @property
    def assignments(self) -> list[tuple[Any, int]]:
        order = {index: index for index in range(len(self._records))}
        return [
            (self._records[index], self._assignments[index])
            for index in sorted(self._assignments, key=lambda i: order.get(i, i))
            if 0 <= index < len(self._records)
        ]

    @property
    def bank_key(self) -> str:
        return self._bank_key

    @property
    def bank_label(self) -> str:
        return self._bank_label

    @property
    def bank_kind(self) -> str:
        return self._bank_kind

    def _slot_display(self, slot: int) -> str:
        """How ``slot`` is shown: browser slot id, or plain ``:02d``.

        Empty ``bank_kind`` keeps the old rendering exactly, so callers
        that do not name the kind see no change.
        """
        if self._bank_kind:
            return slotlabels.slot_id(self._bank_key, self._bank_kind, slot)
        return f"{slot:02d}"

    def _bank_range_text(self) -> str:
        """The destination bank's first-last slots, shown alike."""
        last = self._first + self._count - 1
        return f"{self._slot_display(self._first)}-{self._slot_display(last)}"

    @property
    def gate(self) -> Any:
        """The app's gate; resolve it lazily because ``w`` may create it."""
        gate = self._gate
        if gate is None:
            gate = getattr(self.app, "gate", None)
            self._gate = gate
        return gate

    def _slot_name(self, slot: int) -> str:
        offset = slot - self._first
        if 0 <= offset < len(self._slot_names):
            return str(self._slot_names[offset] or "")
        return ""

    def _slot_payload(self, slot: int) -> bytes | None:
        """The destination bytes supplied for ``slot``, or ``None``.

        ``slot_payloads`` is aligned with ``slot_names`` by
        ``slot - first``; without it (or for a ``None`` entry) there are
        no bytes to compare, so the step can never be ``identical``.
        Bytes are never invented here.
        """
        if self._slot_payloads is None:
            return None
        offset = slot - self._first
        if 0 <= offset < len(self._slot_payloads):
            payload = self._slot_payloads[offset]
            return bytes(payload) if payload is not None else None
        return None

    def _is_free(self, slot: int) -> bool:
        """Whether a destination slot holds no named program.

        Blank slots and the factory ``INIT`` placeholders are free; the
        bounded ``INIT`` wording lives in
        :func:`tg500.importreview.holds_named_program`, so that word
        here decides both the free-slot search and the state text.
        """
        return not holds_named_program(self._slot_name(slot))

    def _slot_text(self, slot: int) -> str:
        if self._is_free(slot):
            return "free"
        return f"used: {self._slot_name(slot).strip()}"

    @staticmethod
    def _non_rom_voice_count(record: Any) -> str:
        """How many active layers address a non-ROM voice, or ``-``.

        Preset voice banks (``pre…``) are ROM and cannot be copied; internal
        (``int…``/``voice…``) and card banks are non-ROM.  The count is the
        number of dependencies a performance import can try to pull in.
        """
        if str(getattr(record, "kind", "")) != "performance":
            return "-"
        from tg500 import bundle

        profile = str(getattr(record, "source_profile", "") or "tg500")
        try:
            refs = bundle.performance_references(
                bytes(getattr(record, "raw", b"") or b""), profile
            )
        except Exception:
            return "?"
        count = sum(
            1
            for reference in refs
            if reference.active
            and str(getattr(reference, "kind", "")) == "voice"
            and not str(reference.bank).startswith("pre")
        )
        return str(count)

    def _used_slots(self) -> set[int]:
        return set(self._assignments.values())

    def _next_free(self) -> int | None:
        used = self._used_slots()
        for offset in range(self._count):
            slot = self._first + offset
            if slot not in used and self._is_free(slot):
                return slot
        return None

    def _source_table(self) -> DataTable:
        return self.query_one("#source-table", DataTable)

    def _slot_table(self) -> DataTable:
        return self.query_one("#slot-table", DataTable)

    def _slot_focused(self) -> bool:
        try:
            return self._slot_table().has_focus
        except Exception:
            return False

    def _focused_table(self) -> DataTable:
        if self._slot_focused():
            return self._slot_table()
        return self._source_table()

    def _cursor_index(self) -> int | None:
        current = self._cursor_record()
        return current[0] if current is not None else None

    def _cursor_record(self) -> tuple[int, Any] | None:
        try:
            row = self._source_table().cursor_row
        except Exception:
            return None
        if not isinstance(row, int) or not (0 <= row < len(self._visible_indices)):
            return None
        index = self._visible_indices[row]
        return index, self._records[index]

    def _cursor_slot(self) -> int | None:
        """The destination pane's highlighted slot, or ``None``."""
        try:
            row = self._slot_table().cursor_row
        except Exception:
            return None
        if isinstance(row, int) and 0 <= row < self._count:
            return self._first + row
        return None

    def _follow_source(self, index: int) -> None:
        """Move the destination cursor to ``index``'s slot, if it has one.

        The destination pane keeps its focus; an unassigned row leaves
        its cursor where it is.
        """
        slot = self._assignments.get(index)
        if slot is None:
            return
        try:
            table = self._slot_table()
        except Exception:
            return
        offset = slot - self._first
        if table.row_count and 0 <= offset < table.row_count:
            table.move_cursor(row=offset)

    # --- layout ---------------------------------------------------------

    def compose(self) -> ComposeResult:
        with Vertical(id="single-import"):
            yield Static(self._title, id="single-import-title")
            yield Static("", id="single-import-source", markup=False)
            yield Static("", id="single-import-gate", markup=False)
            with Horizontal(id="single-import-panes"):
                yield DataTable(
                    id="source-table", cursor_type="row", zebra_stripes=True
                )
                yield DataTable(id="slot-table", cursor_type="row", zebra_stripes=True)
            yield Static("", id="single-import-status", markup=False)
            # Its own line: cursor notices overwrite the status line on every
            # row change, which used to wipe the search text being typed.
            yield Static(
                "", id="single-import-search", classes="hidden", markup=False
            )
            yield Legend(
                (
                    "tab switch pane",
                    "space assign",
                    "digits target",
                    "enter commit",
                    "u unassign",
                    "A all",
                    "U clear",
                    "F favs",
                    "/ search",
                    "s sort",
                    "w gate",
                    "ctrl+s review",
                    "l preview",
                    "L pre-listen overwrite",
                ),
                cap=12,
            )

    def on_mount(self) -> None:
        source = self._source_table()
        slots = self._slot_table()
        source.border_title = "source"
        slots.border_title = f"destination: {self._bank_label}"
        for label, key in (
            ("#", "num"),
            ("name", "name"),
            ("target", "target"),
            ("state", "state"),
            ("non-ROM", "non-ROM"),
            ("source", "source"),
        ):
            source.add_column(label, key=key, width=8)
        for label, key in (("#", "num"), ("current program", "current")):
            slots.add_column(label, key=key, width=8)
        self._check_protect()
        self._fill_slots()
        self._fill_source()
        self._refresh()
        index = self._cursor_index()
        if index is not None:
            self._follow_source(index)
        self._show_cursor_status()
        source.focus()
        self._resize_columns()
        # ``on_mount`` can run before the first layout, when the tables
        # still measure zero; fit again once layout has settled.
        self.call_after_refresh(self._resize_columns)

    def on_resize(self) -> None:
        """Fit table columns to the panes after terminal or modal resizing."""
        self._resize_columns()
        self.call_after_refresh(self._resize_columns)

    def _resize_columns(self) -> None:
        """Keep DataTable's fixed-width columns inside their panes.

        Textual renders a fixed column at ``width + 2 * cell_padding``
        and sums those rendered widths into ``virtual_size``, so the
        budget must pay the padding for every column.  ``table.size``
        is already the content width (border and padding excluded);
        the scrollable content region further excludes a vertical
        scrollbar, and a scrollbar the filled rows are about to need
        is reserved for the same reason.  Columns are scaled down
        proportionally when the pane cannot hold the desired widths,
        with the flexible column absorbing any surplus.
        """
        try:
            source = self._source_table()
            slots = self._slot_table()
        except Exception:
            # Resize can arrive before compose/mount has created the tables.
            return
        self._fit_table_columns(
            source,
            {
                "num": 5,
                "name": 24,
                "target": 7,
                "state": 12,
                "non-ROM": 8,
                "source": 10,
            },
            {
                "num": 4,
                "name": 3,
                "target": 5,
                "state": 3,
                "non-ROM": 3,
                "source": 3,
            },
            "name",
        )
        self._fit_table_columns(
            slots,
            {"num": 8, "current": 22},
            {"num": 5, "current": 3},
            "current",
        )

    @staticmethod
    def _render_available_width(table: DataTable) -> int:
        """The width rendered columns may occupy in ``table``.

        The scrollable content region already excludes the border,
        padding and any shown vertical scrollbar.
        """
        available = table.scrollable_content_region.width
        if available <= 0:
            available = table.size.width
        if available <= 0:
            return 0
        if not table.scrollbar_size_vertical:
            # The scrollbar may not have been arranged for the rows
            # just filled yet; reserve its width when they overflow.
            header = table.header_height if table.show_header else 0
            needs_scrollbar = (
                table.show_vertical_scrollbar
                or table.virtual_size.height > table.size.height
                or table.row_count + header > table.size.height
            )
            if needs_scrollbar:
                available -= int(table.styles.scrollbar_size_vertical or 0)
        return max(available, 0)

    @staticmethod
    def _scaled_widths(
        widths: dict[str, int],
        minimums: dict[str, int],
        flexible: str,
        budget: int,
    ) -> dict[str, int]:
        """Desired ``widths`` scaled to fit ``budget``, honouring minimums."""
        if budget <= sum(minimums.values()):
            return dict(minimums)
        total_desired = sum(widths.values())
        if total_desired <= budget:
            fitted = dict(widths)
            fitted[flexible] += budget - total_desired
            return fitted
        fitted = {
            key: max(minimums[key], width * budget // total_desired)
            for key, width in widths.items()
        }
        # Minimum clamps can overshoot; trim the widest surplus,
        # preferring the flexible column on a tie.
        while sum(fitted.values()) > budget:
            candidates = [
                key for key, width in fitted.items() if width > minimums[key]
            ]
            if not candidates:
                break
            key = max(
                candidates,
                key=lambda item: (fitted[item] - minimums[item], item == flexible),
            )
            fitted[key] -= 1
        surplus = budget - sum(fitted.values())
        if surplus > 0:
            fitted[flexible] += surplus
        return fitted

    @classmethod
    def _fit_table_columns(
        cls,
        table: DataTable,
        widths: dict[str, int],
        minimums: dict[str, int],
        flexible: str,
    ) -> None:
        """Assign ``table`` column widths fitting its scrollable width."""
        available = cls._render_available_width(table)
        if available <= 0:
            return
        padding = 2 * table.cell_padding * len(widths)
        if table.show_row_labels:
            padding += int(getattr(table, "_row_label_column_width", 0) or 0)
        budget = available - padding
        if budget <= 0:
            return
        fitted = cls._scaled_widths(widths, minimums, flexible, budget)
        for key, width in fitted.items():
            try:
                table.columns[key].width = width
            except Exception:
                continue
        # Assigning ``column.width`` does not flag DataTable's idle
        # pass to recompute ``virtual_size`` from the new widths.
        if hasattr(table, "_require_update_dimensions"):
            table._require_update_dimensions = True
        table.refresh(layout=True)

    def _check_protect(self) -> None:
        if self._protect_check is None:
            self._protect = False
            return
        try:
            self._protect = bool(self._protect_check())
        except Exception:
            self._protect = False

    # --- rows -----------------------------------------------------------

    def _compute_visible_indices(self) -> list[int]:
        indices = [
            index
            for index, record in enumerate(self._records)
            if (
                self._source_view == "all"
                or (
                    self._source_view == "favs"
                    and bool(getattr(record, "favourite", False))
                )
                or (
                    self._source_view == "non-favs"
                    and not bool(getattr(record, "favourite", False))
                )
            )
            and self._search_query.casefold() in _record_name(record).casefold()
        ]
        if self._sort_mode == "name":
            indices.sort(
                key=lambda i: (_record_name(self._records[i]).casefold(), i)
            )
        elif self._sort_mode == "target":
            far = self._first + self._count
            indices.sort(key=lambda i: (self._assignments.get(i, far), i))
        return indices

    @staticmethod
    def _numbered_names(records: list[Any]) -> dict[int, str]:
        """``Name #n`` for every record whose name occurs more than once."""
        groups: dict[str, list[int]] = {}
        for index, record in enumerate(records):
            groups.setdefault(_record_name(record).strip().casefold(), []).append(
                index
            )
        names: dict[int, str] = {}
        for members in groups.values():
            if len(members) < 2:
                continue
            for rank, index in enumerate(members, start=1):
                names[index] = f"{_record_name(records[index])} #{rank}"
        return names

    def action_cycle_sort(self) -> None:
        """``s``: cycle the source order: file order, name, assigned target."""
        modes = ("source", "name", "target")
        self._sort_mode = modes[(modes.index(self._sort_mode) + 1) % len(modes)]
        self._fill_source()
        self._refresh()
        label = {"source": "file order", "name": "name", "target": "target slot"}
        self._say(f"sort: {label[self._sort_mode]}")

    def action_begin_search(self) -> None:
        """Start filtering source records by their displayed name."""
        self._search_active = True
        self._update_search_line()

    def _end_search(self, *, clear: bool = False) -> None:
        """End slash-search input, keeping or clearing its filter.

        ``enter`` accepts the filter as it stands; ``escape`` clears
        the query and refills the source pane unfiltered.
        """
        self._search_active = False
        if clear:
            self._search_query = ""
            self._fill_source()
            self._refresh()
        self._update_search_line()

    def _update_search_line(self) -> None:
        """Show the search query on its own line while typing or filtering.

        Visible while a search is being typed, and afterwards for as long as
        a query still filters the source pane, so an active filter is never
        invisible; hidden when there is neither.
        """
        try:
            line = self.query_one("#single-import-search", Static)
        except Exception:
            return
        if not self._search_active and not self._search_query:
            line.add_class("hidden")
            line.update("")
            return
        query = self._search_query
        miss = "" if self._visible_indices else "  (no match)"
        if self._search_active:
            text = f"/ search: {query}▏{miss}  ·  enter accept · esc clear"
        else:
            text = f"/ filter: {query}{miss}  ·  / edit"
        line.update(text)
        line.remove_class("hidden")

    def _target_text(self, index: int) -> str:
        slot = self._assignments.get(index)
        return "--" if slot is None else self._slot_display(slot)

    def _state_for(self, index: int, record: Any) -> ReviewStep:
        """Classify one source row against its destination slot.

        Delegates to :func:`tg500.importreview.classify`: unassigned
        rows have no slot, out-of-bank targets are refused with the
        bank range as the reason, and assigned rows compare
        ``record.raw`` byte-for-byte with the destination payload
        supplied via ``slot_payloads`` (``None`` when none was given,
        so an empty slot is a plain ``write``, never ``identical``).
        """
        slot = self._assignments.get(index)
        raw = getattr(record, "raw", b"")
        try:
            payload = bytes(raw) if raw is not None else b""
        except Exception:
            payload = b""
        name = _record_name(record)
        if index is not None:
            name = self._display_names.get(index, name)
        if slot is None:
            return classify(
                index=index,
                name=name,
                bank=self._bank_key,
                slot=-1,
                payload=payload,
                current=None,
                current_name="",
                assigned=False,
            )
        if not (self._first <= slot < self._first + self._count):
            return classify(
                index=index,
                name=name,
                bank=self._bank_key,
                slot=slot,
                payload=payload,
                current=self._slot_payload(slot),
                current_name=self._slot_name(slot),
                refused_reason=(
                    f"slot {self._slot_display(slot)} is outside the "
                    f"destination bank {self._bank_range_text()}"
                ),
            )
        return classify(
            index=index,
            name=name,
            bank=self._bank_key,
            slot=slot,
            payload=payload,
            current=self._slot_payload(slot),
            current_name=self._slot_name(slot),
        )

    @staticmethod
    def _state_cell(step: ReviewStep) -> Text | str:
        """The source ``state`` cell for a step, styled per its state."""
        state = step.state
        if state == "overwrite":
            return Text(state, style="bold red")
        if state == "refused":
            return Text(state, style="red")
        if state in ("identical", "unassigned"):
            return Text(state, style="dim")
        return state

    def _slot_number_cell(self, slot: int, step: ReviewStep | None) -> Text | str:
        """The destination ``#`` cell: bold when mapped, bold red on
        overwrite, plain while the slot holds no incoming record."""
        plain = self._slot_display(slot)
        if step is None:
            return plain
        if step.state == "overwrite":
            return Text(plain, style="bold red")
        return Text(plain, style="bold")

    def _slot_step(self, slot: int) -> ReviewStep | None:
        """The step landing on ``slot``, or ``None`` when unmapped."""
        owner = next(
            (index for index, target in self._assignments.items() if target == slot),
            None,
        )
        if owner is None or not (0 <= owner < len(self._records)):
            return None
        return self._state_for(owner, self._records[owner])

    def _cursor_status(self) -> tuple[str, bool] | None:
        """The status sentence for the highlighted source row.

        Returns ``(text, refused)`` naming the row's real target, or
        ``None`` when no source row is highlighted.
        """
        current = self._cursor_record()
        if current is None:
            return None
        index, record = current
        step = self._state_for(index, record)
        if step.state == "overwrite":
            return (
                f"will overwrite slot {self._slot_display(step.slot)}: "
                f'"{step.replaces.strip()}" -> "{step.name}"',
                False,
            )
        if step.state == "write":
            return (
                f"writes into empty slot {self._slot_display(step.slot)}",
                False,
            )
        if step.state == "refused":
            return (step.reason, True)
        if step.state == "identical":
            return (
                f"slot {self._slot_display(step.slot)} already holds an identical "
                "record; nothing to write",
                False,
            )
        return (f'"{step.name}" is unassigned', False)

    def _show_cursor_status(self) -> None:
        """Refresh the status line from the cursor, sparing refusals.

        A cursor note is a stale-by-default hint: it must not
        overwrite a refusal (gate, BulkPr or planner) already on the
        line, though a fresh refusal for the new row replaces it.
        Explicit actions go through :meth:`_say` directly and always
        replace the line.
        """
        note = self._cursor_status()
        if note is None:
            return
        text, refused = note
        if self._notice_refused and not refused:
            return
        self._say(text, refused=refused)

    def _decorated_name(self, index: int, record: Any) -> str:
        """The source-list name: ``#n`` suffix, ``(s)`` for samples, ``♥``."""
        name = self._display_names.get(index, _record_name(record))
        if sampleplan.record_needs_samples(record):
            name += " (s)"
        if bool(getattr(record, "favourite", False)):
            name += " ♥"
        return name

    def _fill_source(self) -> None:
        """(Re)build the source rows for the current filter, once per fill.

        Row keys are the source index, so later assignment changes
        patch cells in place via :meth:`_refresh_states`.  The cursor
        is restored to the previously highlighted record when it is
        still visible, otherwise to the nearby row at the same
        position (clamped to the new length).
        """
        try:
            table = self._source_table()
        except Exception:
            return
        previous_row = table.cursor_row
        previous_index: int | None = None
        if isinstance(previous_row, int) and 0 <= previous_row < len(
            self._visible_indices
        ):
            previous_index = self._visible_indices[previous_row]
        table.clear()
        self._visible_indices = self._compute_visible_indices()
        self._source_cache = {}
        for index in self._visible_indices:
            record = self._records[index]
            target = self._target_text(index)
            step = self._state_for(index, record)
            self._source_cache[index] = (target, step.state)
            name = self._decorated_name(index, record)
            table.add_row(
                str(index + 1),
                markup_escape(name),
                target,
                self._state_cell(step),
                self._non_rom_voice_count(record),
                markup_escape(slotlabels.source_label(record)),
                key=str(index),
            )
        self._entry = ""
        self._entry_index = None
        if self._visible_indices:
            if previous_index in self._visible_indices:
                row = self._visible_indices.index(previous_index)  # type: ignore[arg-type]
            elif isinstance(previous_row, int):
                row = min(max(previous_row, 0), len(self._visible_indices) - 1)
            else:
                row = 0
            try:
                table.move_cursor(row=row)
            except Exception:
                pass
        # Filling can add or remove the vertical scrollbar, which
        # changes the width the columns must fit (see ``_resize_columns``).
        try:
            self.call_after_refresh(self._resize_columns)
        except Exception:
            pass

    def _fill_slots(self) -> None:
        """Populate the destination pane once; row keys are the slot."""
        try:
            table = self._slot_table()
        except Exception:
            return
        self._slot_cache = {}
        for offset in range(self._count):
            slot = self._first + offset
            current = self._slot_name(slot).strip() or "(empty)"
            cell = self._slot_number_cell(slot, self._slot_step(slot))
            self._slot_cache[slot] = (
                self._slot_display(slot),
                str(cell.style) if isinstance(cell, Text) and cell.style else "",
            )
            table.add_row(
                cell,
                markup_escape(current),
                key=str(slot),
            )

    def _refresh_states(self) -> None:
        """Patch the target/state and destination ``#`` cells in place.

        Neither pane is cleared or rebuilt: stable row keys address
        the cells directly, so a change touches only the rows whose
        assignment moved.
        """
        try:
            table = self._source_table()
        except Exception:
            return
        for index in self._visible_indices:
            target = self._target_text(index)
            step = self._state_for(index, self._records[index])
            cached = self._source_cache.get(index)
            if cached is None:
                self._source_cache[index] = (target, step.state)
                continue
            if cached[0] != target:
                try:
                    table.update_cell(str(index), "target", target)
                except Exception:
                    pass
            if cached[1] != step.state:
                try:
                    table.update_cell(str(index), "state", self._state_cell(step))
                except Exception:
                    pass
            self._source_cache[index] = (target, step.state)
        self._refresh_slot_numbers()

    def _refresh_slot_numbers(self) -> None:
        """Patch only the destination ``#`` cells that changed."""
        try:
            slots = self._slot_table()
        except Exception:
            return
        for offset in range(self._count):
            slot = self._first + offset
            cell = self._slot_number_cell(slot, self._slot_step(slot))
            style = str(cell.style) if isinstance(cell, Text) and cell.style else ""
            current = (self._slot_display(slot), style)
            if self._slot_cache.get(slot) == current:
                continue
            self._slot_cache[slot] = current
            try:
                slots.update_cell(str(slot), "num", cell)
            except Exception:
                pass

    # --- drawing --------------------------------------------------------

    def _refresh(self) -> None:
        armed = bool(getattr(self.gate, "armed", False))
        gate = "ARMED" if armed else "locked"
        suffix = "" if armed else " — press w to arm it (full safety backup)"
        protect = "ON — bulk writes are ignored" if self._protect else "off"
        view = {
            "all": "all",
            "favs": "favourites",
            "non-favs": "non-favourites",
        }.get(self._source_view, self._source_view)
        try:
            self.query_one("#single-import-source", Static).update(
                f"Source: {self._source_label}  ·  view: {view}  ·  "
                f"destination: {self._bank_label} {self._bank_range_text()}"
            )
            gate_widget = self.query_one("#single-import-gate", Static)
            gate_widget.update(f"Write gate: {gate}{suffix} · BulkPr: {protect}")
            if armed and not self._protect:
                gate_widget.remove_class("locked")
            else:
                gate_widget.add_class("locked")
            self.query_one("#single-import-status", Static).update(self._notice)
        except Exception:
            pass

    def _say(self, text: str, *, refused: bool = False) -> None:
        self._notice = str(text)
        kind = status_class(self._notice, refused=refused)
        self._notice_refused = kind == "refused"
        try:
            status = self.query_one("#single-import-status", Static)
            status.update(self._notice)
            status.remove_class("attention")
            status.remove_class("refused")
            if kind:
                status.add_class(kind)
        except Exception:
            pass
        self._refresh()

    # --- mapping --------------------------------------------------------

    def _assign(self, slot: int) -> None:
        current = self._cursor_record()
        if current is None:
            self._say("no source record selected")
            return
        index, record = current
        if not (self._first <= slot < self._first + self._count):
            self._say(
                f"target must be {self._bank_range_text()}",
                refused=True,
            )
            return
        owner = next(
            (key for key, value in self._assignments.items() if value == slot),
            None,
        )
        if owner is not None and owner != index:
            self._say(
                f"slot {self._slot_display(slot)} is assigned to "
                f"row {owner + 1} "
                f"({_record_name(self._records[owner])}); "
                "unassign it first with u",
                refused=True,
            )
            return
        self._assignments[index] = slot
        self._entry = ""
        self._entry_index = None
        self._refresh_states()
        self._follow_source(index)
        note = self._cursor_status()
        if note is not None:
            self._say(note[0], refused=note[1])
        else:
            self._say(
                f"{_record_name(record)} -> {self._slot_display(slot)} "
                f"({self._slot_text(slot)})"
            )

    def _assign_to_highlighted_slot(self) -> None:
        """Give the highlighted source row the highlighted destination slot."""
        if self._cursor_record() is None:
            self._say("no source record selected", refused=True)
            return
        slot = self._cursor_slot()
        if slot is None:
            self._say("no destination slot selected", refused=True)
            return
        self._assign(slot)

    def _unassign(self) -> None:
        current = self._cursor_record()
        if current is None:
            return
        index, record = current
        self._entry = ""
        self._entry_index = None
        if index in self._assignments:
            del self._assignments[index]
            self._refresh_states()
            self._say(f"unassigned {_record_name(record)}")
        else:
            self._say("that record is not assigned")

    def action_assign(self) -> None:
        slot = self._next_free()
        if slot is None:
            self._say("no free destination slot; type a target with digits")
            return
        self._assign(slot)

    def action_unassign(self) -> None:
        self._unassign()

    def action_assign_all(self) -> None:
        free = [
            slot
            for offset in range(self._count)
            if (slot := self._first + offset) not in self._used_slots()
            and self._is_free(slot)
        ]
        assigned = 0
        for index in self._visible_indices:
            if index in self._assignments:
                continue
            if not free:
                break
            self._assignments[index] = free.pop(0)
            assigned += 1
        self._entry = ""
        self._entry_index = None
        self._refresh_states()
        self._say(f"assigned {assigned} visible record(s) to free slots")

    def action_clear_all(self) -> None:
        self._assignments.clear()
        self._entry = ""
        self._entry_index = None
        self._refresh_states()
        self._say("cleared the map")

    def action_preview(self) -> None:
        current = self._cursor_record()
        if current is None:
            self._say("no source record selected")
            return
        _index, record = current
        if self._on_preview is None:
            self._say("preview: no adapter wired")
            return
        try:
            result = self._on_preview(record)
        except Exception as exc:
            self._say(f"preview failed: {exc}")
            return
        self._say(str(result) if result else f"previewed {_record_name(record)}")

    def action_cycle_source_view(self) -> None:
        """``F``: filter the source rows by the library favourite flag."""
        if not any(
            bool(getattr(record, "favourite", False)) for record in self._records
        ):
            self._say("no favourites in this import source")
            return
        views = ("all", "favs", "non-favs")
        index = views.index(self._source_view) if self._source_view in views else 0
        self._source_view = views[(index + 1) % len(views)]
        self._fill_source()
        self._refresh()
        label = {
            "all": "all",
            "favs": "favourites",
            "non-favs": "non-favourites",
        }[self._source_view]
        self._say(f"source view: {label}")

    def action_prelisten_overwrite(self) -> None:
        """``L``: audition a performance, borrowing voice slots if needed."""
        current = self._cursor_record()
        if current is None:
            self._say("no source record selected")
            return
        _index, record = current
        if self._on_preview is None:
            self._say("pre-listen: no adapter wired")
            return
        try:
            result = self._on_preview(record, overwrite=True)
        except Exception as exc:
            self._say(f"pre-listen failed: {exc}")
            return
        self._say(
            str(result) if result else f"pre-listened {_record_name(record)}"
        )

    def action_toggle_gate(self) -> None:
        self._check_protect()
        arm = getattr(self.app, "arm_write_with_popup", None)
        if callable(arm):
            try:
                arm(self._after_gate_toggle)
            except Exception as exc:
                self._say(f"write gate: {exc}")
            return
        action = getattr(self.app, "action_arm_write", None)
        if callable(action):
            try:
                action()
            except Exception as exc:
                self._say(f"write gate: {exc}")
                return
        self._after_gate_toggle()

    def _after_gate_toggle(self) -> None:
        armed = bool(getattr(self.gate, "armed", False))
        self._refresh()
        self._say(
            "write gate armed" if armed else "write gate locked",
            refused=not armed,
        )

    def action_confirm(self) -> None:
        if self._entry:
            self._say(
                f"target {self._entry} is not committed; press enter first",
                refused=True,
            )
            return
        if not self._assignments:
            self._say("assign at least one record before importing")
            return
        self._check_protect()
        self._refresh()
        if self._protect:
            self._say(
                "BulkPr is on; bulk writes are ignored. Press p to turn it off.",
                refused=True,
            )
            return
        gate = self.gate
        if gate is None or not getattr(gate, "armed", False):
            self._say("write gate is locked; press w to arm it", refused=True)
            return
        for index in sorted(self._assignments):
            if not (0 <= index < len(self._records)):
                continue
            step = self._state_for(index, self._records[index])
            if step.state == "refused":
                self._say(step.reason, refused=True)
                return
        self.dismiss(self.assignments)

    def action_protect_off(self) -> None:
        if self._on_protect_off is None:
            self._say("BulkPr: no protect control wired", refused=True)
            return
        try:
            ok = bool(self._on_protect_off())
        except Exception as exc:
            self._say(f"BulkPr: {exc}", refused=True)
            return
        self._check_protect()
        self._refresh()
        self._say(
            "BulkPr off" if ok else "BulkPr is still on; turn it off on the unit",
            refused=not ok,
        )

    def action_commit_entry(self) -> None:
        """``enter``: commit the typed target, or take the highlighted slot.

        While slash-search owns the keyboard, ``enter`` is a priority
        binding and reaches here before ``on_key`` ever sees it, so it
        must only end the search (keeping its filter) and commit
        nothing.  Otherwise, with digits pending the number becomes
        the highlighted source row's slot, in either pane.  With
        nothing pending, ``enter`` in the destination pane assigns
        that row the highlighted destination slot, and in the source
        pane it does nothing.
        """
        if self._search_active:
            self._end_search()
            return
        if self._entry:
            entry, self._entry = self._entry, ""
            self._entry_index = None
            try:
                slot = int(entry)
            except ValueError:
                self._say(f"{entry!r} is not a number", refused=True)
                return
            self._assign(slot)
            return
        if self._slot_focused():
            self._assign_to_highlighted_slot()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_switch_pane(self) -> None:
        """Move focus to the other pane (``tab`` / ``shift+tab``)."""
        if self._slot_focused():
            self._source_table().focus()
        else:
            self._slot_table().focus()

    def action_cursor_home(self) -> None:
        """Move the focused pane's cursor to its first row."""
        try:
            table = self._focused_table()
        except Exception:
            return
        if table.row_count:
            table.move_cursor(row=0)

    def action_cursor_end(self) -> None:
        """Move the focused pane's cursor to its last row."""
        try:
            table = self._focused_table()
        except Exception:
            return
        if table.row_count:
            table.move_cursor(row=table.row_count - 1)

    # --- events ---------------------------------------------------------

    def on_data_table_row_highlighted(
        self, event: DataTable.RowHighlighted
    ) -> None:
        # Moving either pane's cursor invalidates digits buffered
        # for ``enter``; the move itself assigns nothing.
        self._entry = ""
        self._entry_index = None
        if event.data_table.id == "source-table":
            # A source row with a slot pulls the destination cursor
            # along (focus stays put); a row without one leaves it.
            index = self._cursor_index()
            if index is not None:
                self._follow_source(index)
                self._show_cursor_status()

    # --- typed targets --------------------------------------------------

    #: Single printable keys bound on this screen; any other such key is
    #: a stray character (see :meth:`on_key`).  Digits and ``backspace``
    #: are bound too and handled before this set is consulted.
    _BOUND_KEYS = frozenset({"q", "u", "A", "U", "F", "l", "L", "w", "p", "s", " "})

    def _handle_search_key(self, event: Any, key: str) -> bool:
        """Handle a key while search owns input; return whether consumed."""
        if key in ("escape", "enter"):
            self._end_search(clear=key == "escape")
            return True
        if key == "backspace":
            self._search_query = self._search_query[:-1]
        else:
            char = getattr(event, "character", None)
            if not char or not char.isprintable():
                return False
            self._search_query += char
        self._fill_source()
        self._refresh()
        self._update_search_line()
        return True

    def on_key(self, event: Any) -> None:
        key = str(getattr(event, "key", ""))
        if self._search_active:
            if self._handle_search_key(event, key):
                event.stop()
            return
        if len(key) == 1 and key in "0123456789":
            current = self._cursor_record()
            if current is None:
                return
            if self._entry_index != current[0]:
                self._entry = ""
                self._entry_index = current[0]
            self._entry += key
            self._say(f"target {self._entry}  (enter commits, backspace edits)")
            event.stop()
            return
        if key == "backspace":
            if self._entry:
                self._entry = self._entry[:-1]
                self._say(f"target {self._entry or '-'}")
            else:
                self._unassign()
            event.stop()
            return
        if len(key) == 1 and key not in self._BOUND_KEYS and key.isprintable():
            # Stop the application's own bindings (`R`, `N`, `b`, `s`,
            # `o`, ...) while this modal owns the keyboard; hold the
            # character as pending entry text, and let `enter` refuse
            # it as not a number (or `ctrl+s` refuse it uncommitted).
            event.stop()
            current = self._cursor_record()
            if current is not None and self._entry_index != current[0]:
                self._entry = ""
                self._entry_index = current[0]
            self._entry += key
            self._say(f"target {self._entry}")


# Family naming alias.
SingleImportScreen = ImportSingleScreen
