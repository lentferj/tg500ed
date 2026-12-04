# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""A19: backup / restore UI.

``b`` backs up the selected unit (``backup.backup_all``) and shows the
manifest; ``R`` restores (``backup.restore_all``) with **two confirmations**,
a full pre-restore safety backup, read-back, an armed ``SessionGate`` (``w``)
and a per-record undo inverse.  Nothing is written in demo mode or with a
locked gate.  No MIDI port is opened; names are invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fake_midi import FakeTransport

from tg500 import backup, banks, dumps, messages
from tg500.bridge import Bridge
from tg500.undo import SessionGate
from tg500ed.app import Tg500edApp
from tg500ed.screens.backup import BackupModal
from vinsynlib.ui.confirm import ConfirmScreen


class MemoryDevice(FakeTransport):
    """A fake unit answering bulk requests from a record store."""

    def __init__(self, records: list[dumps.Record]) -> None:
        super().__init__()
        self.records: dict[tuple[str, int, int], bytes] = {
            (r.fmt, r.mt, r.mn): r.raw for r in records
        }

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))
        if not messages.is_sysex(frame):
            return
        parsed = messages.parse(frame)
        if parsed.kind == messages.KIND_BULK_DUMP:
            record = dumps.parse_dump(frame)
            self.records[(record.fmt, record.mt, record.mn)] = bytes(frame)
        elif parsed.kind == messages.KIND_BULK_REQUEST:
            if parsed.fmt is None or parsed.mt is None or parsed.mn is None:
                return
            stored = self.records.get((parsed.fmt, parsed.mt, parsed.mn))
            if stored is not None:
                self.enqueue(stored)


def _record_for(target: backup.BackupTarget, name: str = "x") -> dumps.Record:
    length = dumps.FORMATS[target.fmt][1] or 206
    data = bytearray(length)
    data[dumps.NAME_SLICE] = dumps.encode_name(f"{name}{target.index:03d}")
    frame = messages.bulk_dump(0, target.fmt, target.mt, target.mn, bytes(data))
    return dumps.parse_dump(frame)


def _all_records(name: str = "x") -> list[dumps.Record]:
    return [_record_for(t, name) for t in backup.default_targets()]


def _memory_bridge(name: str = "x") -> tuple[Bridge, MemoryDevice]:
    mem = MemoryDevice(_all_records(name))
    return Bridge(banks.TG500, mem, device_number=15), mem


def _make_app(device: Any, tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=device,
        demo=False,
        port="fake",
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
    )


def _writes(mem: MemoryDevice) -> list[dumps.Record]:
    out: list[dumps.Record] = []
    for frame in mem.sent:
        try:
            if messages.parse(frame).kind == messages.KIND_BULK_DUMP:
                out.append(dumps.parse_dump(frame))
        except Exception:
            continue
    return out


# --- b: backup selection ----------------------------------------------------


@pytest.mark.asyncio
async def test_demo_backup_refused_nothing_sent(tmp_path: Path) -> None:
    from tg500ed.demo import DemoDevice

    app = Tg500edApp(
        device=DemoDevice(), demo=True, port="", config_path=str(tmp_path / "c.toml")
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._do_backup(str(tmp_path / "bk")) is False
        assert not (tmp_path / "bk").exists()
        assert "real MIDI port" in str(app.query_one("#status").render())


@pytest.mark.asyncio
async def test_backup_all_writes_manifest_and_shows_it(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        mem.sent.clear()
        dest = tmp_path / "bk"
        assert app._do_backup(str(dest)) is True
        # backup_all read everything; nothing was WRITTEN to the unit
        assert _writes(mem) == []
        assert (dest / "manifest.json").is_file()
        manifest = backup.read_manifest(dest)
        assert manifest.records
        assert app.backup is not None
        # a BackupModal showing the manifest is on top
        assert isinstance(app.screen, BackupModal)
        header = app.screen._header  # type: ignore[attr-defined]
        assert any("records:" in line for line in header)
        assert app.screen._rows  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_action_backup_opens_picker(tmp_path: Path) -> None:
    from vinsynlib.ui.prompt import PromptScreen

    bridge, _mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("b")
        await pilot.pause()
        await pilot.pause()
        assert isinstance(app.screen, PromptScreen)


# --- R: restore, two confirmations, gate ------------------------------------


@pytest.mark.asyncio
async def test_restore_cancels_when_manifest_missing(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._restore_dir_chosen(str(tmp_path / "nope"))
        await pilot.pause()
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_restore_requires_two_confirmations(tmp_path: Path) -> None:
    bridge, _mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    src = tmp_path / "src"
    backup.backup_all(bridge, src)
    async with app.run_test() as pilot:
        await pilot.pause()
        called: list[str] = []

        def _record(d: str) -> None:
            called.append(d)

        app._do_restore = _record  # type: ignore[assignment]
        app._restore_dir_chosen(str(src))
        await pilot.pause()
        assert isinstance(app.screen, BackupModal)  # manifest shown
        app.screen.dismiss(None)
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)  # first confirmation
        app.screen.dismiss(True)  # type: ignore[arg-type]
        await pilot.pause()
        assert called == []  # one confirmation is not enough
        assert isinstance(app.screen, ConfirmScreen)  # second confirmation
        app.screen.dismiss(True)  # type: ignore[arg-type]
        await pilot.pause()
        assert called == [str(src)]


@pytest.mark.asyncio
async def test_restore_second_confirmation_cancel(tmp_path: Path) -> None:
    bridge, _mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    src = tmp_path / "src"
    backup.backup_all(bridge, src)
    async with app.run_test() as pilot:
        await pilot.pause()
        called: list[str] = []

        def _record(d: str) -> None:
            called.append(d)

        app._do_restore = _record  # type: ignore[assignment]
        app._restore_dir_chosen(str(src))
        await pilot.pause()
        app.screen.dismiss(None)
        await pilot.pause()
        app.screen.dismiss(True)  # type: ignore[arg-type]
        await pilot.pause()
        app.screen.dismiss(False)  # type: ignore[arg-type]
        await pilot.pause()
        assert called == []


@pytest.mark.asyncio
async def test_restore_refused_without_armed_gate(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    src = tmp_path / "src"
    backup.backup_all(bridge, src)
    async with app.run_test() as pilot:
        await pilot.pause()
        mem.sent.clear()
        assert app.gate is None
        assert app._do_restore(str(src)) is False  # no `w`
        assert _writes(mem) == []  # locked gate sends nothing
        # a closed gate also sends nothing
        app.gate = SessionGate()
        assert app._do_restore(str(src)) is False
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_failed_restore_still_keeps_the_undo_inverse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    src = tmp_path / "src"
    backup.backup_all(bridge, src)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")  # `w`
        await pilot.pause()
        mem.sent.clear()

        def boom(*_args: object, **_kwargs: object) -> object:
            raise backup.RestoreError("partial failure")

        monkeypatch.setattr(backup, "restore_all", boom)
        assert app._do_restore(str(src)) is False
        assert app.session is not None
        assert len(app.session.log) >= 1
        status = str(app.query_one("#status").render()).lower()
        assert "partial failure" in status
        assert "undo available" in status
        assert "safety backup" in status


@pytest.mark.asyncio
async def test_restore_refused_in_demo(tmp_path: Path) -> None:
    from tg500ed.demo import DemoDevice

    app = Tg500edApp(
        device=DemoDevice(), demo=True, port="", config_path=str(tmp_path / "c.toml")
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._do_restore(str(tmp_path)) is False


@pytest.mark.asyncio
async def test_armed_restore_takes_safety_reads_back_keeps_undo(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    src = tmp_path / "src"
    backup.backup_all(bridge, src)  # source backup from the fake unit
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")  # `w`
        await pilot.pause()  # `w`: arm SessionGate with a full backup
        assert isinstance(app.gate, SessionGate)
        assert app.gate.armed
        # Change every stored record first, so the restore has real work to
        # do and a no-op would be visible.
        alternate = {(r.fmt, r.mt, r.mn): r.raw for r in _all_records("Beta")}
        mem.records.update(alternate)
        mem.sent.clear()

        assert app._do_restore(str(src)) is True

        manifest = backup.read_manifest(src)
        writes = _writes(mem)
        by_key = {(r.fmt, r.mt, r.mn): r for r in writes}
        # Every manifest record was written with exactly its saved bytes...
        for entry in manifest.records:
            key = (entry.fmt, entry.mt, entry.mn)
            saved = dumps.parse_dump((src / entry.file).read_bytes())
            assert key in by_key
            # Restore re-emits the payload under the bridge's device number,
            # so compare the record body, not the transport framing.
            assert by_key[key].data == saved.data
            assert mem.records[key] == by_key[key].raw
        # ...and a bulk request for the same address followed each write.
        written: set[tuple[str, int, int]] = set()
        read_back: set[tuple[str, int, int]] = set()
        for frame in mem.sent:
            parsed = messages.parse(frame)
            if parsed.kind == messages.KIND_BULK_DUMP:
                record = dumps.parse_dump(frame)
                written.add((record.fmt, record.mt, record.mn))
            elif (
                parsed.kind == messages.KIND_BULK_REQUEST
                and parsed.fmt is not None
                and parsed.mt is not None
                and parsed.mn is not None
            ):
                key = (parsed.fmt, parsed.mt, parsed.mn)
                if key in written:
                    read_back.add(key)
        assert read_back >= set(by_key)
        # a full pre-restore safety backup was taken first
        assert app.backup is not None
        assert (Path(app.backup.directory) / "manifest.json").is_file()
        assert "pre-restore-" in Path(app.backup.directory).name
        # per-record undo inverse kept on the shared session
        assert app.session is not None
        assert len(app.session.log) >= len(manifest.records)
        entry = app.session.log.last
        assert entry is not None
        assert entry.before.fmt == entry.after.fmt
        assert (
            entry.before.raw
            == alternate[(entry.before.fmt, entry.before.mt, entry.before.mn)]
        )
