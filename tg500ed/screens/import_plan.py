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

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, ClassVar

from rich.markup import escape as markup_escape
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static

from tg500 import importreview, sampleplan
from tg500ed.ui import slotlabels
from tg500ed.ui.legend import Legend
from tg500ed.ui.status import status_class

__all__ = ["ImportPlanScreen", "SamplePlanRow", "sample_plan_rows"]


@dataclass(frozen=True)
class SamplePlanRow:
    """One read-only row of the sample phase of an import plan."""

    number: int
    frames: int = 0
    rate: float | None = None
    target_slot: int = 0
    waveform: str = "-"
    role: str = "sample"


def _image_samples(image: Any) -> tuple[Any, ...]:
    """Return the source samples of a wave image, tolerating either shape."""
    samples = getattr(image, "samples", None)
    if samples is not None:
        return tuple(samples)
    collected: list[Any] = []
    for wave in getattr(image, "waveforms", ()) or ():
        collected.extend(getattr(wave, "samples", ()) or ())
    return tuple(collected)


def _sample_plan_row(entry: Any, image: Any, role: str) -> SamplePlanRow:
    """Build one sample or keymap row, filling what the image can supply."""
    number = getattr(entry, "source_number", 0)
    target_slot = getattr(entry, "target_slot", 0)
    waveform_number = getattr(entry, "waveform_number", 0)
    frames = 0
    waveform = f"W{waveform_number:02d}"
    if image is not None:
        for sample in _image_samples(image):
            if getattr(sample, "index", None) == number:
                frames = getattr(sample, "frames", 0)
                break
        for wave in getattr(image, "waveforms", ()) or ():
            if getattr(wave, "index", None) == waveform_number:
                waveform = str(getattr(wave, "name", waveform))
                break
    return SamplePlanRow(
        number=number,
        frames=frames,
        rate=None,
        target_slot=target_slot,
        waveform=waveform,
        role=role,
    )


def sample_plan_rows(plan: Any, image: Any = None) -> list[SamplePlanRow]:
    """Build the read-only sample-phase rows of an import plan."""
    if plan is None:
        return []
    rows: list[SamplePlanRow] = []
    for entry in getattr(plan, "samples", ()) or ():
        rows.append(_sample_plan_row(entry, image, "sample"))
    for entry in getattr(plan, "keymaps", ()) or ():
        rows.append(_sample_plan_row(entry, image, "keymap"))
    return rows


def _destination_slot(
    destination: Any, bank: Any, slot: Any
) -> tuple[str, bytes | None]:
    """Return ``(name, payload)`` a destination holds at ``bank``/``slot``.

    ``destination`` is either an ``importplan.Destination`` (queried via
    its ``payload(bank, slot)``/``name(bank, slot)`` methods) or a mapping
    ``{bank: {slot: (name, payload)}}``.  A missing slot is an empty
    slot: name ``""`` and payload ``None``.
    """
    if destination is None:
        return "", None
    if isinstance(destination, Mapping):
        slots = destination.get(bank) or {}
        entry = slots.get(slot) if isinstance(slots, Mapping) else None
        if entry is None:
            return "", None
        name, payload = entry
        return str(name or ""), bytes(payload) if payload is not None else None
    payload = destination.payload(bank, slot)
    name = destination.name(bank, slot)
    return str(name or ""), bytes(payload) if payload is not None else None


def _current_text(name: Any) -> str:
    """Display text for a destination name: ``(empty)``, ``?``, or the name."""
    if name is None:
        return "?"
    text = str(name).strip()
    return text or "(empty)"


def _state_cell(state: str) -> Text | str:
    """State cell text, red for destructive rows and dim for skips."""
    if state in ("overwrite", "refused"):
        return Text(state, style="bold red")
    if state == "identical":
        return Text(state, style="dim")
    return state


def _source_number(step: Any) -> int:
    """The step's source-bank number, or 0 when it is not a usable int."""
    try:
        return int(getattr(step, "source_number", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _source_cell(step: Any) -> str:
    """Source name with the ``(s)`` marker and provenance suffix.

    ``[source_bank NN]`` is appended when the step names its source bank.
    The whole cell is markup-escaped so a user name such as ``[b]Gold``
    renders literally instead of styling the row.
    """
    text = str(getattr(step, "source_name", "") or "-")
    if sampleplan.payload_needs_samples(
        getattr(step, "kind", None), getattr(step, "data", b"")
    ):
        text += " (s)"
    source_bank = str(getattr(step, "source_bank", "") or "")
    if source_bank:
        text += f" [{source_bank} {_source_number(step):02d}]"
    return markup_escape(text)


def _target_cell(step: Any, bank_kinds: Mapping[str, str] | None) -> str:
    """Browser slot id when bank kinds are known, else ``"<bank> NN"``."""
    target = getattr(step, "target", None)
    bank = getattr(target, "bank", "?")
    try:
        number = int(getattr(target, "slot", 0))
    except (TypeError, ValueError):
        number = 0
    if bank_kinds is None:
        return f"{bank} {number:02d}"
    kind = bank_kinds.get(str(bank))
    if kind is None:
        kind = str(getattr(step, "kind", "") or "")
    return slotlabels.slot_id(str(bank), str(kind), number)


def _role_cell(
    step: Any, index: int, parents: Mapping[int, str] | None
) -> str:
    """``selected``, ``dependency of <parent>``, or plain ``dependency``."""
    if getattr(step, "root", False):
        return "selected"
    parent = parents.get(index) if parents is not None else None
    if parent:
        return markup_escape(f"dependency of {parent}")
    return "dependency"


def _review_suffix(counts: importreview.ReviewCounts, dependencies: int) -> str:
    """The per-state counts suffix appended to the plan summary."""
    return (
        f" · {counts.writes} write{'s' if counts.writes != 1 else ''}"
        f" · {counts.overwrites} named overwrite"
        f"{'s' if counts.overwrites != 1 else ''}"
        f" · {counts.identical} identical (skipped)"
        f" · {dependencies} dependency record{'s' if dependencies != 1 else ''}"
    )


class ImportPlanScreen(ModalScreen[Any | None]):
    """Review an import plan and confirm it once the gate is armed.

    When a destination or ready-made review rows are supplied, each step
    also shows the destination's current name and its review state, and
    the summary gains the per-state counts.
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "cancel", "Cancel"),
        Binding("q", "cancel", "Cancel"),
        Binding("w", "arm_write", "Arm write", show=True),
        Binding("p", "protect_off", "BulkPr off", show=True),
        Binding("v", "cycle_verify", "Verify", show=True),
        Binding("ctrl+s", "confirm", "Import", show=True, priority=True),
    ]

    CSS = """
    ImportPlanScreen { align: center middle; }
    #import-plan-dialog {
        width: 108; max-width: 98%; height: 85%; max-height: 92%;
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
    #import-plan-samples-title { height: auto; text-style: bold; }
    #import-plan-samples { height: 8; }
    #import-plan-verify { height: auto; color: $text-muted; }
    #import-plan-panel.required {
        background: $error; color: $text; text-style: bold;
    }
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

    def __init__(  # noqa: PLR0913 - the optional review seams are keyword-only
        self,
        plan: Any,
        *,
        gate: Any = None,
        title: str = "Import plan",
        protect_check: Callable[[], bool] | None = None,
        on_protect_off: Callable[[], bool] | None = None,
        sample_plan: Any = None,
        image: Any = None,
        panel_assignment_required: bool = True,
        sample_warnings: Iterable[str] = (),
        destination: Any = None,
        review_steps: Any = None,
        bank_kinds: Mapping[str, str] | None = None,
        parents: Mapping[int, str] | None = None,
    ) -> None:
        """Hold ``plan`` for review.

        ``destination`` optionally supplies what each target slot currently
        holds, either as an ``importplan.Destination`` (read through its
        ``payload(bank, slot)``/``name(bank, slot)`` methods) or as a
        mapping ``{bank: {slot: (name, payload)}}``.  ``review_steps``
        optionally supplies ready-made ``tg500.importreview.ReviewStep``
        rows keyed by ``(bank, slot)``; those win over rows recomputed
        from ``destination``.  With neither, the screen renders exactly
        as it did before review states existed: five columns and no
        counts line.

        ``bank_kinds`` optionally maps each target bank key to its kind;
        when given, the target cell is the browser slot id (``I1-00``)
        instead of ``"<bank> NN"``.  ``parents`` optionally maps a
        dependency step's index to its selected parent's source name;
        those rows read ``dependency of <name>`` instead of plain
        ``dependency``.  The source cell always appends
        ``[source_bank NN]`` provenance when the step names a source
        bank.  With neither mapping, the target and role cells render
        exactly as before.
        """
        super().__init__()
        self._plan = plan
        self._gate = gate
        self._title = str(title)
        self._protect_check = protect_check
        self._on_protect_off = on_protect_off
        self._sample_plan = sample_plan
        self._image = image
        self._panel_assignment_required = panel_assignment_required
        self._sample_warnings = tuple(sample_warnings)
        self._destination = destination
        self._given_review_steps = (
            tuple(review_steps) if review_steps is not None else None
        )
        self._bank_kinds = dict(bank_kinds) if bank_kinds is not None else None
        self._parents = dict(parents) if parents is not None else None
        self._review_steps: tuple[importreview.ReviewStep, ...] | None = None
        self._review_counts: importreview.ReviewCounts | None = None
        self._protect = False
        self._notice = ""
        self._verify_modes = ("full", "headers", "off")
        try:
            initial = str(getattr(self.app, "_import_sample_verify", "full"))
        except Exception:
            initial = "full"
        self._verify_index = (
            self._verify_modes.index(initial) if initial in self._verify_modes else 0
        )

    @property
    def plan(self) -> Any:
        return self._plan

    @property
    def sample_plan(self) -> Any:
        return self._sample_plan

    @property
    def gate(self) -> Any:
        gate = self._gate
        if gate is None:
            gate = getattr(self.app, "gate", None)
            self._gate = gate
        return gate

    @property
    def review_steps(self) -> tuple[importreview.ReviewStep, ...] | None:
        """The per-step review rows built at mount, or ``None`` without any."""
        return self._review_steps

    @property
    def review_counts(self) -> importreview.ReviewCounts | None:
        """The per-state counts folded from ``review_steps``, if any."""
        return self._review_counts

    @property
    def bank_kinds(self) -> dict[str, str] | None:
        """The target bank-key -> kind mapping, if one was supplied."""
        return self._bank_kinds

    @property
    def parents(self) -> dict[int, str] | None:
        """The dependency step index -> parent name mapping, if supplied."""
        return self._parents

    def _build_review_steps(
        self, steps: list[Any]
    ) -> list[importreview.ReviewStep]:
        """One review row per plan step; supplied rows win over recomputation."""
        given: dict[tuple[Any, Any], importreview.ReviewStep] = {}
        for review_step in self._given_review_steps or ():
            given.setdefault((review_step.bank, review_step.slot), review_step)
        built: list[importreview.ReviewStep] = []
        for index, step in enumerate(steps):
            bank = getattr(step.target, "bank", "")
            slot = getattr(step.target, "slot", 0)
            supplied = given.get((bank, slot))
            if supplied is not None:
                built.append(supplied)
                continue
            current_name, current = _destination_slot(
                self._destination, bank, slot
            )
            built.append(
                importreview.classify(
                    index=index,
                    name=str(getattr(step, "source_name", "") or ""),
                    bank=str(bank),
                    slot=int(slot),
                    payload=bytes(getattr(step, "data", b"") or b""),
                    current=current,
                    current_name=current_name,
                )
            )
        return built

    def _summary_text(self, steps: list[Any], *, has_review: bool) -> str:
        """The summary sentence, with the per-state counts when reviewed."""
        roots = sum(1 for step in steps if getattr(step, "root", False))
        dependencies = len(steps) - roots
        summary = (
            f"{len(steps)} record(s): {roots} selected, "
            f"{dependencies} dependenc{'y' if dependencies == 1 else 'ies'} "
            "· this overwrites stored memory"
        )
        if has_review and self._review_counts is not None:
            dependency_records = sum(
                1 for step in steps if getattr(step, "root", False) is False
            )
            summary += _review_suffix(self._review_counts, dependency_records)
        return summary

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
            yield Static(
                "Sample phase (sent before records)", id="import-plan-samples-title"
            )
            yield DataTable(
                id="import-plan-samples", cursor_type="row", zebra_stripes=True
            )
            yield Static("", id="import-plan-panel", markup=False)
            yield Static("", id="import-plan-verify", markup=False)
            yield Static("", id="import-plan-status", markup=False)
            yield Legend(
                ("↑↓ move", "w arm", "p BulkPr off", "ctrl+s import", "esc cancel"),
                cap=10,
            )

    def on_mount(self) -> None:
        self._protect = self._protect_is_on()
        table = self.query_one("#import-plan-table", DataTable)
        steps = list(getattr(self._plan, "steps", ()) or ())
        has_review = (
            self._destination is not None or self._given_review_steps is not None
        )
        review_steps: list[importreview.ReviewStep] = []
        columns = ["#", "kind", "source", "target", "role"]
        if has_review:
            review_steps = self._build_review_steps(steps)
            self._review_steps = tuple(review_steps)
            self._review_counts = importreview.summarise(review_steps)
            columns += ["current", "state"]
        for column in columns:
            table.add_column(column)
        for index, step in enumerate(steps):
            row: list[Any] = [
                str(index),
                str(getattr(step, "kind", "")),
                _source_cell(step),
                _target_cell(step, self._bank_kinds),
                _role_cell(step, index, self._parents),
            ]
            if has_review:
                review_step = review_steps[index]
                row.append(_current_text(review_step.replaces))
                row.append(_state_cell(review_step.state))
            table.add_row(*row)
        summary = self._summary_text(steps, has_review=has_review)
        self.query_one("#import-plan-summary", Static).update(summary)
        self._render_sample_phase()
        self._set_verify_text()

        notes: list[str] = []
        for warning in getattr(self._plan, "warnings", ()) or ():
            notes.append(f"warning: {warning}")
        for skipped in getattr(self._plan, "skipped", ()) or ():
            notes.append(f"skipped: {skipped}")
        for warning in self._sample_warnings:
            notes.append(f"sample: {warning}")
        self.query_one("#import-plan-notes", Static).update("\n".join(notes))
        self._refresh_gate()
        if self._protect:
            self._say(
                "BulkPr is on; bulk writes are ignored. Press p to turn it off.",
                refused=True,
            )
        if steps:
            table.focus()

    def _render_sample_phase(self) -> None:
        """Render the read-only sample phase and its summary suffix."""
        rows = sample_plan_rows(self._sample_plan, self._image)
        if rows:
            sample_count = sum(1 for row in rows if row.role == "sample")
            keymap_count = sum(1 for row in rows if row.role == "keymap")
            summary_static = self.query_one("#import-plan-summary", Static)
            summary = str(summary_static.content)
            summary += f" · {sample_count} sample(s), {keymap_count} keymap(s)"
            summary_static.update(summary)

        sample_title = self.query_one("#import-plan-samples-title", Static)
        sample_table = self.query_one("#import-plan-samples", DataTable)
        for column in ("#", "rate/frames", "target", "waveform", "role"):
            sample_table.add_column(column)
        if rows:
            for row in rows:
                if row.rate is not None:
                    rate_frames = f"{row.rate:.0f} Hz · {row.frames} fr"
                elif row.frames:
                    rate_frames = f"{row.frames} fr"
                else:
                    rate_frames = "-"
                sample_table.add_row(
                    f"S{row.number:02d}",
                    rate_frames,
                    f"{row.target_slot:02d}",
                    row.waveform,
                    row.role,
                )
        else:
            sample_title.display = False
            sample_table.display = False

        panel = self.query_one("#import-plan-panel", Static)
        if self._panel_assignment_required and rows:
            panel.update(
                "panel step after this import: waveform Enable/From/To "
                "; use Assign waveforms (A); names on panel"
            )
            panel.add_class("required")
        else:
            panel.update("")
            panel.remove_class("required")

    @property
    def verify_mode(self) -> str:
        return self._verify_modes[self._verify_index]

    def _set_verify_text(self) -> None:
        try:
            text = self.query_one("#import-plan-verify", Static)
        except Exception:
            return
        text.update(
            f"Sample verification: {self.verify_mode} (press v to cycle: "
            "full / headers / off)"
        )
        try:
            setattr(  # noqa: B010 - the app owns this dynamic option
                self.app, "_import_sample_verify", self.verify_mode
            )
        except Exception:
            pass

    def action_cycle_verify(self) -> None:
        self._verify_index = (self._verify_index + 1) % len(self._verify_modes)
        self._set_verify_text()
        self._say(f"sample verification: {self.verify_mode}")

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
        arm = getattr(self.app, "arm_write_with_popup", None)
        if callable(arm):
            try:
                arm(self._after_arm)
            except Exception as exc:
                self._say(f"write gate: {exc}", refused=True)
            return
        action = getattr(self.app, "action_arm_write", None)
        if callable(action):
            try:
                action()
            except Exception as exc:
                self._say(f"write gate: {exc}", refused=True)
                return
        self._after_arm()

    def _after_arm(self) -> None:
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

    def _confirm_prompt_text(self) -> str:
        """The wording the old generic confirmation used for this plan."""
        steps = len(list(getattr(self._plan, "steps", ()) or ()))
        if self._review_counts is not None:
            writes = self._review_counts.writes + self._review_counts.overwrites
            return (
                f"Write {writes} record(s)? "
                f"{self._review_counts.overwrites} of them replace a named "
                "program. This overwrites stored memory."
            )
        return f"Write {steps} record(s)? This overwrites stored memory."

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
        # The named fence in the app is now the only destructive
        # confirmation; this screen only hands the reviewed plan back.
        self.dismiss(self._plan)

    def action_cancel(self) -> None:
        self.dismiss(None)
