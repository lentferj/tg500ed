# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Modal import progress with a meter and cooperative cancel.

The plan is already confirmed before this screen opens.  The app's worker
writes one record at a time and posts ``set_progress`` to the UI thread; this
screen only displays the meter, the current record and any failure.  ``esc``
or ``q`` asks the worker to stop after the record in flight, so the screen
stays up until the worker actually finishes.

Import phases (reading, backup, samples, writing) are reported through
:meth:`set_phase`; each phase that has been reported stays on the counters
line for the rest of the import, so a finished phase stays visible.
``set_progress`` remains the writing-phase report for existing workers.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import ProgressBar, Static

from tg500ed.ui.legend import Legend
from tg500ed.ui.status import status_class

__all__ = ["ImportProgressScreen"]

#: Phase keys ``set_phase`` accepts, in display order, with the label each
#: one gets on the counters line.  Earlier phases stay visible after later
#: ones start.
_PHASE_LABELS: tuple[tuple[str, str], ...] = (
    ("reading", "read"),
    ("backup", "backed up"),
    ("samples", "samples"),
    ("writing", "written"),
)


class ImportProgressScreen(ModalScreen[None]):
    """Show ``done/total``, the current record and a progress bar."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "request_stop", "Cancel"),
        Binding("q", "request_stop", "Cancel"),
        # Consume ``w``: arming/disarming during the write would take or drop
        # the gate under the running worker.
        Binding("w", "write_busy", "Please wait"),
    ]

    CSS = """
    ImportProgressScreen { align: center middle; }
    #import-progress-dialog {
        width: 78; height: auto; padding: 1 2; border: thick $accent;
    }
    #import-progress-title { height: auto; text-style: bold; }
    #import-progress-bar { height: auto; padding: 1 0; }
    #import-progress-phases { height: auto; }
    #import-progress-current { height: auto; }
    #import-progress-status { height: auto; padding-top: 1; }
    #import-progress-status.attention {
        background: $warning; color: #101010; text-style: bold;
    }
    #import-progress-status.refused {
        background: $error; color: $text; text-style: bold;
    }
    """

    def __init__(
        self,
        *,
        total: int,
        on_stop: Callable[[], None] | None = None,
        verb: str = "importing",
    ) -> None:
        super().__init__()
        self.total = max(0, int(total))
        self.done = 0
        self.current_slot: int | None = None
        self.current_name = ""
        self.failures = 0
        self._verb = str(verb)
        self._on_stop = on_stop
        self._request_stop = False
        self._status = ""
        self._watch_timer: Any = None
        #: ``phase -> (done, total)`` for every phase reported so far.
        self._phases: dict[str, tuple[int, int]] = {}

    def compose(self) -> ComposeResult:
        with Vertical(id="import-progress-dialog"):
            yield Static("", id="import-progress-title")
            yield ProgressBar(
                total=self.total or 1,
                show_eta=True,
                id="import-progress-bar",
            )
            yield Static("", id="import-progress-phases", markup=False)
            yield Static("", id="import-progress-current", markup=False)
            yield Static("", id="import-progress-status", markup=False)
            yield Legend(("esc / q cancel after this record",), cap=10)

    def on_mount(self) -> None:
        self._show()
        # The worker may fail before it can post a dismissal (for example a
        # BulkPr refusal).  The popup watches the app's running flag so it can
        # never leave the shell stuck behind a dead progress dialog.
        self._watch_timer = self.set_interval(0.4, self._watch_worker)

    def on_unmount(self) -> None:
        timer = self._watch_timer
        self._watch_timer = None
        if timer is not None:
            try:
                timer.stop()
            except Exception:
                pass

    def _dismiss_if_present(self) -> None:
        """Dismiss only while this screen is still on the app's stack.

        The interval can fire after the worker has already dismissed the
        dialog, or during shutdown.  A blind ``dismiss`` then pops the default
        screen and crashes with ``ScreenStackError``.
        """
        app = getattr(self, "app", None)
        stack = getattr(app, "screen_stack", ())
        if self not in stack:
            return
        try:
            self.dismiss(None)
        except Exception:
            pass

    def _worker_running(self) -> bool:
        """True while any write worker that owns this dialog is active.

        File imports set ``_import_running``; library wave sends set
        ``_library_wave_running``.  Watching only the former dismissed the
        dialog (and ignored Esc) while a library send was still writing.
        """
        app = getattr(self, "app", None)
        return bool(
            getattr(app, "_import_running", False)
            or getattr(app, "_library_wave_running", False)
        )

    def _watch_worker(self) -> None:
        if not self._worker_running():
            self._dismiss_if_present()

    def _show(self) -> None:
        slot = "" if self.current_slot is None else f"{self.current_slot:02d} "
        try:
            self.query_one("#import-progress-title", Static).update(
                f"{self._verb} {self.done}/{self.total}"
            )
            self.query_one("#import-progress-current", Static).update(
                f"{slot}{self.current_name or 'preparing ...'}"
            )
            status = self.query_one("#import-progress-status", Static)
            text = self._status
            if self.failures:
                text = (text + " · " if text else "") + f"{self.failures} failure(s)"
            status.update(text)
            kind = status_class(text)
            if self._request_stop and not kind:
                # "stopping after the current record ..." carries no word
                # the shared classifier treats as work in progress, but it
                # is shown with the same attention colour "cancelling"
                # used to get.
                kind = "attention"
            status.remove_class("attention")
            status.remove_class("refused")
            if kind:
                status.add_class(kind)
            bar = self.query_one("#import-progress-bar", ProgressBar)
            bar.update(total=max(self.total, 1), progress=self.done)
            self.query_one("#import-progress-phases", Static).update(
                self._phases_text()
            )
        except Exception:
            pass

    def _phases_text(self) -> str:
        """The counters line: reported phases only, then the failure count."""
        parts = [
            f"{label} {self._phases[phase][0]}/{self._phases[phase][1]}"
            for phase, label in _PHASE_LABELS
            if phase in self._phases
        ]
        parts.append(f"{self.failures} failed")
        return " · ".join(parts)

    @property
    def phase_counts(self) -> dict[str, tuple[int, int]]:
        """A copy of the per-phase ``(done, total)`` counters reported so far."""
        return dict(self._phases)

    def set_phase(self, phase: str, done: int, total: int) -> None:
        """Report progress for one phase: reading, backup, samples, writing.

        Phases keep their counters once reported, so earlier finished
        phases stay visible while later ones run.  An unknown phase is
        ignored rather than shown.
        """
        key = str(phase)
        if key not in dict(_PHASE_LABELS):
            return
        counts = (max(0, int(done)), max(0, int(total)))
        self._phases[key] = counts
        if key == "writing":
            self.done, self.total = counts
        self._show()

    def set_progress(
        self,
        done: int,
        total: int,
        slot: int | None = None,
        name: str = "",
        failures: int = 0,
    ) -> None:
        """Update the display; the worker calls this through the UI thread.

        Kept for existing workers: this is the writing phase, so it also
        feeds the ``written`` counter on the phases line.
        """
        self.done = int(done)
        self.total = max(0, int(total))
        self._phases["writing"] = (self.done, self.total)
        self.current_slot = slot
        self.current_name = str(name or "")
        self.failures = int(failures)
        self._show()

    def set_status(self, text: str) -> None:
        self._status = str(text)
        self._show()

    def action_request_stop(self) -> None:
        # A finished worker leaves this dialog with nothing to stop; Esc/q
        # must always be a way out, not a second request that nobody reads.
        if not self._worker_running():
            self._dismiss_if_present()
            return
        if self._request_stop:
            self._dismiss_if_present()
            return
        self._request_stop = True
        # Stay mounted: the watcher (and the worker finishing) dismiss
        # this dialog, not the first esc/q.
        self.set_status("stopping after the current record ...")
        if self._on_stop is not None:
            try:
                self._on_stop()
            except Exception:
                pass

    def action_write_busy(self) -> None:
        self.set_status("a write is running; the write gate is unchanged")

    @property
    def should_stop(self) -> bool:
        return self._request_stop
