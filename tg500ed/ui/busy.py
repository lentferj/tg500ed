# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""A reusable "please wait" popup with the blue travelling dots.

Nothing in here knows about the TG500, MIDI or SQLite, so the module can move
to ``vinsynlib`` unchanged for the sibling projects.  It offers two layers:

* :class:`BusyScreen` -- the modal itself: a title, the animated indicator
  and a message line that can be updated while work runs.  It swallows the
  keys that would otherwise reach the application underneath.
* :func:`run_busy` -- the one-call helper: show the popup, run ``work``
  (in a thread, so the dots animate, or inline for work that must stay on
  the UI thread, such as SQLite connections or widget building), dismiss the
  popup, then hand the result or the error to ``on_done`` on the UI thread.

Use the thread mode for device and network reads.  Use ``thread=False`` for
anything that touches widgets or a thread-bound database connection; the
popup is painted once before the work starts, but the dots stand still while
the UI thread is blocked.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, ClassVar, TypeVar

from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import LoadingIndicator, Static

__all__ = ["BUSY_GROUP", "BusyScreen", "run_busy"]

#: Worker group of every :func:`run_busy` job, so a test (or a shutdown
#: handler) can wait for exactly these and nothing else.
BUSY_GROUP = "busy"

T = TypeVar("T")


class BusyScreen(ModalScreen[None]):
    """A modal that shows the animated indicator while work is under way.

    ``prefix`` names the widget ids (``<prefix>-dialog``, ``-title``,
    ``-spinner``, ``-status``), so a subclass keeps its own ids and CSS hooks.
    """

    prefix: ClassVar[str] = "busy"

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "wait", "Please wait"),
        Binding("q", "wait", "Please wait"),
        # Consume ``w`` and friends: falling through to the application would
        # start a write (a full safety backup) while the work is unfinished.
        Binding("w", "wait", "Please wait"),
    ]

    DEFAULT_CSS = """
    BusyScreen { align: center middle; }
    BusyScreen > Vertical {
        width: 68; height: auto; padding: 1 2; border: thick $accent;
    }
    BusyScreen .busy-title { height: auto; text-style: bold; }
    BusyScreen LoadingIndicator { height: 3; }
    BusyScreen .busy-status { height: auto; color: $text-muted; }
    BusyScreen .busy-status.attention {
        background: $warning; color: #101010; text-style: bold;
    }
    BusyScreen .busy-status.refused {
        background: $error; color: $text; text-style: bold;
    }
    """

    def __init__(
        self,
        message: str = "Working ...",
        *,
        title: str = "Please wait",
        waiting: str | None = None,
    ) -> None:
        super().__init__()
        self._message = str(message)
        self._title = str(title)
        self._waiting = waiting

    def compose(self) -> ComposeResult:
        prefix = self.prefix
        with Vertical(id=f"{prefix}-dialog"):
            yield Static(
                self._title, id=f"{prefix}-title", classes="busy-title", markup=False
            )
            yield LoadingIndicator(id=f"{prefix}-spinner")
            yield Static(
                self._message,
                id=f"{prefix}-status",
                classes="busy-status attention",
                markup=False,
            )

    def set_message(self, text: str) -> None:
        """Replace the message line; safe to call before the screen mounts."""
        self._message = str(text)
        try:
            self.query_one(f"#{self.prefix}-status", Static).update(self._message)
        except Exception:
            pass

    def action_wait(self) -> None:
        self.set_message(self._waiting or "Still working; please wait ...")


def run_busy(  # noqa: PLR0913 - the popup's few knobs are keyword-only
    app: App[Any],
    work: Callable[[], T],
    on_done: Callable[[T | None, BaseException | None], None] | None = None,
    *,
    title: str = "Please wait",
    message: str = "Working ...",
    thread: bool = True,
    screen_class: type[BusyScreen] = BusyScreen,
) -> BusyScreen:
    """Show the busy popup, run ``work``, dismiss, then call ``on_done``.

    ``on_done(result, error)`` runs on the UI thread after the popup is gone;
    exactly one of the two is meaningful (``error`` is ``None`` on success).
    With ``thread=True`` the work runs in a worker thread and must not touch
    widgets; with ``thread=False`` it runs on the UI thread after the popup
    has been painted once.  Returns the popup, so a long job can call its
    :meth:`BusyScreen.set_message` (from a thread, via ``call_from_thread``).
    """
    screen = screen_class(message, title=title)
    app.push_screen(screen)

    def finish(result: T | None, error: BaseException | None) -> None:
        try:
            screen.dismiss(None)
        except Exception:
            pass
        if on_done is not None:
            on_done(result, error)

    if thread:

        def threaded() -> None:
            try:
                result = work()
            except BaseException as exc:  # reported to on_done, never lost
                app.call_from_thread(finish, None, exc)
                return
            app.call_from_thread(finish, result, None)

        app.run_worker(threaded, thread=True, exit_on_error=False, group=BUSY_GROUP)
    else:

        async def inline() -> None:
            # Yield to the event loop so the popup paints before the UI
            # thread blocks on the work.
            await asyncio.sleep(0.05)
            try:
                result = work()
            except Exception as exc:
                finish(None, exc)
                return
            finish(result, None)

        app.run_worker(inline(), exit_on_error=False, group=BUSY_GROUP)
    return screen
