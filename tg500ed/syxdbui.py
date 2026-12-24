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

import sqlite3
import threading
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static

from tg500 import waveassets
from tg500ed import libraryassets, libraryclear, libraryingest, recorddetail
from tg500ed.libraryclear import LibraryClearError, clear_library
from tg500ed.screens.library_clear import (
    CLEAR_LIBRARY_PHRASE,
    asset_stats,
    consequence_prompt,
    final_prompt,
    record_count,
    scope_prompt,
)
from tg500ed.screens.library_ingest_progress import LibraryIngestProgressScreen
from tg500ed.syxdblib import (
    AppWriteGate,
    Tg500CaptureSource,
    Tg500LibraryPreviewer,
    Tg500LibrarySender,
    autoplay_reader,
    row_note,
)
from tg500ed.ui.legend import BrowserLegend
from vinsynlib.syxdb import DuplicatePolicy
from vinsynlib.ui.confirm import ConfirmScreen
from vinsynlib.ui.library import LibraryScreen, _literal
from vinsynlib.ui.prompt import PromptScreen

#: The clear service as imported here, so a caller may patch either
#: ``tg500ed.syxdbui.clear_library`` or ``tg500ed.libraryclear.clear_library``
#: (see :meth:`Tg500LibraryScreen._run_clear_library`).
_ORIGINAL_CLEAR_LIBRARY = clear_library

#: The ingest service as imported here, so a caller may patch either
#: ``tg500ed.syxdbui.import_path`` or
#: ``tg500ed.libraryingest.import_path``
#: (see :func:`_ingest_function`).
_ORIGINAL_IMPORT_PATH = libraryingest.import_path
import_path = _ORIGINAL_IMPORT_PATH


def _ingest_function() -> Any:
    """The ingest service, honouring a patch on either module."""
    current = globals().get("import_path")
    if current is not None and current is not _ORIGINAL_IMPORT_PATH:
        return current
    return libraryingest.import_path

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
    "d detail",
    "a/p auto",
    "v view",
    "s sort",
    "T kind",
    "/ search",
    "f favourite",
    "*/t/n rate/tags/note",
    "V rating",
    "w gate",
    "D dedupe",
    "E erase",
    "H hide/restore",
    "A assets",
    "B backup",
    "C clear",
    "? help",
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


def _row_field(record: Any, name: str) -> Any:
    """One attribute of a row object, or of a mapping-shaped row."""
    if isinstance(record, dict):
        return record.get(name)
    return getattr(record, name, None)


def _row_id(record: Any) -> int | None:
    """A row's integer id, or ``None`` when it has none usable."""
    value = _row_field(record, "id")
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _row_source_path(record: Any) -> str:
    """A row's source path as text, or ``""`` when it has none."""
    raw = _row_field(record, "source_path")
    return "" if not raw else str(raw)


def _linked_record_ids(store: Any) -> set[int] | None:
    """Every record id linked in ``store``, or ``None`` to fall back per row.

    The fast path walks the distinct stored sets once instead of loading a
    full wave set per record. A store without that shape (or one that
    refuses) returns ``None`` and the caller checks rows one by one.
    """
    list_sets = getattr(store, "list_sets", None)
    record_ids_for = getattr(store, "record_ids", None)
    if not callable(list_sets) or not callable(record_ids_for):
        return None
    try:
        linked: set[int] = set()
        for stored in list_sets():
            set_id = getattr(stored, "id", None)
            if set_id is None:
                return None
            linked.update(int(record_id) for record_id in record_ids_for(set_id))
        return linked
    except Exception:
        return None


class Tg500LibraryScreen(LibraryScreen):
    """The shared library with the app's legend and an empty-state hint."""

    CSS = """
    Tg500LibraryScreen > Vertical#library-dialog { height: 1fr; }
    Tg500LibraryScreen _LibraryLegend { height: auto; }
    """

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("home", "cursor_home", "First row", priority=True),
        Binding("end", "cursor_end", "Last row", priority=True),
        Binding("d", "detail", "Detail", show=True),
        Binding("T", "cycle_kind", "Kind", show=True),
        Binding("H", "toggle_hide", "Hide / restore", show=True),
        Binding("question_mark", "help", "Help", show=True),
        Binding("A", "show_assets", "Assets", show=True),
        Binding("B", "backup_library", "Backup", show=True),
        Binding("C", "clear_library", "Clear library", show=True),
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
        # or this screen's own (closed on unmount). Asset reconciliation is
        # guarded per wave-source path (see ``_reconcile_assets``): a refill
        # only re-captures a path that still has unlinked rows, and only when
        # its row count differs from the count last attempted, so an
        # uncapturable path is not retried on every refill. ``_assets_reconciled``
        # is kept as the legacy "a pass has run" marker; it no longer gates.
        self._asset_store = asset_store
        self._owns_asset_store = owns_asset_store and asset_store is not None
        self._asset_period_ns = asset_period_ns
        self._assets_reconciled = False
        self._asset_attempts: dict[str, int] = {}
        #: Why a source file's samples could not be captured, by path.  Kept
        #: so the row detail and ``A`` can say so instead of staying silent.
        self._asset_failures: dict[str, str] = {}
        #: Per path, the waveforms of an otherwise captured disk that could
        #: not be read (wave index -> reason): only voices on those stay
        #: unlinked.
        self._wave_skips: dict[str, dict[int, str]] = {}
        self._announced_failures: set[str] = set()
        self._announced_skips: set[str] = set()
        self._wave_path_verdicts: dict[str, tuple[int, bool]] = {}
        # One library ingest at a time (see ``start_ingest``): the cancel
        # flag the progress screen's stop sets, the screen it drives, the
        # token the shared ``_import_token`` slot carries while it runs,
        # and the worker handle. All are cleared when the run finishes.
        self._ingest_cancel: threading.Event | None = None
        self._ingest_progress: LibraryIngestProgressScreen | None = None
        self._ingest_token: object | None = None
        self._ingest_worker: Any = None
        self._last_ingest_summary: Any = None

    def compose(self) -> ComposeResult:
        yield from super().compose()
        yield _LibraryLegend(LIBRARY_KEY_HINTS, cap=len(LIBRARY_KEY_HINTS))

    def action_send(self) -> None:
        """``i``: hand the visible selection to the reviewed import flow.

        The frozen visible rows (the current view after its filters, in id
        order) go to the application, which opens the target-bank choice
        and the mapping screen; nothing is sent from here.  An empty or
        mixed-kind view is refused in the shared screen's wording, and the
        application refuses again (busy screen, locked gate, demo) on the
        library's own status line before any screen opens.
        """
        if self._refuse_if_busy():
            return
        rows = sorted(
            self.current_rows(), key=lambda row: getattr(row, "id", 0) or 0
        )
        if not rows:
            self._say("no records to send", refused=True)
            return
        kinds = {getattr(row, "kind", None) for row in rows}
        if len(kinds) != 1:
            self._say("send needs a single record kind", refused=True)
            return
        request = getattr(self.app, "request_library_import", None)
        if not callable(request):
            self._say(
                "send refused: the reviewed import flow is unavailable",
                refused=True,
            )
            return
        request(self, list(rows))

    # The shared screen spells the send key by its longer sibling name too.
    action_send_selection = action_send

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
            reason = self._unlinked_reason(record)
            if reason:
                self._say(
                    f"{_literal(record.name)} plays a user-RAM wave but no "
                    f"samples are linked: {_literal(reason)}",
                    refused=True,
                )
            else:
                self._say("no sample assets linked to this row", refused=True)
            return
        self.app.push_screen(AssetSetScreen(lines, title="Sample Assets"))

    def action_detail(self) -> None:
        """``d``: the focused voice or performance, with its referenced samples."""
        record = self._cursor_record()
        if record is None:
            self._say("no record selected", refused=True)
            return
        kind = str(getattr(record, "kind", "") or "")
        data = bytes(getattr(record, "record", b"") or b"")
        name = str(getattr(record, "name", "") or "")
        profile_of = getattr(self.app, "_library_row_profile", None)
        profile = profile_of(record) if callable(profile_of) else "tg500"
        lines = recorddetail.build_detail(
            kind,
            data,
            name=name,
            profile=profile,
            describe_wave=self._describer_for(record),
            resolve_voice=self._voice_resolver(record),
            note=self._detail_note(record),
        )
        self.app.push_screen(
            recorddetail.RecordDetailScreen(lines, title=f"Detail — {name}")
        )

    def action_help(self) -> None:
        """``?``: the library window's own help, not the main browser's."""
        from tg500ed.app import HelpModal
        from tg500ed.screens.help import LIBRARY_HELP_SECTIONS

        self.app.push_screen(
            HelpModal(LIBRARY_HELP_SECTIONS, title="Sysex library — keys")
        )

    def action_cursor_home(self) -> None:
        """Move the library browser cursor to its first visible row."""
        table = self.query_one("#library-table", DataTable)
        if table.row_count:
            table.move_cursor(row=0)

    def action_cursor_end(self) -> None:
        """Move the library browser cursor to its last visible row."""
        table = self.query_one("#library-table", DataTable)
        if table.row_count:
            table.move_cursor(row=table.row_count - 1)

    @staticmethod
    def _detail_note(record: Any) -> str:
        source = str(getattr(record, "source_path", "") or "")
        slot = getattr(record, "source_slot", None)
        where = f"{source}" + (f" · slot {slot}" if slot is not None else "")
        return f"id {getattr(record, 'id', '?')} · from {where}" if source else ""

    def _describer_for(self, row: Any) -> Any:
        """A ``describe_wave`` that reads ``row``'s linked wave set."""
        store = self._asset_store

        def describe(wave: Any, _data: bytes) -> list[str]:
            if store is None:
                return ["no sample store is open"]
            record_id = getattr(row, "id", None)
            try:
                stored = store.set_for_record(record_id) if record_id else None
            except Exception as exc:
                return [f"sample store error: {exc}"]
            if stored is None:
                return [
                    "no wave set is linked to this row "
                    "(import its .G01 to capture the samples)"
                ]
            return recorddetail.lines_from_stored_set(stored, wave.number)

        return describe

    def _voice_resolver(self, parent: Any) -> Any:
        """Find the library voice a performance layer points at, if possible.

        Rows are matched on the bank and slot they were imported from, so a
        row stored without its source bank label cannot be resolved; the
        detail then says so rather than guessing.
        """
        bank_key = getattr(self.app, "_library_bank_key", None)
        if not callable(bank_key):
            return None
        try:
            voices = list(self._library.list_records(kind="voice"))
        except Exception:
            return None
        parent_path = str(getattr(parent, "source_path", "") or "")

        def resolve(reference: Any) -> tuple[Any, ...] | None:
            matches = [
                row
                for row in voices
                if getattr(row, "source_slot", None) == reference.number
                and bank_key(row) == reference.bank
            ]
            if not matches:
                return None
            same = [
                row for row in matches if str(row.source_path or "") == parent_path
            ]
            chosen = max(same or matches, key=lambda row: int(row.id or 0))
            return (
                str(chosen.name),
                bytes(chosen.record),
                self._describer_for(chosen),
            )

        return resolve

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

    def action_clear_library(self) -> None:
        """``C``: clear the whole library behind three confirmations.

        Step 1 names the database, its record count and its asset counts
        and says what is removed and what remains; step 2 states the
        consequence; step 3 demands the exact phrase typed into a text
        prompt.  Esc (or any non-affirmative answer) cancels that step
        with nothing changed, and the clear service runs only after all
        three steps have affirmatively passed.
        """
        if self._refuse_if_busy():
            return
        library_path = getattr(self._library, "path", None)
        scope = scope_prompt(
            str(library_path) if library_path else ":memory:",
            record_count(self._library),
            asset_stats(self._asset_store),
        )
        self.app.push_screen(
            ConfirmScreen(scope, confirm="Continue", cancel="Cancel", danger=True),
            self._clear_after_scope,
        )

    def _clear_after_scope(self, answer: bool | None) -> None:
        """Step 1 answered: an affirmative answer opens step 2."""
        if answer is not True:
            self._say("clear library cancelled", refused=True)
            return
        if self._refuse_if_busy():
            return
        self.app.push_screen(
            ConfirmScreen(
                consequence_prompt(),
                confirm="Clear",
                cancel="Cancel",
                danger=True,
            ),
            self._clear_after_consequence,
        )

    def _clear_after_consequence(self, answer: bool | None) -> None:
        """Step 2 answered: an affirmative answer opens the phrase prompt."""
        if answer is not True:
            self._say("clear library cancelled", refused=True)
            return
        if self._refuse_if_busy():
            return
        self.app.push_screen(PromptScreen(final_prompt(), ""), self._clear_after_typed)

    def _clear_after_typed(self, text: str | None) -> None:
        """Step 3 answered: only the exact phrase runs the clear."""
        if text is None:
            self._say("clear library cancelled", refused=True)
            return
        if text != CLEAR_LIBRARY_PHRASE:
            self._say(
                f"clear library refused: type {CLEAR_LIBRARY_PHRASE} exactly",
                refused=True,
            )
            return
        if self._refuse_if_busy():
            return
        self._execute_clear_library()

    def _run_clear_library(self) -> Any:
        """Call the clear service, honouring a patch on either module."""
        clear_fn = (
            clear_library
            if clear_library is not _ORIGINAL_CLEAR_LIBRARY
            else libraryclear.clear_library
        )
        return clear_fn(
            self._library,
            self._asset_store,
            library_path=getattr(self._library, "path", None),
        )

    def _execute_clear_library(self) -> None:
        """Clear after the third confirmation; report the outcome."""
        if self._refuse_if_busy():
            return
        try:
            report = self._run_clear_library()
        except LibraryClearError as exc:
            self._say(f"clear library refused: {exc}", refused=True)
            return
        except Exception as exc:
            self._say(f"clear library refused: {exc}", refused=True)
            return
        try:
            if getattr(self.app, "_pending_library_assets", None) is not None:
                self.app._pending_library_assets = []
        except Exception:
            pass
        self._asset_attempts.clear()
        self._wave_path_verdicts.clear()
        self._assets_reconciled = False
        self._refill_keeping_place()
        backup_dir = getattr(report, "backup_dir", None)
        records = getattr(report, "records", 0)
        if backup_dir is not None:
            self._say(
                f"library cleared: {records} record(s) removed; backup: {backup_dir}"
            )
        else:
            self._say(
                f"library cleared: {records} record(s) removed "
                "(in-memory library, no backup)"
            )

    def stage_import(
        self, rows: list[Any] | None = None, *, error: str | None = None
    ) -> None:
        """Deliver staged rows, letting refills reconcile assets.

        The per-path attempt cache is deliberately kept: a path attempted at
        its current row count is not re-captured until that count grows, and
        a path whose rows are all linked needs no capture at all.
        """
        self._assets_reconciled = False
        super().stage_import(rows, error=error)

    # --- recursive/archive ingest (the picker's ``I`` path) ----------------

    def start_ingest(self, path: str | Path) -> None:
        """Import ``path`` (file, folder or archive) in the background.

        Refuses while another chain owns the screen. The duplicate
        policy is the shared screen's own question; only once it is
        answered does the run take the busy token, push the progress
        screen and start the worker, so cancelling the policy question
        leaves the screen exactly as free as it found it.
        """
        if self._refuse_if_busy():
            return
        if not path or not str(path):
            self._say("import cancelled")
            return
        chosen_path = str(path)

        def chosen(policy: Any) -> None:
            self._begin_ingest(chosen_path, policy)

        self._choose_policy(chosen)

    def _request_ingest_stop(self) -> None:
        """Stop request from the progress screen (``esc``/``q``)."""
        cancel = getattr(self, "_ingest_cancel", None)
        if cancel is not None:
            cancel.set()

    def _begin_ingest(self, path: str, policy: Any) -> None:
        """Take the busy token, show progress and launch the worker."""
        if self._refuse_if_busy():
            return
        token = object()
        cancel = threading.Event()
        progress_screen = LibraryIngestProgressScreen(
            verb="reading", on_stop=self._request_ingest_stop
        )
        self._import_token = token
        self._ingest_token = token
        self._chain_live = True
        self._ingest_cancel = cancel
        self._ingest_progress = progress_screen
        self._assets_reconciled = False
        try:
            self.app.push_screen(progress_screen)
            self._ingest_worker = self.run_worker(
                partial(
                    self._run_ingest_worker,
                    path,
                    policy,
                    token,
                    progress_screen,
                    cancel,
                ),
                name="library-ingest",
                thread=True,
                exit_on_error=False,
            )
        except Exception as exc:
            self._finish_ingest_error(
                token, progress_screen, str(exc) or exc.__class__.__name__
            )

    def _persistent_asset_store_path(self) -> str | None:
        """The screen store's file path, or ``None`` when not persistent.

        Only the path is read here (never by using the store): the store
        itself belongs to the UI thread, so a worker must open its own
        connection to this file instead.
        """
        store = getattr(self, "_asset_store", None)
        if store is None:
            return None
        try:
            raw = getattr(store, "path", None)
            if raw is None:
                raw = getattr(store, "_path", None)
        except Exception:
            return None
        if raw is None or callable(raw):
            return None
        text = str(raw)
        if not text or text == ":memory:":
            return None
        return text

    def _ingest_reporter(
        self,
        progress_screen: LibraryIngestProgressScreen,
        verb: str,
    ) -> Callable[[int, int, str], None]:
        """A worker-thread progress callback showing ``verb done/total``."""

        def show(done: int, total: int, display: str) -> None:
            progress_screen.verb = verb
            progress_screen.set_progress(done, total, display)

        def report(done: int, total: int, display: str) -> None:
            try:
                self.app.call_from_thread(show, done, total, display)
            except Exception:
                pass

        return report

    def _run_ingest_worker(
        self,
        path: str,
        policy: Any,
        token: object,
        progress_screen: LibraryIngestProgressScreen,
        cancel: threading.Event,
    ) -> None:
        """Run the ingest service off the UI thread; post back to it."""
        reading = self._ingest_reporter(progress_screen, "reading")
        progress = self._ingest_reporter(progress_screen, "importing")

        def run_ingest(store: Any) -> Any:
            return _ingest_function()(
                path,
                library=self._library,
                store=store,
                policy=policy,
                progress=progress,
                cancel=cancel.is_set,
                reading_progress=reading,
            )

        try:
            # Never hand the worker the screen's UI-thread store: its
            # SQLite connection would raise ``ProgrammingError`` here.  A
            # persistent sidecar gets a fresh store opened (and closed)
            # on this thread; an in-memory or missing store passes
            # ``None``, and ``_finish_ingest`` reconciles on the UI
            # thread once the rows are in.
            store_path = self._persistent_asset_store_path()
            if store_path is None:
                summary = run_ingest(None)
            else:
                try:
                    worker_store = waveassets.WaveAssetStore(store_path)
                except Exception:
                    worker_store = None
                if worker_store is None:
                    summary = run_ingest(None)
                else:
                    with worker_store as opened_store:
                        summary = run_ingest(opened_store)
        except Exception as exc:
            message = str(exc) or exc.__class__.__name__
            try:
                self.app.call_from_thread(
                    self._finish_ingest_error, token, progress_screen, message
                )
            except Exception:
                pass
            return
        try:
            self.app.call_from_thread(
                self._finish_ingest, token, progress_screen, summary
            )
        except Exception:
            pass

    def _release_ingest(self, token: object | None) -> None:
        """Release the busy token and ingest state, whatever happened."""
        if token is None or getattr(self, "_import_token", None) is token:
            self._chain_live = False
            self._import_token = None
            self._ingest_token = None
            self._ingest_cancel = None
            self._ingest_progress = None
            self._ingest_worker = None

    @staticmethod
    def _ingest_summary_message(summary: Any) -> str:
        """The closing status line for one finished ingest."""

        def count(name: str) -> int:
            try:
                return int(getattr(summary, name, 0) or 0)
            except (TypeError, ValueError):
                return 0

        imported = count("imported")
        skipped = count("skipped")
        scanned = count("scanned")
        failed = count("files_failed")
        linked = count("linked")
        issues = tuple(getattr(summary, "issues", ()) or ())
        core = (
            f"imported {imported}, skipped {skipped}, "
            f"scanned {scanned}, failed {failed}"
        )
        already_hidden = count("hidden_skipped")
        if already_hidden:
            core = core.replace(
                f"skipped {skipped}",
                f"skipped {skipped} ({already_hidden} already hidden)",
                1,
            )
        if linked:
            core += f", linked {linked}"
        if bool(getattr(summary, "cancelled", False)):
            core = f"import cancelled: {core}"
        if issues:
            first = issues[0]
            first_path = (
                first.get("path", "")
                if isinstance(first, dict)
                else getattr(first, "path", "")
            )
            first_reason = (
                first.get("reason", "")
                if isinstance(first, dict)
                else getattr(first, "reason", "")
            )
            core += f", {len(issues)} issue(s)"
            if first_path or first_reason:
                core += f"; first issue: {first_path}: {first_reason}"
        return core

    def _finish_ingest(
        self,
        token: object | None,
        progress_screen: LibraryIngestProgressScreen | None,
        summary: Any,
    ) -> None:
        """UI-thread completion: dismiss, release, refill, report."""
        if token is not None and getattr(self, "_import_token", None) is not token:
            return
        self._last_ingest_summary = summary
        try:
            if progress_screen is not None:
                try:
                    progress_screen.dismiss_if_present()
                except Exception:
                    pass
        finally:
            self._release_ingest(token)
        try:
            self._refill_keeping_place()
        except Exception:
            pass
        self._say(self._ingest_summary_message(summary))

    def _finish_ingest_error(
        self,
        token: object | None,
        progress_screen: LibraryIngestProgressScreen | None,
        message: str,
    ) -> None:
        """UI-thread failure: dismiss, release, refill, refused status."""
        if token is not None and getattr(self, "_import_token", None) is not token:
            return
        try:
            if progress_screen is not None:
                try:
                    progress_screen.dismiss_if_present()
                except Exception:
                    pass
        finally:
            self._release_ingest(token)
        try:
            self._refill_keeping_place()
        except Exception:
            pass
        self._say(f"import refused: {message}", refused=True)

    #: ``T`` cycles the record kind the table shows (``None`` = every kind).
    _KIND_CYCLE: ClassVar[tuple[str | None, ...]] = (
        None,
        "voice",
        "performance",
        "multi",
        "drum",
        "setup",
    )
    _kind_filter: str | None = None

    #: ``v`` cycles all, favourites, non-favourites, then the hidden rows.
    _VIEW_CYCLE: ClassVar[tuple[str, ...]] = ("all", "favs", "non-favs", "hidden")
    _VIEW_LABELS: ClassVar[dict[str, str]] = {
        "all": "all records",
        "favs": "favourites only",
        "non-favs": "non-favourites only",
        "hidden": "hidden records",
    }

    def _hidden_view_records(self) -> list[Any]:
        """Hidden rows only, through the same search, rating filter and order."""
        rating_equal: int | None = None
        rating_at_least: int | None = None
        flt = self._rating_filter
        if flt is not None and flt.stars > 0:
            if flt.at_least:
                rating_at_least = flt.stars
            else:
                rating_equal = flt.stars
        rows = self._library.list_records(
            search=self._search or None,
            rating_equal=rating_equal,
            rating_at_least=rating_at_least,
            order=self._order,
            inactive=True,
        )
        return [row for row in rows if not getattr(row, "active", True)]

    def _visible_records(self) -> list[Any]:
        rows = (
            self._hidden_view_records()
            if self._view == "hidden"
            else super()._visible_records()
        )
        if self._kind_filter is None:
            return rows
        return [
            row
            for row in rows
            if str(getattr(row, "kind", "") or "").casefold() == self._kind_filter
        ]

    def action_cycle_view(self) -> None:
        """``v``: all, favourites, non-favourites, then the hidden rows."""
        if self._refuse_if_busy():
            return
        cycle = self._VIEW_CYCLE
        index = cycle.index(self._view) if self._view in cycle else 0
        self._view = cycle[(index + 1) % len(cycle)]
        self._refill_keeping_place()
        self._say(f"view: {self._VIEW_LABELS[self._view]}")

    action_cycle_views = action_cycle_view

    def _run_import(
        self,
        rows: list[Any],
        policy: Any,
        **kwargs: Any,
    ) -> None:
        """Leave out rows whose sound is hidden, then run the shared walk.

        The shared walk's duplicate lookup only sees visible rows, so a
        capture (or any staged import) would otherwise store a hidden sound
        again.  Every insert chain of this screen goes through here, so one
        filter covers them all.  ``Insert without checking`` ignores hidden
        rows, as it ignores every other match and as the file ingest does.
        """
        if policy is DuplicatePolicy.BYPASS or not kwargs.get("apply", True):
            super()._run_import(rows, policy, **kwargs)
            return
        kept, hidden = self._without_hidden(rows)
        if hidden:
            kwargs["tail"] = f"{kwargs.get('tail', '')} ({hidden} already hidden)"
            if not kept:
                noun = str(kwargs.get("verb", "imported"))
                self._say(f"nothing {noun}: {hidden} already hidden")
                return
        super()._run_import(kept, policy, **kwargs)

    def _without_hidden(self, rows: list[Any]) -> tuple[list[Any], int]:
        """``(rows not matching a hidden sound, how many were left out)``."""
        build = getattr(self._library, "hidden_sounds", None)
        if not callable(build):
            return list(rows), 0
        try:
            index = build()
        except (ValueError, RuntimeError, sqlite3.Error):
            return list(rows), 0
        if not len(index):
            return list(rows), 0
        kept: list[Any] = []
        for row in rows:
            try:
                is_hidden = bool(index.find(row.record, row.kind))
            except ValueError:  # a malformed record is the walk's to refuse
                is_hidden = False
            if not is_hidden:
                kept.append(row)
        return kept, len(rows) - len(kept)

    def action_dedupe(self) -> None:
        """``D``: open the dedupe screen over this library.

        The same screen the main browser's ``D`` opens -- exact duplicate
        groups, ``H`` hide, and ``s`` for similar sounds -- on this window's
        own store, instead of the shared screen's inline report-then-walk.
        The table is rebuilt when it closes, since rows may have been
        merged, discarded or hidden there.
        """
        if self._refuse_if_busy():
            return
        from tg500ed.screens.library_dedupe import DedupeModal

        def closed(_result: Any = None) -> None:
            try:
                self._refill_keeping_place()
            except Exception:
                pass

        self.app.push_screen(
            DedupeModal(
                library=self._library,
                asset_path=self._persistent_asset_store_path(),
            ),
            closed,
        )

    def action_toggle_hide(self) -> None:
        """``H``: hide the highlighted row; in the hidden view, restore it.

        Hiding is the store's reversible ``active`` flag, not a delete: the
        row keeps its id, source, annotations and linked samples, and an
        import of the same sound will not bring a second copy back.
        """
        if self._refuse_if_busy():
            return
        record = self._selected_record()
        if record is None:
            return
        restoring = self._view == "hidden"
        name = _literal(self._display.get(record.id, record.name))
        try:
            if restoring:
                self._library.restore(record.id)
            else:
                self._library.hide(record.id)
        except (KeyError, ValueError, sqlite3.Error) as exc:
            self._say(_literal(exc), refused=True)
            return
        self._drop_row(record)
        if restoring:
            self._say(f"restored row {record.id} '{name}'")
        else:
            self._say(
                f"hid row {record.id} '{name}' — "
                "v cycles to the hidden view, H there restores it"
            )

    def _drop_row(self, record: Any) -> None:
        """Take one row out of the table without rebuilding all of it.

        A rebuild reconciles wave assets and repaints every row, which takes
        seconds on a large library.  Leaving a view is a one-row change
        unless a same-named twin is shown, whose ``#n`` suffix would go
        stale; then the whole table is rebuilt as usual.
        """
        twin_shown = any(
            row.id != record.id and row.name == record.name for row in self._rows
        )
        if twin_shown:
            table = self.query_one("#library-table", DataTable)
            old_scroll = table.scroll_y
            self._refill_keeping_place()
            # The rebuild keeps the cursor on the neighbouring row but lets
            # the window scroll just far enough to show it, which parks that
            # row at the bottom edge; put the window back instead.
            self._restore_scroll(table, old_scroll)
            self.call_after_refresh(self._restore_scroll, table, old_scroll)
            return
        try:
            table = self.query_one("#library-table", DataTable)
            old_row = table.cursor_row or 0
            old_scroll = table.scroll_y
            self._cancel_preview_timer()
            self._refilling = True
            try:
                table.remove_row(str(record.id))
                self._rows = [row for row in self._rows if row.id != record.id]
                self._display.pop(record.id, None)
                if self._rows:
                    table.move_cursor(
                        row=min(old_row, len(self._rows) - 1), scroll=False
                    )
            finally:
                self._refilling = False
            # The cursor stays at the same index, so keep the same window:
            # letting the table scroll to the cursor would park the next row
            # at the bottom edge instead of where the hidden one was.
            self._restore_scroll(table, old_scroll)
            self.call_after_refresh(self._restore_scroll, table, old_scroll)
            self._preview_anchor_id = self._cursor_id()
            self._update_detail()
            self._refresh_title()
        except Exception:
            self._refilling = False
            self._refill_keeping_place()

    @staticmethod
    def _restore_scroll(table: DataTable, scroll_y: float) -> None:
        """Put the table back at ``scroll_y``, clamped to what still scrolls."""
        try:
            table.scroll_to(
                y=min(scroll_y, table.max_scroll_y), animate=False, force=True
            )
        except Exception:
            pass

    def action_cycle_kind(self) -> None:
        """``T``: all kinds, then voices, performances, multis, drums, setups."""
        if self._refuse_if_busy():
            return
        cycle = self._KIND_CYCLE
        index = cycle.index(self._kind_filter) if self._kind_filter in cycle else 0
        self._kind_filter = cycle[(index + 1) % len(cycle)]
        self._refill_keeping_place()
        shown = len(self._rows)
        label = self._kind_filter or "all kinds"
        self._say(f"kind: {label} ({shown} row(s))")

    def action_toggle_write_gate(self) -> None:
        """``w``: arm behind the busy popup (full backup), or lock at once.

        Only the plain key is routed here; send reads the gate synchronously
        through the shared screen and is unchanged.
        """
        gate = self._write_gate
        arm = getattr(self.app, "arm_write_with_popup", None)
        if gate is None or getattr(gate, "armed", False) or not callable(arm):
            super().action_toggle_write_gate()
            return

        def done() -> None:
            describe = getattr(gate, "describe", None)
            armed = bool(getattr(gate, "armed", False))
            self._say(
                str(describe())
                if callable(describe)
                else ("write gate ARMED" if armed else "write gate locked")
            )

        arm(done)

    def action_toggle_favourite(self) -> None:
        """``f``: flip the flag, repainting only that row when nothing moves.

        The shared action rebuilds the whole table (every row, plus a wave
        asset reconcile), which takes seconds on a large library.  A
        favourite flag changes neither the order (id, name, rating, added)
        nor, in the "all rows" view, which rows are shown, so one cell is
        enough.  The filtered favourites views fall back to the full rebuild.
        """
        if self._view != "all":
            super().action_toggle_favourite()
            return
        if self._refuse_if_busy() or self._require_favorites():
            return
        record = self._selected_record()
        if record is None:
            return
        try:
            state = self._library.toggle_favourite(record.id)
            fresh = self._library.get(record.id)
            table = self.query_one("#library-table", DataTable)
            table.update_cell(str(record.id), "fav", "♥" if state else "")
        except Exception:
            super()._refill_keeping_place()
            return
        if fresh is not None:
            self._rows = [fresh if row.id == record.id else row for row in self._rows]
        name = _literal(self._display.get(record.id, record.name))
        self._say(f"{name}: {'favourite on' if state else 'favourite off'}")

    def _refill_keeping_place(self) -> None:
        """Reconcile unlinked wave assets, then rebuild the table as usual.

        The shared import walk refills progressively -- after the first
        insert and every 25 rows -- and once more when it finishes, so a
        one-shot guard fires after the first row and later rows never get
        linked. Reconciling on every refill, cheap-guarded per path, links
        each batch as it lands and repairs rows an earlier session left
        unlinked when the library is reopened.
        """
        self._reconcile_assets()
        super()._refill_keeping_place()
        self._announce_capture_failures()

    def report_import_run(
        self,
        run: Any,
        *,
        verb: str,
        inserted: int,
        stopped: bool,
        tail: str,
    ) -> None:
        """Run one final asset reconcile when an import or capture finishes.

        The shared walk's closing refill already reconciled, so this is
        normally a cheap no-op; it catches anything that became linkable
        after that refill and rebuilds the table when it linked new rows.
        The base hook only exists in newer shared screens, so it is
        called when present rather than assumed.
        """
        parent_report = getattr(super(), "report_import_run", None)
        if callable(parent_report):
            parent_report(run, verb=verb, inserted=inserted, stopped=stopped, tail=tail)
        try:
            if self._reconcile_assets():
                self._refill_keeping_place()
        except Exception:
            pass

    def _all_records(self) -> list[Any]:
        """Every library row, inactive ones included, when the store allows."""
        try:
            return list(self._library.list_records(inactive=True))
        except TypeError:
            try:
                return list(self._library.list_records())
            except Exception:
                return []
        except Exception:
            return []

    def _pending_asset_paths(self) -> list[str]:
        """The application's pending wave paths, de-duplicated, or empty."""
        try:
            pending = getattr(self.app, "_pending_library_assets", None)
        except Exception:
            return []
        paths: list[str] = []
        seen: set[str] = set()
        for path in pending or ():
            if not path:
                continue
            text = str(path)
            if text not in seen:
                seen.add(text)
                paths.append(text)
        return paths

    def _clear_pending_asset_paths(self, handled: set[str]) -> None:
        """Drop pending paths a reconcile pass has fully considered."""
        try:
            current = getattr(self.app, "_pending_library_assets", None) or []
            self.app._pending_library_assets = [
                path for path in current if str(path) not in handled
            ]
        except Exception:
            pass

    def _is_wave_source_path(self, path: str, record: Any, count: int) -> bool:
        """Whether ``path`` may carry waves, cached per path and row count.

        Re-testing on every refill would re-read plain record files; the
        verdict is only recomputed when the path's row count changes, which
        is exactly when a new batch (or a newly added ``Samples`` directory
        beside new rows) could change the answer.
        """
        cached = self._wave_path_verdicts.get(path)
        if cached is not None and cached[0] == count:
            return cached[1]
        try:
            verdict = path in libraryassets.wave_source_paths([record])
        except Exception:
            verdict = False
        self._wave_path_verdicts[path] = (count, verdict)
        return verdict

    def _candidate_paths(
        self, groups: dict[str, list[Any]], pending: list[str]
    ) -> list[str]:
        """Wave-source paths present in the library, plus pending paths."""
        candidates: list[str] = []
        for path, path_records in groups.items():
            if self._is_wave_source_path(path, path_records[0], len(path_records)):
                candidates.append(path)
        for path in pending:
            if path not in candidates:
                candidates.append(path)
        return candidates

    @staticmethod
    def _unlinked_count(
        store: Any, linked_ids: set[int] | None, path_records: list[Any]
    ) -> int:
        """How many rows of ``path_records`` need assets and have no link.

        Only rows that reference user-RAM waves are ever linked (performances
        and preset/card voices from the same file never are), and a row whose
        wave lives on another disk is deliberately left unlinked.  Counting
        those made every such file look permanently unlinked, and the whole
        file was re-captured on each open.
        """
        return libraryassets.unlinked_rows(store, linked_ids, path_records)

    def _reconcile_path(
        self,
        path: str,
        path_records: list[Any],
        linked_ids: set[int] | None,
        pending_set: set[str],
        handled_pending: set[str],
    ) -> int:
        """Capture and link one path when the guards say it needs it.

        Fully linked paths and paths already attempted at this row count
        are skipped; a pending path is marked handled either way, because
        its rows (when they land) rediscover it as a wave source.
        """
        store = self._asset_store
        count = len(path_records)
        if path_records and not self._unlinked_count(store, linked_ids, path_records):
            self._asset_attempts.pop(path, None)
            self._asset_failures.pop(path, None)
            self._wave_skips.pop(path, None)
            if path in pending_set:
                handled_pending.add(path)
            return 0
        if self._asset_attempts.get(path) == count:
            if path in pending_set:
                handled_pending.add(path)
            return 0
        self._asset_attempts[path] = count
        if path in pending_set:
            handled_pending.add(path)
        reasons: dict[str, str] = {}
        skipped: dict[int, str] = {}
        try:
            result = libraryassets.capture_and_link(
                store,
                self._library,
                path,
                period_ns=self._asset_period_ns,
                reasons=reasons,
                skipped=skipped,
            )
        except Exception as exc:
            reasons[path] = str(exc) or exc.__class__.__name__
            result = 0
        if reasons:
            self._asset_failures[path] = next(iter(reasons.values()))
        else:
            self._asset_failures.pop(path, None)
        if skipped:
            self._wave_skips[path] = skipped
        else:
            self._wave_skips.pop(path, None)
        return result if isinstance(result, int) and result > 0 else 0

    def _reconcile_assets(self) -> int:
        """Link every wave-source row that is not linked yet; return links.

        Cheap guard per path: compare the store's linked record ids with
        the path's record ids, and only re-run the expensive capture when
        unlinked rows remain *and* the path's row count differs from the
        count last attempted. A path that yields nothing capturable is
        therefore attempted once per row count, not on every refill, while
        a later batch from the same path (a higher count) is captured and
        linked. Pending application paths are candidates too, and are
        dropped once a pass has considered them. Failures never reach
        the UI: every store or capture error is swallowed here.
        """
        store = self._asset_store
        if store is None:
            return 0
        links = 0
        try:
            groups: dict[str, list[Any]] = {}
            for record in self._all_records():
                raw = _row_source_path(record)
                if raw:
                    groups.setdefault(raw, []).append(record)
            pending = self._pending_asset_paths()
            candidates = self._candidate_paths(groups, pending)
            if not candidates:
                self._assets_reconciled = True
                return 0
            linked_ids = _linked_record_ids(store)
            pending_set = set(pending)
            handled_pending: set[str] = set()
            for path in candidates:
                links += self._reconcile_path(
                    path,
                    groups.get(path, []),
                    linked_ids,
                    pending_set,
                    handled_pending,
                )
            if handled_pending:
                self._clear_pending_asset_paths(handled_pending)
            self._assets_reconciled = True
        except Exception:
            return links
        return links

    def _announce_capture_failures(self) -> None:
        """Say once per file when its samples could not be captured.

        The reconcile runs on every refill, so a file is announced the first
        time it fails and not again; the row detail and ``A`` keep the reason
        for as long as it applies.
        """
        self._announce_skipped_waves()
        fresh = [p for p in self._asset_failures if p not in self._announced_failures]
        if not fresh:
            return
        self._announced_failures.update(fresh)
        names = ", ".join(Path(p).name for p in fresh[:3])
        more = f" and {len(fresh) - 3} more" if len(fresh) > 3 else ""
        self._say(
            f"samples not captured for {names}{more}: those voices show (s!); "
            "A on one says why",
            refused=True,
        )

    def _asset_detail_text(self, record: Any) -> str:
        """The detail line's sample segment: the linked set, or why none."""
        extra = libraryassets.asset_detail(self._asset_store, record)
        if extra:
            return extra
        reason = self._unlinked_reason(record)
        return f"needs sample RAM, none linked: {reason}" if reason else ""

    def _announce_skipped_waves(self) -> None:
        """Say once per file that some waveforms could not be read."""
        fresh = [p for p in self._wave_skips if p not in self._announced_skips]
        if not fresh:
            return
        self._announced_skips.update(fresh)
        names = ", ".join(Path(p).name for p in fresh[:3])
        more = f" and {len(fresh) - 3} more" if len(fresh) > 3 else ""
        count = sum(len(self._wave_skips[p]) for p in fresh)
        self._say(
            f"{count} waveform(s) of {names}{more} could not be read: only "
            "voices on them show (s!); the rest of the disk is linked",
            refused=True,
        )

    def _unlinked_reason(self, record: Any) -> str:  # noqa: PLR0911 -- one reason each
        """Why a sample-needing row has no samples, or ``""`` if it does."""
        if not libraryassets.needs_assets(record):
            return ""
        if libraryassets.record_has_assets(self._asset_store, record):
            return ""
        path = _row_source_path(record)
        failure = self._asset_failures.get(path)
        if failure:
            return f"its samples could not be captured: {failure}"
        wave = libraryassets.record_wave_number(record)
        skipped = self._wave_skips.get(path, {})
        if wave is not None and wave in skipped:
            return f"its waveform could not be read from the disk: {skipped[wave]}"
        if not path:
            return "it has no source file to take samples from"
        has_set = getattr(self._asset_store, "has_set_for_source", None)
        if callable(has_set):
            try:
                captured = bool(has_set(path))
            except Exception:
                captured = False
            if captured:
                wave = libraryassets.record_wave_number(record)
                return (
                    f"its disk's wave image has no waveform {wave}: the voice "
                    "uses a wave that lives on another disk"
                )
        return (
            "no wave set is stored for it yet; the samples of its source file "
            "were never captured"
        )

    def _reconcile_assets_once(self) -> int:
        """Backward-compatible alias for :meth:`_reconcile_assets`."""
        return self._reconcile_assets()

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
        if self._view == "hidden":
            self._hidden_title()
            return
        kind = self._kind_filter
        if kind is None and self._rows:
            return
        try:
            title = self.query_one("#library-title", Static)
            text = str(title.render())
            if kind is not None and f"kind {kind}" not in text:
                text += f" · kind {kind}"
            if not self._rows and "empty" not in text.lower():
                if kind is not None:
                    text += f" — no {kind} rows"
                else:
                    text += " — empty: I import / c capture"
            title.update(text)
        except Exception:
            pass

    def _hidden_title(self) -> None:
        """Say that the hidden rows are shown, and what restores them."""
        parts = [f"{len(self._rows)} hidden row(s)"]
        if self._kind_filter:
            parts.append(f"kind {self._kind_filter}")
        if self._search:
            parts.append(f"search {_literal(self._search)}")
        parts.append(f"sort {self._order}")
        parts.append("H restores" if self._rows else "nothing is hidden")
        try:
            self.query_one("#library-title", Static).update(
                "[b]Sysex library[/b] — " + " · ".join(parts)
            )
        except Exception:
            pass

    def _update_detail(self) -> None:
        super()._update_detail()
        record = self._cursor_record()
        if record is not None:
            extra = self._asset_detail_text(record)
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
        if self._view == "hidden" and not self._search:
            message = (
                "Nothing is hidden. Press H on a row in another view to "
                "hide it; v returns to the other views."
            )
        elif total == 0:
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
        asset_period_ns=None,
    )
