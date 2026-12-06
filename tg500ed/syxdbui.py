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

from tg500ed.syxdblib import (
    AppWriteGate,
    Tg500CaptureSource,
    Tg500LibraryPreviewer,
    Tg500LibrarySender,
    autoplay_reader,
    row_note,
)

__all__ = ["build_library_screen"]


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
    from vinsynlib.ui.library import LibraryScreen

    chosen = path if path is not None else app.library_path
    if chosen is None and getattr(app, "demo", False):
        chosen = ":memory:"
    library = syxdb.SyxLibrary(chosen) if chosen is not None else syxdb.SyxLibrary()

    config_path = getattr(app, "_config_path", None)
    return LibraryScreen(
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
