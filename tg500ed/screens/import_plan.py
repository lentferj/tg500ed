# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Import plan review screen.

Holds a resolved plan so the user can review every write, arm the gate with
``w`` and confirm with ``ctrl+s`` **without rebuilding the map**.  A locked
gate refuses in place with the red alarm styling; it never dismisses the
plan.  The screen sends nothing: the app owns the safety backup, the shared
session, the read-back and the undo inverse.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static

from tg500ed.ui.legend import Legend
from tg500ed.ui.status import status_class

__all__ = ["ImportPlanScreen"]


class ImportPlanScreen(ModalScreen[Any | None]):
    """Review an import plan and confirm it once the gate is armed."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "cancel", "Cancel"),
        Binding("q", "cancel", "Cancel"),
        Binding("w", "arm_write", "Arm write", show=True),
        Binding("p", "protect_off", "BulkPr off", show=True),
        Binding("ctrl+s", "confirm", "Import", show=True, priority=True),
    ]

    CSS = """
    ImportPlanScreen { align: center middle; }
    #import-plan-dialog {
        width: 108; height: 85%; max-height: 92%;
        padding: 1 2; border: thick $accent;
    }
    #import-plan-title { height: auto; text-style: bold; }
    #import-plan-summary { height: auto; color: $text-muted; }
    #import-plan-gate {
        height: auto; text-style: bold; padding: 1 0 0 0;
    }
    #import-plan-gate.locked {
        background: $error; color: $text; text-style: bold;
    }
    #import-plan-protect { height: auto; padding: 0 1; }
    #import-plan-protect.on {
        background: $error; color: $text; text-style: bold;
    }
    #import-plan-protect.off { color: $text-muted; }
    #import-plan-table { height: 1fr; }
    #import-plan-notes { height: auto; color: $warning; }
    #import-plan-status {
        height: auto; padding: 0 1;
    }
    #import-plan-status.attention {
        background: $warning; color: #101010; text-style: bold;
    }
    #import-plan-status.refused {
        background: $error; color: $text; text-style: bold;
    }
    """

    def __init__(
        self,
        plan: Any,
        *,
        gate: Any = None,
        title: str = "Import plan",
        protect_check: Callable[[], bool] | None = None,
        on_protect_off: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__()
        self._plan = plan
        self._gate = gate
        self._title = str(title)
        self._protect_check = protect_check
        self._on_protect_off = on_protect_off
        self._protect = False
        self._notice = ""

    @property
    def plan(self) -> Any:
        return self._plan

    @property
    def gate(self) -> Any:
        gate = self._gate
        if gate is None:
            gate = getattr(self.app, "gate", None)
            self._gate = gate
        return gate

    def compose(self) -> ComposeResult:
        with Vertical(id="import-plan-dialog"):
            yield Static(self._title, id="import-plan-title")
            yield Static("", id="import-plan-summary", markup=False)
            yield Static("", id="import-plan-gate", markup=False)
            yield Static("", id="import-plan-protect", markup=False)
            yield DataTable(
                id="import-plan-table", cursor_type="row", zebra_stripes=True
            )
            yield Static("", id="import-plan-notes", markup=False)
            yield Static("", id="import-plan-status", markup=False)
            yield Legend(
                ("↑↓ move", "w arm", "p BulkPr off", "ctrl+s import", "esc cancel"),
                cap=10,
            )

    def on_mount(self) -> None:
        self._protect = self._protect_is_on()
        table = self.query_one("#import-plan-table", DataTable)
        for column in ("#", "kind", "source", "target", "role"):
            table.add_column(column)
        steps = list(getattr(self._plan, "steps", ()) or ())
        for index, step in enumerate(steps):
            table.add_row(
                str(index),
                str(getattr(step, "kind", "")),
                str(getattr(step, "source_name", "") or "-"),
                f"{getattr(step.target, 'bank', '?')} "
                f"{getattr(step.target, 'slot', 0):02d}",
                "selected" if getattr(step, "root", False) else "dependency",
            )
        roots = sum(1 for step in steps if getattr(step, "root", False))
        dependencies = len(steps) - roots
        self.query_one("#import-plan-summary", Static).update(
            f"{len(steps)} record(s): {roots} selected, "
            f"{dependencies} dependenc{'y' if dependencies == 1 else 'ies'} "
            "· this overwrites stored memory"
        )
        notes: list[str] = []
        for warning in getattr(self._plan, "warnings", ()) or ():
            notes.append(f"warning: {warning}")
        for skipped in getattr(self._plan, "skipped", ()) or ():
            notes.append(f"skipped: {skipped}")
        self.query_one("#import-plan-notes", Static).update("\n".join(notes))
        self._refresh_gate()
        if self._protect:
            self._say(
                "BulkPr is on; bulk writes are ignored. Press p to turn it off.",
                refused=True,
            )
        if steps:
            table.focus()

    def _refresh_gate(self) -> None:
        armed = bool(getattr(self.gate, "armed", False))
        text = (
            "Write gate: ARMED"
            if armed
            else ("Write gate: locked — press w to arm it (full safety backup)")
        )
        try:
            gate = self.query_one("#import-plan-gate", Static)
            gate.update(text)
            if armed:
                gate.remove_class("locked")
            else:
                gate.add_class("locked")
        except Exception:
            pass
        try:
            protect = self.query_one("#import-plan-protect", Static)
            if self._protect:
                protect.update(
                    "BulkPr: ON — bulk writes are ignored; press p to turn it off"
                )
                protect.remove_class("off")
                protect.add_class("on")
            else:
                protect.update("BulkPr: off")
                protect.remove_class("on")
                protect.add_class("off")
        except Exception:
            pass

    def _protect_is_on(self) -> bool:
        if self._protect_check is None:
            return False
        try:
            return bool(self._protect_check())
        except Exception:
            return False

    def _say(self, text: str, *, refused: bool = False) -> None:
        self._notice = str(text)
        try:
            status = self.query_one("#import-plan-status", Static)
            status.update(self._notice)
            kind = status_class(self._notice, refused=refused)
            status.remove_class("attention")
            status.remove_class("refused")
            if kind:
                status.add_class(kind)
        except Exception:
            pass

    def action_arm_write(self) -> None:
        action = getattr(self.app, "action_arm_write", None)
        if callable(action):
            try:
                action()
            except Exception as exc:
                self._say(f"write gate: {exc}", refused=True)
                return
        self._refresh_gate()
        armed = bool(getattr(self.gate, "armed", False))
        self._say(
            "write gate armed" if armed else "write gate locked",
            refused=not armed,
        )

    def action_protect_off(self) -> None:
        if self._on_protect_off is None:
            self._say("BulkPr: no protect control wired", refused=True)
            return
        try:
            ok = bool(self._on_protect_off())
        except Exception as exc:
            self._say(f"BulkPr: {exc}", refused=True)
            return
        self._protect = self._protect_is_on()
        self._refresh_gate()
        self._say(
            "BulkPr off"
            if ok and not self._protect
            else "BulkPr is still on; turn it off on the unit",
            refused=not ok or self._protect,
        )

    def action_confirm(self) -> None:
        self._protect = self._protect_is_on()
        self._refresh_gate()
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
        from vinsynlib.ui.confirm import ConfirmScreen

        steps = len(list(getattr(self._plan, "steps", ()) or ()))

        def decided(answer: bool | None) -> None:
            if answer:
                self.dismiss(self._plan)

        self.app.push_screen(
            ConfirmScreen(
                f"Write {steps} record(s)? This overwrites stored memory.",
                confirm="Import",
                cancel="Cancel",
                danger=True,
            ),
            decided,
        )

    def action_cancel(self) -> None:
        self.dismiss(None)
