# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""CLI ``export``, ``send``, ``store`` and the ``db-*`` commands."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tg500 import banks, dumps, messages, syxdb
from tg500ed import cli


class FakeTransport:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeDevice:
    def __init__(self) -> None:
        self.profile = banks.TG500
        self.device_number = 9
        self.transport = FakeTransport()
        self.gate: Any = None
        self.reads: list[tuple[str, int, int]] = []
        self.writes: list[dumps.Record] = []

    @property
    def closed(self) -> bool:
        return self.transport.closed

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        self.reads.append((fmt, mt, mn))
        width = dumps.FORMATS[fmt][1]
        assert width is not None
        data = bytearray(width)
        data[dumps.NAME_SLICE] = dumps.encode_name(f"Slot{mn:03d}")
        return dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))

    def read_edit_buffer(self, fmt: str) -> dumps.Record:
        width = dumps.FORMATS[fmt][1]
        assert width is not None
        data = bytearray(width)
        data[dumps.NAME_SLICE] = dumps.encode_name("EditVox")
        return dumps.parse_dump(messages.bulk_dump(0, fmt, 127, 0, bytes(data)))

    def write_record(self, sent: dumps.Record) -> None:
        assert self.gate is not None
        assert getattr(self.gate, "armed", False)
        self.writes.append(sent)

    def read_back(self, sent: dumps.Record) -> dumps.Record:
        return sent


def fake_connect(monkeypatch: pytest.MonkeyPatch, device: FakeDevice) -> None:
    monkeypatch.setattr(cli, "_connect", lambda args: device)


def make_syx(path: Path, mt: int = 0, mn: int = 0, name: str = "Alpha") -> Path:
    fmt = dumps.FMT_VOICE
    width = dumps.FORMATS[fmt][1]
    assert width is not None
    data = bytearray(width)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    frame = messages.bulk_dump(0, fmt, mt, mn, bytes(data))
    path.write_bytes(frame)
    return path


# --- export ------------------------------------------------------------------


def test_export_bank_writes_all_slots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    out = tmp_path / "out.syx"
    code = cli.main(["export", str(out), "int1-voices"])
    assert code == 0
    assert out.exists()
    assert len(device.reads) == 63
    assert device.closed
    assert "wrote 63 record(s)" in capsys.readouterr().out


def test_export_single_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    out = tmp_path / "one.syx"
    code = cli.main(["export", str(out), "int1-voices", "0"])
    assert code == 0
    assert len(device.reads) == 1
    assert "wrote 1 record(s)" in capsys.readouterr().out


def test_export_needs_bank_or_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def must_not_connect(args: object) -> None:
        raise AssertionError("export without source tried to connect")

    monkeypatch.setattr(cli, "_connect", must_not_connect)
    out = tmp_path / "out.syx"
    code = cli.main(["export", str(out)])
    assert code == 2
    assert "export needs --bank or --db" in capsys.readouterr().err


def test_export_db_not_implemented(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    db = tmp_path / "lib.db"
    out = tmp_path / "out.syx"
    code = cli.main(["export", str(out), "--db", str(db)])
    assert code == 2
    assert "not implemented" in capsys.readouterr().err


# --- send --------------------------------------------------------------------


def test_send_writes_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    src = make_syx(tmp_path / "in.syx")
    safety = tmp_path / "safety"
    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "send",
            str(src),
            "--safety",
            str(safety),
        ]
    )
    assert code == 0
    assert len(device.writes) == 1
    assert device.closed
    out = capsys.readouterr().out
    assert "sent 1 record(s)" in out


def test_send_gate_enforced_before_connect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def must_not_connect(args: object) -> None:
        raise AssertionError("send connected without the gate")

    monkeypatch.setattr(cli, "_connect", must_not_connect)
    src = make_syx(tmp_path / "in.syx")
    code = cli.main(["send", str(src)])
    assert code == 2
    err = capsys.readouterr().err
    assert "pass --allow-write" in err or "pass --yes" in err


def test_send_unknown_target_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    src = make_syx(tmp_path / "in.syx", mt=5, mn=0)
    code = cli.main(["--port", "Fake", "--allow-write", "--yes", "send", str(src)])
    assert code == 2
    assert "target" in capsys.readouterr().err or "unknown" in capsys.readouterr().err


# --- store -------------------------------------------------------------------


def test_store_writes_edit_buffer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    safety = tmp_path / "safety"
    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "store",
            "int1-voices",
            "0",
            "--safety",
            str(safety),
        ]
    )
    assert code == 0
    assert len(device.writes) == 1
    assert device.closed
    assert "stored edit buffer" in capsys.readouterr().out


def test_store_gate_enforced_before_connect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def must_not_connect(args: object) -> None:
        raise AssertionError("store connected without the gate")

    monkeypatch.setattr(cli, "_connect", must_not_connect)
    code = cli.main(["store", "int1-voices", "0"])
    assert code == 2


def test_store_bad_slot_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    code = cli.main(
        ["--port", "Fake", "--allow-write", "--yes", "store", "int1-voices", "999"]
    )
    assert code == 2
    assert device.closed


# --- db-import --------------------------------------------------------------


def test_db_import_success(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "lib.db"
    src = make_syx(tmp_path / "in.syx")
    code = cli.main(["db-import", str(src), "--db", str(db)])
    assert code == 0
    assert "imported 1 record(s)" in capsys.readouterr().out
    with syxdb.SyxLibrary(str(db)) as lib:
        assert lib.count() == 1


def test_db_import_empty_file_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    empty = tmp_path / "empty.syx"
    empty.write_bytes(b"")
    code = cli.main(["db-import", str(empty), "--db", str(db)])
    assert code == 1
    assert "empty" in capsys.readouterr().err.lower()


# --- db-list ----------------------------------------------------------------


def test_db_list_shows_records(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    src = make_syx(tmp_path / "in.syx", name="Alpha")
    cli.main(["db-import", str(src), "--db", str(db)])
    capsys.readouterr()
    code = cli.main(["db-list", "--db", str(db)])
    assert code == 0
    out = capsys.readouterr().out
    assert "Alpha" in out
    assert "1 record(s)" in out


def test_db_list_empty(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "lib.db"
    # create empty db by opening
    with syxdb.SyxLibrary(str(db)):
        pass
    code = cli.main(["db-list", "--db", str(db)])
    assert code == 0
    assert "0 record(s)" in capsys.readouterr().out


# --- db-rate / db-tag / db-note --------------------------------------------


def test_db_rate_tag_note(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "lib.db"
    src = make_syx(tmp_path / "in.syx")
    cli.main(["db-import", str(src), "--db", str(db)])
    capsys.readouterr()
    # rate
    code = cli.main(["db-rate", "1", "5", "--db", str(db)])
    assert code == 0
    # tag
    code = cli.main(["db-tag", "1", "fav", "--db", str(db)])
    assert code == 0
    # note
    code = cli.main(["db-note", "1", "hello", "--db", str(db)])
    assert code == 0
    with syxdb.SyxLibrary(str(db)) as lib:
        rec = lib.get(1)
        assert rec is not None
        assert rec.rating == 5
        assert rec.tags == "fav"
        assert rec.note == "hello"


def test_db_rate_bad_id_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    with syxdb.SyxLibrary(str(db)):
        pass
    code = cli.main(["db-rate", "999", "5", "--db", str(db)])
    assert code == 2
    assert capsys.readouterr().err != ""


# --- db-dedupe --------------------------------------------------------------


def test_db_dedupe_merges_duplicates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    src = make_syx(tmp_path / "in.syx")
    code = cli.main(["db-import", str(src), "--db", str(db)])
    assert code == 0
    out = capsys.readouterr().out
    assert "imported 1 record(s)" in out
    assert "skipped 0 duplicate(s)" in out
    with syxdb.SyxLibrary(str(db)) as lib:
        assert lib.count() == 1
    # db-import now skips duplicates of the same sound, so re-importing
    # the same file inserts nothing and leaves nothing for db-dedupe.
    code = cli.main(["db-import", str(src), "--db", str(db)])
    assert code == 0
    out = capsys.readouterr().out
    assert "imported 0 record(s)" in out
    assert "skipped 1 duplicate(s)" in out
    with syxdb.SyxLibrary(str(db)) as lib:
        assert lib.count() == 1
    code = cli.main(["db-dedupe", "--db", str(db)])
    assert code == 0
    assert "deduped 0 record(s)" in capsys.readouterr().out
    with syxdb.SyxLibrary(str(db)) as lib:
        assert lib.count() == 1
    # Create a real duplicate directly through the library API, bypassing
    # the db-import duplicate policy, so db-dedupe still has a row to merge.
    with syxdb.SyxLibrary(str(db)) as lib:
        existing = lib.get(1)
        assert existing is not None
        lib.insert_record(
            existing.record, kind=existing.kind, name=existing.name
        )
        assert lib.count() == 2
    code = cli.main(["db-dedupe", "--db", str(db)])
    assert code == 0
    out = capsys.readouterr().out
    assert "deduped 1 record(s)" in out
    with syxdb.SyxLibrary(str(db)) as lib:
        assert lib.count() == 1


def test_db_dedupe_no_duplicates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    src = make_syx(tmp_path / "in.syx")
    cli.main(["db-import", str(src), "--db", str(db)])
    capsys.readouterr()
    code = cli.main(["db-dedupe", "--db", str(db)])
    assert code == 0
    assert "deduped 0 record(s)" in capsys.readouterr().out


# --- db-capture -------------------------------------------------------------


def test_db_capture_writes_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    db = tmp_path / "lib.db"
    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "db-capture",
            "int1-voices",
            "0",
            "--db",
            str(db),
        ]
    )
    assert code == 0
    assert device.closed
    assert "captured" in capsys.readouterr().out
    with syxdb.SyxLibrary(str(db)) as lib:
        assert lib.count() == 1


def test_db_capture_gate_enforced_before_connect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def must_not_connect(args: object) -> None:
        raise AssertionError("db-capture connected without the gate")

    monkeypatch.setattr(cli, "_connect", must_not_connect)
    db = tmp_path / "lib.db"
    code = cli.main(["db-capture", "int1-voices", "0", "--db", str(db)])
    assert code == 2


def test_db_capture_bad_slot_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    db = tmp_path / "lib.db"
    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "db-capture",
            "int1-voices",
            "999",
            "--db",
            str(db),
        ]
    )
    assert code == 2
    assert device.closed


# --- db-send ----------------------------------------------------------------


def test_db_send_writes_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    db = tmp_path / "lib.db"
    src = make_syx(tmp_path / "in.syx")
    cli.main(["db-import", str(src), "--db", str(db)])
    capsys.readouterr()
    safety = tmp_path / "safety"
    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "db-send",
            "1",
            "int1-voices",
            "0",
            "--db",
            str(db),
            "--safety",
            str(safety),
        ]
    )
    assert code == 0
    assert len(device.writes) == 1
    assert device.closed
    assert "sent library" in capsys.readouterr().out


def test_db_send_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    db = tmp_path / "lib.db"
    src = make_syx(tmp_path / "in.syx", name="Alpha")
    cli.main(["db-import", str(src), "--db", str(db)])
    capsys.readouterr()
    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "db-send",
            "1",
            "int1-voices",
            "0",
            "--db",
            str(db),
            "--preview",
        ]
    )
    assert code == 0
    assert "preview:" in capsys.readouterr().out
    assert device.writes == []


def test_db_send_gate_enforced_before_connect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def must_not_connect(args: object) -> None:
        raise AssertionError("db-send connected without the gate")

    monkeypatch.setattr(cli, "_connect", must_not_connect)
    db = tmp_path / "lib.db"
    code = cli.main(["db-send", "1", "int1-voices", "0", "--db", str(db)])
    assert code == 2


def test_db_send_bad_id_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    db = tmp_path / "lib.db"
    with syxdb.SyxLibrary(str(db)):
        pass
    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "db-send",
            "999",
            "int1-voices",
            "0",
            "--db",
            str(db),
        ]
    )
    assert code == 2
    assert "no record" in capsys.readouterr().err


def test_send_gate_message_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def must_not_connect(args: object) -> None:
        raise AssertionError("connected")

    monkeypatch.setattr(cli, "_connect", must_not_connect)
    src = make_syx(tmp_path / "in.syx")
    code = cli.main(["send", str(src)])
    assert code == 2
    err = capsys.readouterr().err
    assert "pass --allow-write" in err or "pass --yes" in err


def test_db_fav_toggles_the_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    src = make_syx(tmp_path / "in.syx")
    cli.main(["db-import", str(src), "--db", str(db)])
    capsys.readouterr()

    code = cli.main(["db-fav", "1", "--db", str(db)])
    assert code == 0
    assert "is a favourite" in capsys.readouterr().out
    with syxdb.SyxLibrary(str(db)) as lib:
        record = lib.get(1)
        assert record is not None
        assert record.favourite is True

    code = cli.main(["db-fav", "1", "--db", str(db)])
    assert code == 0
    assert "not a favourite" in capsys.readouterr().out
    with syxdb.SyxLibrary(str(db)) as lib:
        record = lib.get(1)
        assert record is not None
        assert record.favourite is False


def test_db_fav_bad_id_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    with syxdb.SyxLibrary(str(db)):
        pass
    code = cli.main(["db-fav", "999", "--db", str(db)])
    assert code == 2
    assert capsys.readouterr().err != ""
