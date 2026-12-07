# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""A20: undo and write gate.

``w`` arms a real :class:`tg500.undo.SessionGate` (full safety backup, shared
with one :class:`tg500.undo.WriteSession`); ``u`` undoes the last write; ``U``
undoes all.  Every inverse is itself a gated write with read-back; a locked
gate sends nothing; nothing is written without backup + read-back.  No MIDI
port is opened; names are invented; fake devices are used.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fake_midi import FakeTransport
from textual.widgets import Static

from tg500 import backup, banks, dumps, messages
from tg500.bridge import Bridge
from tg500.undo import SessionGate, WriteSession
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.editor import EditorScreen

VOICE_FMT = "0065VC"
VOICE_MT = 0


def _voice_record(mn: int, name: str) -> dumps.Record:
    data = bytearray(dumps.FORMATS[VOICE_FMT][1] or 206)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    frame = messages.bulk_dump(0, VOICE_FMT, VOICE_MT, mn, bytes(data))
    return dumps.parse_dump(frame)


def _record_for(target: backup.BackupTarget, name: str = "x") -> dumps.Record:
    length = dumps.FORMATS[target.fmt][1] or 206
    data = bytearray(length)
    data[dumps.NAME_SLICE] = dumps.encode_name(f"{name}{target.index:03d}")
    frame = messages.bulk_dump(0, target.fmt, target.mt, target.mn, bytes(data))
    return dumps.parse_dump(frame)


def _all_records(name: str = "x") -> list[dumps.Record]:
    return [_record_for(t, name) for t in backup.default_targets()]


class MemoryDevice(FakeTransport):
    """A fake unit answering bulk requests from a record store."""

    def __init__(self, records: list[dumps.Record]) -> None:
        super().__init__()
        self.records: dict[tuple[str, int, int], bytes] = {
            (r.fmt, r.mt, r.mn): r.raw for r in records
        }
        self.gate: Any = None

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


def _status(app: Tg500edApp) -> str:
    return str(app.query_one("#status", Static).render())


# --- w: arm a real SessionGate ---------------------------------------------


@pytest.mark.asyncio
async def test_w_arms_real_session_gate_with_backup(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        mem.sent.clear()
        assert app.gate is None  # locked before `w`
        assert app._arm_write_gate() is True
        # a real SessionGate, armed, with a full checksum-clean safety backup
        assert isinstance(app.gate, SessionGate)
        assert app.gate.armed is True
        assert app.gate.backup is not None
        assert app.gate.backup.entries
        assert not app.gate.backup.checksum_failures
        assert app.gate.backup.manifest_path.is_file()
        # one shared session bound to the same device + gate
        assert isinstance(app.session, WriteSession)
        assert app.session.bridge is bridge
        assert app.session.gate is app.gate
        assert bridge.gate is app.gate
        # arming took a full backup but wrote NOTHING to the unit
        assert _writes(mem) == []
        assert "write gate armed" in _status(app).lower()


@pytest.mark.asyncio
async def test_second_w_keeps_the_gate_without_a_new_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, _mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    calls: list[int] = []
    real_backup = backup.backup_all

    def counting(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return real_backup(*args, **kwargs)

    monkeypatch.setattr(backup, "backup_all", counting)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._arm_write_gate() is True
        assert len(calls) == 1
        # A second w must not take another full backup, and must not drop a
        # gate the user already armed.
        assert app._arm_write_gate() is True
        assert len(calls) == 1
        assert app.gate is not None and app.gate.armed is True
        assert "already armed" in _status(app).lower()


@pytest.mark.asyncio
async def test_w_is_ignored_while_an_import_is_running(tmp_path: Path) -> None:
    bridge, _mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_running = True
        assert app._arm_write_gate() is False
        assert app.gate is None
        app._import_running = False


@pytest.mark.asyncio
async def test_w_in_demo_cannot_arm_sends_nothing(tmp_path: Path) -> None:
    app = Tg500edApp(
        device=DemoDevice(),
        demo=True,
        port="",
        config_path=str(tmp_path / "c.toml"),
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._arm_write_gate() is False
        assert not isinstance(app.gate, SessionGate) or not app.gate.armed
        assert "real MIDI port" in _status(app)
        # pressing `w` in demo sends nothing and leaves a locked gate
        await pilot.press("w")
        await pilot.pause()
        assert app.session is None


@pytest.mark.asyncio
async def test_locked_gate_sends_nothing(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        mem.sent.clear()
        # no `w`: gate locked -> u sends nothing, u/U are safe no-ops
        await pilot.press("u")
        await pilot.pause()
        await pilot.press("U")
        await pilot.pause()
        await pilot.pause()
        assert _writes(mem) == []
        assert app.session is None


# --- u: undo last write -----------------------------------------------------


@pytest.mark.asyncio
async def test_u_undoes_last_write_with_readback(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._arm_write_gate() is True
        session = app.session
        assert isinstance(session, WriteSession)

        before_record = bridge.read_record(VOICE_FMT, VOICE_MT, 0)
        before_bytes = bytes(before_record.data)
        new_record = _voice_record(0, "Renamed")
        session.write(new_record, action="rename voice 000")
        assert len(session.log) == 1

        mem.sent.clear()
        await pilot.press("u")
        await pilot.pause()
        await pilot.pause()
        writes = _writes(mem)
        # the inverse (previous record) was re-sent and read back
        assert len(writes) == 1
        assert bytes(writes[0].data) == before_bytes
        assert bytes(writes[0].data) != bytes(new_record.data)
        assert len(session.log) == 0
        # restored in the fake unit's store
        restored = dumps.parse_dump(mem.records[(VOICE_FMT, VOICE_MT, 0)])
        assert bytes(restored.data) == before_bytes
        assert "undid rename voice 000" in _status(app).lower()


@pytest.mark.asyncio
async def test_u_nothing_to_undo_is_safe(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._arm_write_gate() is True
        mem.sent.clear()
        await pilot.press("u")
        await pilot.pause()
        await pilot.pause()
        assert _writes(mem) == []
        assert "nothing to undo" in _status(app).lower()


@pytest.mark.asyncio
async def test_u_locked_gate_after_arm_sends_nothing(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._arm_write_gate() is True
        session = app.session
        assert isinstance(session, WriteSession)
        session.write(_voice_record(0, "Renamed"), action="rename voice 000")
        assert len(session.log) == 1

        app.gate.disarm()  # lock the gate
        mem.sent.clear()
        await pilot.press("u")
        await pilot.pause()
        await pilot.pause()
        assert _writes(mem) == []  # nothing sent
        assert len(session.log) == 1  # inverse kept
        assert "undo refused" in _status(app).lower()


@pytest.mark.asyncio
async def test_undo_is_itself_gated(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._arm_write_gate() is True
        session = app.session
        assert isinstance(session, WriteSession)
        session.write(_voice_record(0, "Renamed"), action="rename voice 000")
        mem.sent.clear()
        # call the shared session directly; undo is a gated write too
        session.undo()
        writes = _writes(mem)
        assert len(writes) == 1
        assert len(session.log) == 0


# --- U: undo all ------------------------------------------------------------


@pytest.mark.asyncio
async def test_U_undoes_all_writes_newest_first(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._arm_write_gate() is True
        session = app.session
        assert isinstance(session, WriteSession)

        original0 = bytes(bridge.read_record(VOICE_FMT, VOICE_MT, 0).data)
        original1 = bytes(bridge.read_record(VOICE_FMT, VOICE_MT, 1).data)
        session.write(_voice_record(0, "Renamed0"), action="rename voice 000")
        session.write(_voice_record(1, "Renamed1"), action="rename voice 001")
        assert len(session.log) == 2

        mem.sent.clear()
        await pilot.press("U")
        await pilot.pause()
        await pilot.pause()
        assert len(session.log) == 0
        restored0 = dumps.parse_dump(mem.records[(VOICE_FMT, VOICE_MT, 0)])
        restored1 = dumps.parse_dump(mem.records[(VOICE_FMT, VOICE_MT, 1)])
        assert bytes(restored0.data) == original0
        assert bytes(restored1.data) == original1
        assert "undid 2" in _status(app).lower()


@pytest.mark.asyncio
async def test_U_nothing_to_undo_is_safe(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._arm_write_gate() is True
        mem.sent.clear()
        await pilot.press("U")
        await pilot.pause()
        await pilot.pause()
        assert _writes(mem) == []
        assert "nothing to undo" in _status(app).lower()


def test_write_session_undo_all_count() -> None:
    # shared-library unit check on a minimal fake bridge
    class _Bridge:
        def __init__(self) -> None:
            self.gate = SessionGate()
            self.writes: list[Any] = []

        def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
            return _voice_record(mn, "before")

        def write_record(self, record: dumps.Record) -> None:
            self.writes.append(record)

        def read_back(self, record: dumps.Record) -> dumps.Record:
            return record

    b = _Bridge()
    gate = SessionGate()

    class _FakeBackup:
        entries = (object(),)
        checksum_failures = ()

        @property
        def manifest_path(self) -> Path:
            return Path(__file__)

    gate.arm(_FakeBackup())  # type: ignore[arg-type]
    b.gate = gate
    session = WriteSession(b)  # type: ignore[arg-type]
    assert session.undo_all() == 0
    session.log.record("a", _voice_record(0, "x"), _voice_record(0, "y"))
    session.log.record("b", _voice_record(1, "x"), _voice_record(1, "y"))
    assert session.undo_all() == 2
    assert len(session.log) == 0
    assert session.undo_all() == 0


# --- editors use the same gate/session -------------------------------------


@pytest.mark.asyncio
async def test_editor_uses_same_gate_and_session(tmp_path: Path) -> None:
    bridge, _mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._arm_write_gate() is True
        screen = app._editor_screen_for(app.banks[0], 0)
        assert isinstance(screen, EditorScreen)
        assert screen.gate is app.gate
        assert screen.session is app.session
        assert screen.armed is True


@pytest.mark.asyncio
async def test_editor_not_armed_in_demo(tmp_path: Path) -> None:
    app = Tg500edApp(
        device=DemoDevice(), demo=True, port="", config_path=str(tmp_path / "c.toml")
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[0], 0)
        assert screen.gate is app.gate
        assert screen.armed is False
        assert screen.session is app.session


# --- no write without backup + read-back -----------------------------------


@pytest.mark.asyncio
async def test_import_write_requires_w_gate(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Alpha")
    app = _make_app(bridge, tmp_path)
    # invented import source record
    source = type("S", (), {})()
    source.records = [_voice_record(0, "Invented")]
    app._import_source = source
    async with app.run_test() as pilot:
        await pilot.pause()
        mem.sent.clear()
        # locked gate: nothing written
        assert app._import_write() is False
        assert _writes(mem) == []
        assert "not armed" in _status(app).lower()
