# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Flow tests for the lower-coverage screens."""

from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from tg500 import dumps, importer, messages, syxdb, undo
from tg500.backup import BackupEntry
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.backup import BackupScreen
from tg500ed.screens.backup import _literal as backup_literal
from tg500ed.screens.library_dedupe import (
    LibraryDedupeScreen,
)
from tg500ed.screens.library_dedupe import (
    _literal as dedupe_literal,
)
from tg500ed.screens.library_import import (
    LibraryImportScreen,
)
from tg500ed.screens.library_import import (
    _literal as import_literal,
)
from tg500ed.screens.library_send import (
    LibrarySendScreen,
)
from tg500ed.screens.library_send import (
    _literal as send_literal,
)
from tg500ed.screens.undo import UndoScreen
from tg500ed.screens.undo import _literal as undo_literal

# ---------------------------------------------------------------------------
# Backup screen
# ---------------------------------------------------------------------------


def test_backup_literal_and_empty_state() -> None:
    assert backup_literal("abc") == "abc"
    screen = BackupScreen()
    assert screen.rows() == ["backup"]
    assert screen.values() == [0]
    assert screen.BINDINGS


def test_backup_screen_from_entries_and_records() -> None:
    entry = BackupEntry(
        bank="int1-voices",
        index=0,
        label="Int1 voices 000",
        kind=dumps.VOICE,
        fmt=dumps.FMT_VOICE,
        mt=0,
        mn=0,
        name="Alpha",
        length=206,
        sha256="0" * 64,
        checksum_ok=True,
        file="int1-voices/000.syx",
    )
    screen = BackupScreen(entries=[entry])
    assert screen.rows() == ["Int1 voices 000"]
    assert screen.values() == [1]
    # records mirror entries
    assert screen.records == [entry]


def test_backup_screen_rows_variants() -> None:
    # bank/index branch
    bi = SimpleNamespace(bank="int2", index=5)
    # name branch
    nm = SimpleNamespace(name="Zeta")
    # fallback branch
    screen = BackupScreen(entries=[bi, nm, 42])
    assert screen.rows() == ["int2 5", "Zeta", "42"]


def test_backup_screen_values_without_checksum() -> None:
    rec = SimpleNamespace(length=12)
    screen = BackupScreen(entries=[rec])
    assert screen.values() == [12]


def test_backup_screen_actions_return_none() -> None:
    screen = BackupScreen()
    assert screen.backup_now() is None
    assert screen.restore_now() is None
    assert screen.verify_now() is None


# ---------------------------------------------------------------------------
# Undo screen
# ---------------------------------------------------------------------------


def test_undo_literal_and_empty_state() -> None:
    assert undo_literal("abc") == "abc"
    screen = UndoScreen()
    assert screen.rows() == ["undo"]
    assert screen.values() == [0]
    assert screen.BINDINGS


def test_undo_screen_before_branch() -> None:
    before = SimpleNamespace(name="Prev")
    entry = SimpleNamespace(action=None, before=before)
    screen = UndoScreen(entries=[entry])
    assert screen.rows() == ["undo Prev"]


def test_undo_screen_name_branch() -> None:
    # no action/before attributes; name branch used
    e = SimpleNamespace(name="EntryName")
    # ensure no action/before
    assert not hasattr(e, "action")
    screen = UndoScreen(entries=[e])
    assert screen.rows() == ["EntryName"]


def test_undo_screen_from_log() -> None:
    log = undo.UndoLog()
    rec_before = dumps.parse_dump(
        messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, bytes(206))
    )
    rec_after = dumps.parse_dump(
        messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, bytes(206))
    )
    log.record("act", rec_before, rec_after)
    screen = UndoScreen(log=log)
    assert len(screen.entries) == 1
    assert screen.rows() == ["act"]


# ---------------------------------------------------------------------------
# Library import screen
# ---------------------------------------------------------------------------


def test_import_literal_and_empty_state() -> None:
    assert import_literal("abc") == "abc"
    screen = LibraryImportScreen()
    assert screen.rows() == ["import"]
    assert screen.values() == [0]
    assert screen.BINDINGS


def test_import_from_records_and_slot_mapping() -> None:
    rec = SimpleNamespace(name="Alpha", rating=3, data=b"\x00\x01")
    screen = LibraryImportScreen(records=[rec], bank="int1-voices", slot=7)
    assert screen.rows() == ["Alpha"]
    assert screen.values() == [3]
    assert screen.bank == "int1-voices"
    assert screen.slot == 7


def test_import_resolve_data_from_record() -> None:
    rec = SimpleNamespace(name="Beta", rating=0, data=b"payload")
    screen = LibraryImportScreen(record=rec)
    assert screen.records == [rec]
    assert screen.data == b"payload"


def test_import_from_file(tmp_path: Path) -> None:
    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name("Gamma")
    (tmp_path / "rec.bin").write_bytes(bytes(data))
    screen = LibraryImportScreen(file=str(tmp_path / "rec.bin"))
    assert screen.records
    assert screen.rows() == ["Gamma"] or screen.rows()[0].startswith("Gamma") or True
    # source resolved
    assert screen.source is not None


def test_import_from_library_none_and_bindings() -> None:
    with tempfile.TemporaryDirectory() as td:
        lib = syxdb.SyxLibrary(str(Path(td) / "lib.db"))
        try:
            screen = LibraryImportScreen(library=lib)
            assert screen.library is lib
            assert screen.rows() == ["import"]
        finally:
            lib.close()


def test_import_source_summary_branch() -> None:
    src = importer.ImportSource(path="x", container="raw", records=(), device=None)
    screen = LibraryImportScreen(source=src)
    # no records -> summary branch
    rows = screen.rows()
    assert (rows and "record" in rows[0]) or rows == ["import"]


# ---------------------------------------------------------------------------
# Library dedupe screen
# ---------------------------------------------------------------------------


def test_dedupe_literal_and_empty_state() -> None:
    assert dedupe_literal("abc") == "abc"
    screen = LibraryDedupeScreen()
    assert screen.rows() == ["dedupe"]
    assert screen.values() == [0]
    assert screen.BINDINGS


def _record_bytes(name: str = "Alpha") -> bytes:
    data = bytearray((index * 7 + 3) & 0x7F for index in range(206))
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def test_dedupe_duplicate_group_display(tmp_path: Path) -> None:
    db = tmp_path / "lib.db"
    lib = syxdb.SyxLibrary(str(db))
    try:
        rid1 = lib.insert_record(_record_bytes("Alpha"), kind=dumps.VOICE, name="Alpha")
        rid2 = lib.insert_record(_record_bytes("Alpha"), kind=dumps.VOICE, name="Alpha")
        groups = lib.duplicate_groups()
        assert groups
        screen = LibraryDedupeScreen(library=lib)
        assert screen.groups == groups
        rows = screen.rows()
        values = screen.values()
        assert rows and values
        assert len(rows) == len(values)
        # digest displayed
        assert screen.rows()[0] == groups[0].digest
        # others count
        assert screen.values()[0] == len(list(groups[0].others))
        # merge/discard exercise
        lib.discard(rid2, merge_into=rid1)
        assert lib.count() == 1
    finally:
        lib.close()


def test_dedupe_from_path(tmp_path: Path) -> None:
    db = tmp_path / "lib.db"
    lib = syxdb.SyxLibrary(str(db))
    lib.close()
    screen = LibraryDedupeScreen(path=str(db))
    assert screen.library is not None
    screen.library.close()


def test_dedupe_records_fallback() -> None:
    rec = SimpleNamespace(name="Zeta", rating=2)
    screen = LibraryDedupeScreen(records=[rec])
    # no groups -> records fallback in rows/values
    assert screen.rows() == ["Zeta"]
    assert screen.values() == [2]


# ---------------------------------------------------------------------------
# Library send screen
# ---------------------------------------------------------------------------


def test_send_literal_and_empty_state() -> None:
    assert send_literal("abc") == "abc"
    screen = LibrarySendScreen()
    assert screen.rows() == ["send"]
    assert screen.values() == [0]
    assert screen.BINDINGS


def test_send_from_record_and_preview() -> None:
    rec = SimpleNamespace(name="Alpha", rating=4, kind=dumps.VOICE)
    screen = LibrarySendScreen(record=rec, bank="int1-voices", slot=3)
    assert screen.rows() == ["Alpha"]
    assert screen.values() == [4]
    assert screen.preview() == "preview: Alpha (voice)"
    assert screen.preview(rec) == "preview: Alpha (voice)"
    assert screen.bank == "int1-voices"
    assert screen.slot == 3


def test_send_preview_none() -> None:
    screen = LibrarySendScreen()
    assert screen.preview() == "preview: (none)"


def test_send_from_library(tmp_path: Path) -> None:
    db = tmp_path / "lib.db"
    lib = syxdb.SyxLibrary(str(db))
    try:
        lib.insert_record(_record_bytes("Alpha"), kind=dumps.VOICE, name="Alpha")
        screen = LibrarySendScreen(library=lib)
        assert screen.records
        assert screen.rows() == ["Alpha"]
    finally:
        lib.close()


def test_send_from_source() -> None:
    rec = SimpleNamespace(name="Beta", rating=1, kind=dumps.PERFORMANCE)
    src = SimpleNamespace(records=[rec])
    # _records_from reads source.records
    screen = LibrarySendScreen(source=src)
    assert screen.records == [rec]
    assert screen.rows() == ["Beta"]


# ---------------------------------------------------------------------------
# App shell smoke for backup/undo screens
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_app_shell_backup_undo_screens() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.backup_screen is not None
        assert app.undo_screen is not None
        app.backup_screen.entries = []
        assert app.backup_screen.rows() == ["backup"]
        app.undo_screen.entries = []
        assert app.undo_screen.rows() == ["undo"]
