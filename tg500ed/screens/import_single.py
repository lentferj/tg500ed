# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Single / multiple import mapping screen.

One table, one row per source record in file order: ``#``, ``name``,
``target``, ``state`` and ``target now``.  ``target`` is ``--`` until
assigned; ``state`` says whether the chosen destination slot is free or will
be overwritten; ``target now`` shows what the chosen target bank already
holds at the same lot, so the user can judge a move before making it.
The user maps with ``space``, typed digits (``enter`` commits), ``A``/``U``.
``ctrl+s`` answers with the map; the app builds the real plan, takes the
safety backup and writes through the shared gate and session.

This screen sends nothing itself.  It is the tg500ed adaptation of the
family's single/multiple mapping page.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static

from tg500 import sampleplan
from tg500ed.ui.legend import Legend
from tg500ed.ui.status import status_class

__all__ = ["ImportSingleScreen", "SingleImportScreen"]


def _record_number(record: Any) -> int:
    number = getattr(record, "mn", None)
    if number is None:
        number = getattr(record, "index", 0)
    if number is None:
        return 0
    try:
        return int(number)
    except (TypeError, ValueError):
        return 0


class ImportSingleScreen(ModalScreen[list[tuple[Any, int]] | None]):
    """Assign source records to explicit destination slots."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "cancel", "Cancel"),
        Binding("q", "cancel", "Cancel"),
        Binding("space", "assign", "Assign", show=True),
        Binding("enter", "commit_entry", "Commit target", show=False, priority=True),
        Binding("u", "unassign", "Unassign", show=True),
        Binding("A", "assign_all", "All", show=True),
        Binding("U", "clear_all", "Clear", show=True),
        Binding("F", "cycle_source_view", "Favourites", show=True),
        Binding("l", "preview", "Preview", show=True),
        Binding("L", "prelisten_overwrite", "Pre-listen (overwrite)", show=True),
        Binding("w", "toggle_gate", "Write gate", show=True),
        Binding("p", "protect_off", "BulkPr off", show=True),
        Binding("ctrl+s", "confirm", "Import", show=True, priority=True),
    ]

    CSS = """
    ImportSingleScreen { align: center middle; }
    #single-import {
        width: 100; height: 90%; max-height: 92%;
        padding: 1 2; border: thick $accent;
    }
    #single-import-title { height: auto; text-style: bold; }
    #single-import-source { height: auto; color: $text-muted; }
    #single-import-gate { height: auto; text-style: bold; }
    #single-import-gate.locked {
        background: $error; color: $text; text-style: bold;
    }
    #single-import-table { height: 1fr; }
    #single-import-status { height: auto; color: $warning; padding-top: 1; }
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
        slot_names: list[str] | None = None,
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
        self._first = int(first)
        self._count = int(count)
        self._slot_names = list(slot_names or [])
        self._source_label = str(source_label)
        self._gate = gate
        self._on_preview = on_preview
        self._title = str(title)
        self._protect_check = protect_check
        self._on_protect_off = on_protect_off
        self._protect = False
        self._source_view = "all"
        self._visible_indices: list[int] = list(range(len(self._records)))
        self._assignments: dict[int, int] = {}
        for key, value in (initial_assignments or {}).items():
            try:
                index = int(key)
                slot = int(value)
            except (TypeError, ValueError):
                continue
            if 0 <= index < len(self._records) and self._first <= slot < (
                self._first + self._count
            ):
                self._assignments[index] = slot
        self._entry = ""
        self._entry_index: int | None = None
        self._notice = ""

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

    def _is_free(self, slot: int) -> bool:
        name = self._slot_name(slot).strip()
        return not name or name.upper().startswith("INIT")

    def _slot_text(self, slot: int) -> str:
        name = self._slot_name(slot).strip()
        if not name:
            return "free"
        if name.upper().startswith("INIT"):
            return "free"
        return f"used: {name}"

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

    def _target_now(self, index: int, record: Any) -> str:
        """The chosen target bank's current content at the same lot.

        The source number is used when it names a slot in the target bank;
        a sparse source (or a different bank range) falls back to the row's
        ordinal.  This is a read-only reference: ``target``/``state`` still
        describe the slot the user actually assigned.
        """
        number = _record_number(record)
        slot = self._first + number
        if not (self._first <= slot < self._first + self._count):
            slot = self._first + index
        if not (self._first <= slot < self._first + self._count):
            return "--"
        name = self._slot_name(slot).strip()
        return name or "(empty)"

    def _used_slots(self) -> set[int]:
        return set(self._assignments.values())

    def _next_free(self) -> int | None:
        used = self._used_slots()
        for offset in range(self._count):
            slot = self._first + offset
            if slot not in used and self._is_free(slot):
                return slot
        return None

    def _cursor_record(self) -> tuple[int, Any] | None:
        try:
            row = self.query_one("#single-import-table", DataTable).cursor_row
        except Exception:
            return None
        if not isinstance(row, int) or not (0 <= row < len(self._visible_indices)):
            return None
        index = self._visible_indices[row]
        return index, self._records[index]

    # --- layout ---------------------------------------------------------

    def compose(self) -> ComposeResult:
        with Vertical(id="single-import"):
            yield Static(self._title, id="single-import-title")
            yield Static("", id="single-import-source", markup=False)
            yield Static("", id="single-import-gate", markup=False)
            yield DataTable(
                id="single-import-table", cursor_type="row", zebra_stripes=True
            )
            yield Static("", id="single-import-status", markup=False)
            yield Legend(
                (
                    "space assign",
                    "digits target",
                    "enter commit",
                    "u unassign",
                    "A all",
                    "U clear",
                    "F favs",
                    "w gate",
                    "ctrl+s import",
                    "l preview",
                    "L pre-listen overwrite",
                    "esc cancel",
                ),
                cap=12,
            )

    def on_mount(self) -> None:
        table = self.query_one("#single-import-table", DataTable)
        for column in ("#", "name", "target", "state", "target now", "non-ROM"):
            table.add_column(column)
        self._check_protect()
        self._fill()
        self._refresh()
        table.focus()

    def _check_protect(self) -> None:
        if self._protect_check is None:
            self._protect = False
            return
        try:
            self._protect = bool(self._protect_check())
        except Exception:
            self._protect = False

    # --- drawing --------------------------------------------------------

    def _fill(self) -> None:
        try:
            table = self.query_one("#single-import-table", DataTable)
        except Exception:
            return
        previous = table.cursor_row
        table.clear()
        self._visible_indices = [
            index
            for index, record in enumerate(self._records)
            if self._source_view == "all"
            or (
                self._source_view == "favs"
                and bool(getattr(record, "favourite", False))
            )
            or (
                self._source_view == "non-favs"
                and not bool(getattr(record, "favourite", False))
            )
        ]
        for index in self._visible_indices:
            record = self._records[index]
            assigned = self._assignments.get(index)
            target = "--" if assigned is None else f"{assigned:02d}"
            state = "-" if assigned is None else self._slot_text(assigned)
            name = str(getattr(record, "name", record))
            if sampleplan.record_needs_samples(record):
                name += " (s)"
            table.add_row(
                f"{_record_number(record):02d}",
                name,
                target,
                state,
                self._target_now(index, record),
                self._non_rom_voice_count(record),
            )
        if isinstance(previous, int) and self._visible_indices:
            try:
                table.move_cursor(row=min(previous, len(self._visible_indices) - 1))
            except Exception:
                pass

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
                f"destination: {self._bank_label} {self._first:02d}-"
                f"{self._first + self._count - 1:02d}"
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
        try:
            status = self.query_one("#single-import-status", Static)
            status.update(self._notice)
            kind = status_class(self._notice, refused=refused)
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
                f"target must be {self._first:02d}-{self._first + self._count - 1:02d}"
            )
            return
        owner = next(
            (key for key, value in self._assignments.items() if value == slot),
            None,
        )
        if owner is not None and owner != index:
            self._say(f"slot {slot:02d} is already assigned to another record")
            return
        self._assignments[index] = slot
        self._entry = ""
        self._entry_index = None
        self._fill()
        self._say(
            f"{getattr(record, 'name', record)} -> {slot:02d} ({self._slot_text(slot)})"
        )

    def _unassign(self) -> None:
        current = self._cursor_record()
        if current is None:
            return
        index, record = current
        if index in self._assignments:
            del self._assignments[index]
            self._fill()
            self._say(f"unassigned {getattr(record, 'name', record)}")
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
        self._fill()
        self._say(f"assigned {assigned} visible record(s) to free slots")

    def action_clear_all(self) -> None:
        self._assignments.clear()
        self._entry = ""
        self._entry_index = None
        self._fill()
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
        self._say(
            str(result) if result else f"previewed {getattr(record, 'name', record)}"
        )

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
        self._fill()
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
            str(result) if result else f"pre-listened {getattr(record, 'name', record)}"
        )

    def action_toggle_gate(self) -> None:
        self._check_protect()
        action = getattr(self.app, "action_arm_write", None)
        if callable(action):
            try:
                action()
            except Exception as exc:
                self._say(f"write gate: {exc}")
                return
        armed = bool(getattr(self.gate, "armed", False))
        self._refresh()
        self._say(
            "write gate armed" if armed else "write gate locked",
            refused=not armed,
        )

    def action_confirm(self) -> None:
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
        """``enter``: commit the typed target to the highlighted record."""
        if not self._entry:
            return
        try:
            slot = int(self._entry)
        except ValueError:
            self._say("target must be a number")
            self._entry = ""
            return
        self._entry = ""
        self._assign(slot)

    def action_cancel(self) -> None:
        self.dismiss(None)

    # --- typed targets --------------------------------------------------

    def on_key(self, event: Any) -> None:
        key = str(getattr(event, "key", ""))
        if key in "0123456789":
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


# Family naming alias.
SingleImportScreen = ImportSingleScreen
