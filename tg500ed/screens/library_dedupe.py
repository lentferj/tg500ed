# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Library dedupe screen (sysex library)."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from textual.binding import Binding

from tg500 import similarity, waveassets
from vinsynlib.ui.dedupe import DedupeScreen as SharedDedupeScreen
from vinsynlib.ui.detail import compare_lines


def _literal(text: object) -> str:
    """Pass unit-derived strings through unchanged before Textual markup."""
    return str(text)


def _groups_from(library: Any) -> list[Any]:
    if library is None:
        return []
    try:
        return list(library.duplicate_groups())
    except Exception:
        pass
    for method in ("duplicate_groups", "dedupe_groups", "groups"):
        try:
            attr = getattr(library, method, None)
            if callable(attr):
                return list(attr())
            if attr is not None and not callable(attr):
                return list(attr)
        except Exception:
            continue
    return []


def _records_from(library: Any) -> list[Any]:
    if library is None:
        return []
    for method in ("list_records", "list", "records"):
        try:
            attr = getattr(library, method, None)
            if callable(attr):
                return list(attr())
            if attr is not None and not callable(attr):
                return list(attr)
        except Exception:
            continue
    try:
        return list(library)
    except Exception:
        return []


@dataclass
class LibraryDedupeScreen:
    """Lightweight holder for the library dedupe page."""

    library: Any = None
    db: Any = None
    path: Any = None
    groups: list[Any] = field(default_factory=list)
    records: list[Any] = field(default_factory=list)
    name: str = "Library dedupe"
    bindings_list: list[Any] = field(default_factory=list)

    BINDINGS: ClassVar[list[Any]] = [
        Binding("enter", "dedupe", "Dedupe", show=True),
        Binding("m", "merge", "Merge", show=True),
        Binding("r", "reload", "Reload", show=True),
        Binding("u", "undo", "Undo", show=True),
        Binding("w", "arm_write", "Arm write", show=True),
    ]

    def __post_init__(self) -> None:
        if self.library is None and self.db is not None:
            self.library = self.db
        if self.library is None and self.path is not None:
            try:
                from tg500 import syxdb

                self.library = syxdb.SyxLibrary(str(self.path))
            except Exception:
                self.library = None
        if not self.groups and self.library is not None:
            self.groups = _groups_from(self.library)
        if not self.records and self.library is not None:
            self.records = _records_from(self.library)
        if not self.bindings_list:
            self.bindings_list = (
                list(self.groups) if self.groups else list(self.records)
            )

    @property
    def title(self) -> str:
        return _literal(self.name)

    def rows(self) -> list[str]:
        out: list[str] = []
        for group in self.groups:
            try:
                digest = getattr(group, "digest", None)
                if digest is not None:
                    out.append(_literal(digest))
                    continue
            except Exception:
                pass
            try:
                out.append(_literal(group))
            except Exception:
                out.append(_literal("group"))
        if not out:
            for rec in self.records:
                try:
                    out.append(_literal(getattr(rec, "name", rec)))
                except Exception:
                    out.append(_literal(rec))
        if not out:
            out = [_literal("dedupe")]
        return out

    def values(self) -> list[int]:
        out: list[int] = []
        for group in self.groups:
            try:
                others = getattr(group, "others", None)
                out.append(len(list(others)) if others is not None else 1)
            except Exception:
                out.append(0)
        if not out:
            for rec in self.records:
                try:
                    out.append(int(getattr(rec, "rating", 0)))
                except Exception:
                    out.append(0)
        if not out:
            out = [0]
        return out

    def _literal(self, text: object) -> str:
        return _literal(text)


# --- shared dedupe operations -------------------------------------------------
#
# The sysex library is the shared store; nothing here touches the TG500 unit.
# Grouping, tiering and annotation folding are ``vinsynlib.syxdb``'s; these
# helpers only name the three library operations the task exposes --
# keep-best, merge and discard -- at one call site each.


def duplicate_groups(library: Any) -> list[Any]:
    """Duplicate groups from a library, or ``[]`` when it cannot report."""
    return _groups_from(library)


def keep_best(library: Any, group: Any) -> int:
    """Keep ``group.best``; discard every duplicate, merging annotations.

    Each duplicate is folded into the survivor with
    :meth:`vinsynlib.syxdb.SyxLibrary.discard` ``merge_into=best.id`` (higher
    rating, favourite, tags/note/earlier import where the survivor has none).
    Returns how many duplicate rows were discarded. A refused discard is
    skipped, not fatal; the survivor is never discarded.
    """
    best = getattr(group, "best", None)
    others = getattr(group, "others", None) or ()
    if library is None or best is None:
        return 0
    best_id = getattr(best, "id", None)
    discarded = 0
    for other in others:
        other_id = getattr(other, "id", None)
        if other_id is None or other_id == best_id:
            continue
        try:
            library.discard(other_id, merge_into=best_id)
        except (KeyError, ValueError):
            continue
        discarded += 1
    return discarded


def merge(library: Any, record_id: int, merge_into: int) -> None:
    """Discard ``record_id`` folding its annotations into ``merge_into``."""
    library.discard(record_id, merge_into=merge_into)


def discard(library: Any, record_id: int) -> None:
    """Discard ``record_id`` with no merge; annotations are not folded."""
    library.discard(record_id)


def dedupe(library: Any) -> int:
    """Keep-best + merge every duplicate group; returns rows discarded.

    The same operation the CLI ``db-dedupe`` performs, sharing the library's
    own grouping and merge logic.
    """
    total = 0
    for group in duplicate_groups(library):
        total += keep_best(library, group)
    return total


# --- similar-sounds helpers ---------------------------------------------------


def _open_sidecar(
    asset_path: str | Path | None,
) -> waveassets.WaveAssetStore | None:
    """A fresh connection to an existing wave sidecar, or ``None``."""
    if asset_path is None or not str(asset_path):
        return None
    if not Path(asset_path).exists():
        return None
    try:
        return waveassets.WaveAssetStore(asset_path)
    except Exception:
        return None


def _wave_resolver(store: waveassets.WaveAssetStore | None) -> Any:
    """What a user-RAM voice plays, read from ``store``; ``None`` without one."""
    if store is None:
        return None

    def resolve(row: Any, wave: Any) -> Any:
        try:
            return store.waveform_signature(row.id, wave.number)
        except Exception:
            return None

    return resolve


# --- dedupe adapters ----------------------------------------------------------


def make_similar_provider(
    asset_path: str | Path | None,
) -> Callable[
    [Any, Callable[[], bool], Callable[[int, int], None] | None],
    similarity.SimilarityReport,
]:
    """Return the TG500 similar-sounds provider for ``asset_path``.

    The factory captures only the sidecar path.  When the provider runs, it
    opens its own read connection (if the sidecar exists) in the caller's
    worker thread and closes it on success, exceptions or cancellation.
    ``cancel`` is a zero-argument boolean callable; progress is forwarded
    every hundred comparisons and on the final update.
    """
    captured_path = asset_path

    def provider(
        rows: Any,
        cancel: Callable[[], bool],
        progress: Callable[[int, int], None] | None,
    ) -> similarity.SimilarityReport:
        store = _open_sidecar(captured_path)
        last = 0

        def report_progress(done: int, total: int) -> None:
            nonlocal last
            if done - last >= 100 or done == total:
                last = done
                if progress is not None:
                    progress(done, total)

        try:
            return similarity.find_similar(
                rows,
                resolve_user_wave=_wave_resolver(store),
                cancel=cancel,
                progress=report_progress,
            )
        finally:
            if store is not None:
                try:
                    store.close()
                except Exception:
                    pass

    return provider


def compare_pair_lines(pair: similarity.SimilarPair) -> list[str]:
    """The full comparison of one similar pair as plain lines."""
    return compare_lines(pair, preamble=("Both voices play the same waveform.",))


def _refusal_message(record_id: Any, detail: str) -> str:
    return (
        f"hard deletion refused for row {record_id}: {detail}; "
        "press H to hide it reversibly"
    )


def _linked_refusal(record_id: Any) -> str:
    return _refusal_message(
        record_id, "row is linked to stored wave assets (record_wave_set)"
    )


def _uncheckable_refusal(record_id: Any, detail: str) -> str:
    return _refusal_message(record_id, f"cannot verify wave asset links: {detail}")


def _record_id_for_guard(record: Any) -> Any:
    try:
        return getattr(record, "id", None)
    except Exception:
        return None


def _inspect_sidecar_links(path: Path, record_id: Any) -> str | None:
    """Check one record id in an existing sidecar without creating or migrating it."""
    detail = ""
    link_found = False
    try:
        uri = path.absolute().as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True)
    except (sqlite3.Error, OSError, ValueError) as exc:
        return _uncheckable_refusal(record_id, str(exc) or type(exc).__name__)
    try:
        version_row = connection.execute("PRAGMA user_version").fetchone()
        version = int(version_row[0]) if version_row is not None else 0
        if version > waveassets.SCHEMA_VERSION:
            detail = f"sidecar schema {version} is newer than supported"
        else:
            row = connection.execute(
                "SELECT 1 FROM record_wave_set WHERE record_id = ? LIMIT 1",
                (record_id,),
            ).fetchone()
            link_found = row is not None
    except (sqlite3.Error, OSError, ValueError, TypeError) as exc:
        detail = str(exc) or type(exc).__name__
    finally:
        try:
            connection.close()
        except Exception:
            pass
    if detail:
        return _uncheckable_refusal(record_id, detail)
    if link_found:
        return _linked_refusal(record_id)
    return None


def _file_asset_guard(path: Path) -> Callable[[Any], str | None]:
    def guard(record: Any) -> str | None:
        record_id = _record_id_for_guard(record)
        try:
            path.lstat()
        except FileNotFoundError:
            return None
        except OSError as exc:
            return _uncheckable_refusal(record_id, str(exc) or type(exc).__name__)
        if record_id is None:
            return _uncheckable_refusal(record_id, "record has no id")
        return _inspect_sidecar_links(path, record_id)

    return guard


def _store_asset_guard(store: Any) -> Callable[[Any], str | None]:
    def guard(record: Any) -> str | None:
        record_id = _record_id_for_guard(record)
        if record_id is None:
            return _uncheckable_refusal(record_id, "record has no id")
        try:
            has_link = getattr(store, "has_link", None)
            if callable(has_link):
                linked = bool(has_link(record_id))
            else:
                set_for_record = getattr(store, "set_for_record", None)
                if not callable(set_for_record):
                    return _uncheckable_refusal(
                        record_id, "asset store cannot check links"
                    )
                linked = set_for_record(record_id) is not None
        except Exception as exc:
            return _uncheckable_refusal(record_id, str(exc) or type(exc).__name__)
        return _linked_refusal(record_id) if linked else None

    return guard


def _is_memory_library(library_path: Any) -> bool:
    return library_path is None or str(library_path) in ("", ":memory:")


def _normalised_path(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value)
    if not text:
        return None
    if text == ":memory:":
        return text
    try:
        return str(Path(text).expanduser().resolve())
    except (OSError, RuntimeError):
        return text


def _store_matches_library(
    asset_store: Any, memory: bool, expected: str | None
) -> bool:
    if asset_store is None:
        return False
    try:
        store_path = getattr(asset_store, "path", None)
    except Exception:
        return False
    if store_path is None:
        return False
    if memory:
        return _normalised_path(store_path) == ":memory:"
    if expected is None:
        return False
    return _normalised_path(store_path) == _normalised_path(expected)


def make_asset_guard(
    library_path: str | Path | None,
    asset_store: Any = None,
) -> Callable[[Any], str | None]:
    """Return the live linked-row guard for ``library_path``.

    ``None`` permits hard deletion; a nonempty reason refuses it and points
    to the reversible ``H`` hide.  The sidecar is derived from the actual
    library path, never from the application default.  An injected store is
    used only when it belongs to this library and stays caller-owned; a memory
    library has only its injected memory store.  A file-backed sidecar is
    inspected read-only on every call and is never created or migrated.
    """
    memory = _is_memory_library(library_path)
    expected: str | None = None
    if not memory:
        from tg500ed import libraryassets

        expected = libraryassets.asset_path_for(str(library_path))
    if _store_matches_library(asset_store, memory, expected):
        return _store_asset_guard(asset_store)
    if memory or expected is None:

        def allow_unlinked(_record: Any) -> str | None:
            return None

        return allow_unlinked
    return _file_asset_guard(Path(expected))


class SideKeysDedupeScreen(SharedDedupeScreen):
    """The shared dedupe screen with its side keys given priority.

    The shared screen binds left, right and tab to choosing the first or
    second voice, but not as priority bindings. The focused table binds
    left and right to horizontal scrolling, so on a table wide enough to
    scroll the table took the keys and the side never changed. The old
    local modal had these three as priority bindings; this restores that.
    """

    BINDINGS: ClassVar[list[Any]] = [
        *(
            binding
            for binding in SharedDedupeScreen.BINDINGS
            if getattr(binding, "key", None) not in ("left", "right", "tab")
        ),
        Binding("left", "side_left", "Side left", show=False, priority=True),
        Binding("right", "side_right", "Side right", show=False, priority=True),
        Binding("tab", "side_toggle", "Toggle side", show=False, priority=True),
    ]


# aliases
LibraryDedupe = LibraryDedupeScreen
LibraryDedupeView = LibraryDedupeScreen
LibraryDedupePage = LibraryDedupeScreen
DedupeScreen = LibraryDedupeScreen
DedupeView = LibraryDedupeScreen
DedupePage = LibraryDedupeScreen
LibraryMerge = LibraryDedupeScreen
MergeScreen = LibraryDedupeScreen

__all__ = [
    "DedupePage",
    "DedupeScreen",
    "DedupeView",
    "LibraryDedupe",
    "LibraryDedupePage",
    "LibraryDedupeScreen",
    "LibraryDedupeView",
    "LibraryMerge",
    "MergeScreen",
    "_literal",
    "compare_pair_lines",
    "dedupe",
    "discard",
    "duplicate_groups",
    "keep_best",
    "make_asset_guard",
    "make_similar_provider",
    "merge",
]
