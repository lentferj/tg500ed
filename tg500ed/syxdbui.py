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
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from tg500ed import libraryassets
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

__all__ = [
    "LIBRARY_KEY_HINTS",
    "AssetSetScreen",
    "Tg500LibraryScreen",
    "build_library_screen",
]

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
    "A assets",
    "B backup",
    "esc/q close",
)


class _LibraryLegend(BrowserLegend):
    """A library legend that fits the full screen; no ``?`` pointer."""

    MORE = "…"


class AssetSetScreen(ModalScreen[None]):
    """Modal screen showing detailed asset information for a library row."""

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("escape", "close", "Close", show=True),
        Binding("q", "close", "Close", show=True),
    ]

    CSS = """
    AssetSetScreen { align: center middle; }
    #asset-scroll {
        width: 90%;
        max-width: 100;
        height: auto;
        max-height: 85%;
        padding: 1 2;
        border: round $panel;
    }
    #asset-text { width: 100%; height: auto; }
    """

    def __init__(self, lines: list[str], title: str = "Sample Assets") -> None:
        super().__init__()
        self._lines = lines
        self._title = title

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="asset-scroll"):
            yield Static("\n".join(self._lines), id="asset-text")
        yield Static(self._title, id="asset-title")

    def on_mount(self) -> None:
        try:
            self.query_one("#asset-scroll", VerticalScroll).focus()
        except Exception:
            pass

    def action_close(self) -> None:
        self.dismiss()


class Tg500LibraryScreen(LibraryScreen):
    """The shared library with the app's legend and an empty-state hint."""

    CSS = """
    Tg500LibraryScreen > Vertical#library-dialog { height: 1fr; }
    Tg500LibraryScreen _LibraryLegend { height: auto; }
    """

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("A", "show_assets", "Assets", show=True),
        Binding("B", "backup_library", "Backup", show=True),
    ]

    def __init__(
        self,
        library: Any,
        *,
        asset_store: Any = None,
        owns_asset_store: bool = False,
        asset_period_ns: int | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(library, **kwargs)
        # The sidecar is either the application's (shared, never closed here)
        # or this screen's own (closed on unmount). The one-time flag keeps a
        # refill from repeating the capture walk; an import resets it.
        self._asset_store = asset_store
        self._owns_asset_store = owns_asset_store and asset_store is not None
        self._asset_period_ns = asset_period_ns
        self._assets_reconciled = False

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

    def action_show_assets(self) -> None:
        """Show detailed asset information for the current row."""
        record = self._cursor_record()
        if record is None:
            self._say("no record selected", refused=True)
            return
        lines = libraryassets.asset_summary(self._asset_store, record)
        if not lines:
            self._say("no sample assets linked to this row", refused=True)
            return
        self.app.push_screen(AssetSetScreen(lines, title="Sample Assets"))

    def action_backup_library(self) -> None:
        """Copy the library, its sidecar and the device manifest."""
        from tg500ed.safety import new_safety_dir

        try:
            destination = new_safety_dir("library-backup-")
            copied = libraryassets.backup_library(
                getattr(self._library, "path", None), destination
            )
        except Exception as exc:
            self._say(f"library backup failed: {exc}", refused=True)
            return
        self._say(
            f"library backup: {len(copied)} file(s) in {destination}"
            if copied
            else "library backup: nothing to copy (in-memory library)"
        )

    def stage_import(
        self, rows: list[Any] | None = None, *, error: str | None = None
    ) -> None:
        """Deliver staged rows, letting the next refill reconcile assets."""
        self._assets_reconciled = False
        super().stage_import(rows, error=error)

    def _refill_keeping_place(self) -> None:
        """Reconcile sample assets once, then rebuild the table as usual."""
        self._reconcile_assets_once()
        super()._refill_keeping_place()

    def _reconcile_assets_once(self) -> None:
        """Capture wave sources once per import; failures never reach the UI."""
        if self._assets_reconciled:
            return
        self._assets_reconciled = True
        store = self._asset_store
        if store is None:
            return
        try:
            records = self._library.list_records(inactive=True)
            paths = libraryassets.wave_source_paths(records)
            pending = getattr(self.app, "_pending_library_assets", None)
            for path in pending or ():
                if path and str(path) not in paths:
                    paths.append(str(path))
            libraryassets.reconcile(
                store, self._library, paths, period_ns=self._asset_period_ns
            )
            if pending:
                app: Any = self.app
                app._pending_library_assets = []
        except Exception:
            return

    def on_unmount(self) -> None:
        # Textual's Screen has no ``on_unmount`` of its own; the message is
        # dispatched to this handler when it is defined.
        if self._owns_asset_store and self._asset_store is not None:
            try:
                self._asset_store.close()
            except Exception:
                pass
            self._asset_store = None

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
        record = self._cursor_record()
        if record is not None:
            extra = libraryassets.asset_detail(self._asset_store, record)
            if extra:
                try:
                    detail = self.query_one("#library-detail", Static)
                    text = str(detail.render())
                    detail.update(f"{text} · {extra}" if text else extra)
                except Exception:
                    pass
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

    # An application that exposes ``asset_store`` owns the sidecar and keeps
    # it open; otherwise this screen opens one and closes it on unmount.
    missing = object()
    asset_store: Any = getattr(app, "asset_store", missing)
    owns_asset_store = False
    if asset_store is missing:
        asset_store = libraryassets.open_asset_store(app)
        owns_asset_store = asset_store is not None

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
        extra_column=(
            "S",
            lambda record: libraryassets.asset_marker(asset_store, record),
        ),
        asset_store=asset_store,
        owns_asset_store=owns_asset_store,
        asset_period_ns=getattr(app, "_import_sample_period_ns", None),
    )
