# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Modal library-ingest progress with a meter and cooperative cancel.

The caller owns the ingest worker: it posts ``set_progress`` (and any
``set_status`` line) to the UI thread while this screen only displays the
meter, the current path/name and the status.  ``esc`` or ``q`` records a
stop request and invokes the ``on_stop`` callback once, asking the worker
to stop cooperatively after the item in flight; this screen deliberately
stays mounted until the caller dismisses it through
:meth:`dismiss_if_present`.  It never inspects any app-level running flag.

Update methods are safe to call before mount and after removal: they store
the new values whether or not the widgets are currently queryable.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import ProgressBar, Static

from tg500ed.ui.legend import Legend
from tg500ed.ui.status import status_class

__all__ = ["LibraryIngestProgressScreen"]


class LibraryIngestProgressScreen(ModalScreen[None]):
    """Show ``done/total``, the current path and a progress bar."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "request_stop", "Cancel"),
        Binding("q", "request_stop", "Cancel"),
    ]

    CSS = """
    LibraryIngestProgressScreen { align: center middle; }
    #library-ingest-progress-dialog {
        width: 78; height: auto; padding: 1 2; border: thick $accent;
    }
    #library-ingest-progress-title { height: auto; text-style: bold; }
    #library-ingest-progress-bar { height: auto; padding: 1 0; }
    #library-ingest-progress-current { height: auto; }
    #library-ingest-progress-status { height: auto; padding-top: 1; }
    #library-ingest-progress-status.attention {
        background: $warning; color: #101010; text-style: bold;
    }
    #library-ingest-progress-status.refused {
        background: $error; color: $text; text-style: bold;
    }
    """

    def __init__(
        self,
        verb: str = "importing",
        on_stop: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.done = 0
        self.total = 0
        self.current = ""
        self.current_path = ""
        self.current_name = ""
        self._verb = str(verb) if str(verb) else "importing"
        self._on_stop = on_stop
        self._request_stop = False
        self._status = ""

    @property
    def verb(self) -> str:
        return self._verb

    @verb.setter
    def verb(self, value: str) -> None:
        self._verb = str(value)

    def compose(self) -> ComposeResult:
        with Vertical(id="library-ingest-progress-dialog"):
            yield Static("", id="library-ingest-progress-title")
            yield ProgressBar(
                total=self.total or 1,
                show_eta=True,
                id="library-ingest-progress-bar",
            )
            yield Static("", id="library-ingest-progress-current", markup=False)
            yield Static("", id="library-ingest-progress-status", markup=False)
            yield Legend(("esc / q cancel after this file",), cap=10)

    def on_mount(self) -> None:
        self._show()

    def dismiss_if_present(self) -> bool:
        """Dismiss only while this screen is still on the app's stack.

        Returns ``True`` when this call dismissed the screen and ``False``
        when it was not present (or the dismissal failed), so a caller or a
        late worker callback can never pop the default screen by mistake.
        """
        try:
            app = getattr(self, "app", None)
        except Exception:
            return False
        stack = getattr(app, "screen_stack", ())
        if self not in stack:
            return False
        try:
            self.dismiss(None)
        except Exception:
            return False
        return True

    def _dismiss_if_present(self) -> bool:
        return self.dismiss_if_present()

    def _show(self) -> None:
        try:
            self.query_one("#library-ingest-progress-title", Static).update(
                f"{self._verb} {self.done}/{self.total}"
            )
            self.query_one("#library-ingest-progress-current", Static).update(
                self.current or "preparing ..."
            )
            status = self.query_one("#library-ingest-progress-status", Static)
            text = self._status
            status.update(text)
            kind = status_class(text)
            if self._request_stop and not kind:
                # "stopping after the current file ..." carries no word the
                # shared classifier treats as work in progress, but it is
                # shown with the attention colour cancelling would get.
                kind = "attention"
            status.remove_class("attention")
            status.remove_class("refused")
            if kind:
                status.add_class(kind)
            bar = self.query_one("#library-ingest-progress-bar", ProgressBar)
            bar.update(
                total=max(self.total, 1),
                progress=min(self.done, max(self.total, 1)),
            )
        except Exception:
            pass

    def set_progress(
        self,
        done: int,
        total: int,
        current: str | Path = "",
    ) -> None:
        """Update the counters and the current path/name; safe after removal."""
        self.done = max(0, int(done))
        self.total = max(0, int(total))
        text = "" if current is None else str(current)
        self.current = text
        self.current_path = text
        self.current_name = text
        self._show()

    def set_status(self, text: str) -> None:
        self._status = str(text)
        self._show()

    def request_stop(self) -> None:
        """Record a cooperative stop request; ``on_stop`` fires only once."""
        if self._request_stop:
            return
        self._request_stop = True
        # Stay mounted until the caller finishes the worker and dismisses
        # this screen; the first esc/q only asks the worker to stop.
        self.set_status("stopping after the current file ...")
        if self._on_stop is not None:
            try:
                self._on_stop()
            except Exception:
                pass

    def action_request_stop(self) -> None:
        self.request_stop()

    @property
    def should_stop(self) -> bool:
        return self._request_stop
