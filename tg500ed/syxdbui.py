# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Factory for the application's sysex-library window.

Everything the shared :class:`vinsynlib.ui.library.LibraryScreen` cannot know
is supplied here: the bound TG500 store, the capture source, the previewer and
sender adapters, the digest note, and the application's own ui-state file so
the preview toggles persist beside the rest of tg500ed's state. The import
source stays the application's to hand in, because its file picker belongs to
the TUI shell rather than the library.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from textual.app import ComposeResult
from textual.widgets import Static

from tg500ed.syxdblib import (
    AppWriteGate,
    Tg500CaptureSource,
    Tg500LibraryPreviewer,
    Tg500LibrarySender,
    autoplay_reader,
    row_note,
)
from tg500ed.ui.legend import BrowserLegend
from vinsynlib.ui.library import LibraryScreen

__all__ = ["LIBRARY_KEY_HINTS", "Tg500LibraryScreen", "build_library_screen"]

#: The library's own key hints. The shared screen has the bindings but no
#: legend, and the application does not add Textual's native Footer.
LIBRARY_KEY_HINTS: tuple[str, ...] = (
    "↑↓ move",
    "I file→library",
    "c capture",
    "i send→unit",
    "l preview",
    "a/p auto",
    "v view",
    "s sort",
    "/ search",
    "f favourite",
    "*/t/n rate/tags/note",
    "V rating",
    "w gate",
    "D dedupe",
    "E erase",
    "esc/q close",
)


class _LibraryLegend(BrowserLegend):
    """A library legend that fits the full screen; no ``?`` pointer."""

    MORE = "…"


class Tg500LibraryScreen(LibraryScreen):
    """The shared library with the app's legend and an empty-state hint."""

    CSS = """
    Tg500LibraryScreen > Vertical#library-dialog { height: 1fr; }
    Tg500LibraryScreen _LibraryLegend { height: auto; }
    """

    def compose(self) -> ComposeResult:
        yield from super().compose()
        yield _LibraryLegend(LIBRARY_KEY_HINTS, cap=len(LIBRARY_KEY_HINTS))

    def action_toggle_auto_play(self) -> None:
        super().action_toggle_auto_play()
        self._say(
            "auto-play on — auditions after a verified preview"
            if self._auto_play
            else "auto-play off"
        )

    def _refresh_title(self) -> None:
        super()._refresh_title()
        if self._rows:
            return
        try:
            title = self.query_one("#library-title", Static)
            text = str(title.render())
            if "empty" not in text.lower():
                title.update(text + " — empty: I import / c capture")
        except Exception:
            pass

    def _update_detail(self) -> None:
        super()._update_detail()
        if self._rows:
            return
        try:
            total = len(self._library.list_records())
        except Exception:
            total = 0
        if total == 0:
            message = (
                "No records. Press I to import a .syx/.mid/raw file, or "
                "c to capture the unit's current edit buffer."
            )
        else:
            message = "No record matches the current view, search or rating filter."
        try:
            self.query_one("#library-detail", Static).update(message)
        except Exception:
            pass


def build_library_screen(
    app: Any,
    *,
    import_source: Callable[[], list[Any] | None] | None = None,
    path: str | None = None,
) -> Any:
    """Build the shared library screen wired to ``app``.

    ``path`` overrides the application's configured library file; demo runs
    default to an in-memory store so a capture or dedupe cannot touch the
    user's real library. No MIDI port is opened here.
    """
    from tg500 import config, syxdb

    chosen = path if path is not None else app.library_path
    if chosen is None and getattr(app, "demo", False):
        chosen = ":memory:"
    library = syxdb.SyxLibrary(chosen) if chosen is not None else syxdb.SyxLibrary()

    config_path = getattr(app, "_config_path", None)
    return Tg500LibraryScreen(
        library=library,
        favorites=getattr(app, "favourites", None),
        import_source=import_source,
        capture_source=Tg500CaptureSource(app),
        write_gate=AppWriteGate(app),
        send_handler=Tg500LibrarySender(app).send,
        previewer=Tg500LibraryPreviewer(app, autoplay=autoplay_reader(config_path)),
        ui_state_path=config_path,
        ui_state_settings=config.settings(),
        row_note=row_note,
    )
