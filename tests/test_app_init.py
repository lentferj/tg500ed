# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""A23: initialise a stored voice/drum/performance/multi record.

``N`` initialises the focused slot with ``tg500.initial.initial_record``.  No
port is opened; every test drives a fake in-memory transport.  A real armed
``SessionGate`` is required; a one-record safety backup is taken; writes go
through the shared ``WriteSession`` with read-back; the previous record is kept
as an undo inverse.  Names in tests are invented; no real Yamaha names.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fake_midi import FakeTransport
from textual.widgets import DataTable

from tg500 import backup, banks, dumps, initial, messages
from tg500.bridge import Bridge
from tg500.undo import SessionGate, WriteSession
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice


class MemoryDevice(FakeTransport):
    """A fake unit answering bulk requests from an in-memory record store."""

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


def _record_for(target: backup.BackupTarget, name: str = "slot") -> dumps.Record:
    length = dumps.FORMATS[target.fmt][1] or 206
    data = bytearray(length)
    data[dumps.NAME_SLICE] = dumps.encode_name(f"{name}{target.index:03d}")
    frame = messages.bulk_dump(0, target.fmt, target.mt, target.mn, bytes(data))
    return dumps.parse_dump(frame)


def _all_records(name: str = "slot") -> list[dumps.Record]:
    return [_record_for(t, name) for t in backup.default_targets()]


def _memory_bridge(name: str = "slot") -> tuple[Bridge, MemoryDevice]:
    mem = MemoryDevice(_all_records(name))
    return Bridge(banks.TG500, mem, device_number=15), mem


def _make_app(device: Any, tmp_path: Path, *, demo: bool = False) -> Tg500edApp:
    return Tg500edApp(
        device=device,
        demo=demo,
        port="" if demo else "fake",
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


def _sent(mem: MemoryDevice) -> list[Any]:
    return [messages.parse(f) for f in mem.sent if messages.is_sysex(f)]


# --- gate / safe targets ----------------------------------------------------


@pytest.mark.asyncio
async def test_init_requires_real_port_and_armed_gate(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        mem.sent.clear()
        # locked gate: nothing at all is sent (no backup reads, no writes)
        assert (
            app._do_init(kind=banks.Kind.VOICE, bank_key="int1-voices", slot=0) is False
        )
        assert mem.sent == []
        assert _writes(mem) == []
        assert "not armed" in str(app.query_one("#status").render()).lower()

        # a disarmed SessionGate is still a locked gate
        app.gate = SessionGate()
        assert (
            app._do_init(kind=banks.Kind.VOICE, bank_key="int1-voices", slot=0) is False
        )
        assert mem.sent == []
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_init_refused_in_demo_sends_nothing(tmp_path: Path) -> None:
    app = Tg500edApp(
        device=DemoDevice(),
        demo=True,
        port="",
        config_path=str(tmp_path / "c.toml"),
        favorites_path=":memory:",
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        assert (
            app._do_init(kind=banks.Kind.VOICE, bank_key="int1-voices", slot=0) is False
        )
        # demo has no wire to inspect; action is a safe no-op
        await pilot.press("N")
        await pilot.pause()
        assert "no real MIDI port" in str(app.query_one("#status").render())


@pytest.mark.asyncio
async def test_init_refuses_setup_rom_and_invalid_drum_kit(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")  # `w`
        await pilot.pause()
        assert isinstance(app.gate, SessionGate) and app.gate.armed
        mem.sent.clear()

        assert app._do_init(kind=banks.Kind.SETUP, bank_key="setup", slot=0) is False
        assert (
            app._do_init(kind=banks.Kind.VOICE, bank_key="pre1-voices", slot=0) is False
        )
        assert (
            app._do_init(kind=banks.Kind.DRUM, bank_key="int1-drum", slot=0, kit="nope")
            is False
        )
        assert _writes(mem) == []


# --- the gated write path ---------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "bank_key", "fmt", "mn", "name"),
    [
        (banks.Kind.VOICE, "int1-voices", dumps.FMT_VOICE, 0, "Init Vce"),
        (banks.Kind.PERFORMANCE, "int1-performances", dumps.FMT_PERF, 0, "InitPerf"),
        (banks.Kind.MULTI, "multi", dumps.FMT_MULTI, 0, "Init Mlt"),
        (banks.Kind.DRUM, "int1-drum", dumps.FMT_DRUM, 63, "DR Kit"),
    ],
)
async def test_init_writes_documented_record_readback_and_undo(  # noqa: PLR0913, PLR0917
    tmp_path: Path,
    kind: str,
    bank_key: str,
    fmt: str,
    mn: int,
    name: str,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")  # `w`
        await pilot.pause()  # `w`: full backup + armed shared SessionGate
        assert isinstance(app.gate, SessionGate) and app.gate.armed
        mem.sent.clear()

        before = bridge.read_record(fmt, 0, mn).data
        original_sent = len(mem.sent)
        assert app._do_init(kind=kind, bank_key=bank_key, slot=0) is True

        writes = _writes(mem)
        init_writes = [w for w in writes if w.name == name]
        assert len(init_writes) == 1
        rec = init_writes[0]
        assert rec.fmt == fmt
        assert rec.mt == 0
        assert rec.mn == mn
        assert rec.checksum_ok

        # read-back: a bulk request for the same record follows the write
        sent = _sent(mem)[original_sent:]
        write_index = next(
            i for i, m in enumerate(sent) if m.kind == messages.KIND_BULK_DUMP
        )
        assert any(
            m.kind == messages.KIND_BULK_REQUEST for m in sent[write_index + 1 :]
        )

        # verified in the fake unit's store
        stored = dumps.parse_dump(mem.records[(fmt, 0, mn)])
        assert stored.name == name
        assert stored.data == rec.data

        # one-record safety backup BEFORE the write (not a full dump)
        assert app.backup is not None
        assert app.backup.manifest_path.is_file()
        assert "pre-init-" in app.backup.directory.name
        assert len(app.backup.entries) == 1

        # shared session + undo inverse
        assert isinstance(app.session, WriteSession)
        assert app.session.bridge is bridge
        assert app.session.gate is app.gate
        assert len(app.session.log) == 1
        assert app.session.log.last is not None
        assert app.session.log.last.action.startswith("init ")
        assert bytes(app.session.log.last.before.data) == bytes(before)
        assert bytes(app.session.log.last.after.data) == bytes(rec.data)

        status = str(app.query_one("#status").render()).lower()
        assert "init" in status
        assert "read-back verified" in status
        assert "undo" in status

        # `u`: undo is itself a gated read-back write restoring the old record
        mem.sent.clear()
        await pilot.press("u")
        await pilot.pause()
        undo_writes = _writes(mem)
        assert len(undo_writes) == 1
        assert undo_writes[0].data == before
        restored = dumps.parse_dump(mem.records[(fmt, 0, mn)])
        assert restored.data == before
        assert len(app.session.log) == 0


@pytest.mark.asyncio
async def test_N_key_initialises_focused_slot(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")  # `w`
        await pilot.pause()
        mem.sent.clear()
        # focus the first voice slot on the first bank
        app.current_bank_index = 0
        slot_table = app.query_one("#slot-table", DataTable)
        slot_table.focus()
        slot_table.move_cursor(row=0, column=0)
        await pilot.press("N")
        await pilot.pause()
        from vinsynlib.ui.confirm import ConfirmScreen

        assert isinstance(app.screen, ConfirmScreen)
        assert _writes(mem) == []  # nothing until the confirmation
        await pilot.press("y")
        await pilot.pause()
        assert app.session is not None
        assert len(app.session.log) == 1
        assert app.session.log.last.action == "init Int1 voices 000"
        assert dumps.parse_dump(mem.records[(dumps.FMT_VOICE, 0, 0)]).name == "Init Vce"


@pytest.mark.asyncio
async def test_init_backs_up_only_the_focused_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        assert app.gate is not None and app.gate.armed

        def boom(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("init must not take a full unit backup")

        monkeypatch.setattr(backup, "backup_all", boom)
        assert (
            app._do_init(kind="performance", bank_key="int1-performances", slot=3)
            is True
        )
        assert app.backup is not None
        assert len(app.backup.entries) == 1
        assert app.backup.entries[0].index == 3


@pytest.mark.asyncio
async def test_ctrl_n_warns_per_record_undo_and_names_the_bank_backup(
    tmp_path: Path,
) -> None:
    from tg500ed.app import _Bank, _Slot
    from vinsynlib.ui.confirm import ConfirmScreen

    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        app.banks = [
            _Bank(
                "Int1 performances",
                "performance",
                "int1-performances",
                [_Slot(name=f"slot{index}") for index in range(64)],
            )
        ]
        app.current_bank_index = 0
        await pilot.press("ctrl+n")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, ConfirmScreen)
        text = screen.prompt_text
        assert "not one step" in text
        assert "z restores one record" in text
        assert "Z undoes the whole session" in text
        assert "Bank backup:" in text
        line = next(
            entry for entry in text.splitlines() if entry.startswith("Bank backup:")
        )
        backup_dir = Path(line.split(": ", 1)[1])
        assert backup_dir.is_dir()
        assert backup_dir.parent.name == "safety"
        await pilot.press("n")
        await pilot.pause()
        # Cancelling removes the empty directory the confirmation named.
        assert not backup_dir.exists()


@pytest.mark.asyncio
async def test_init_bank_writes_every_slot_and_refreshes_the_browser(
    tmp_path: Path,
) -> None:
    from tg500ed.app import _Bank, _Slot

    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        view = _Bank(
            "Int1 performances",
            "performance",
            "int1-performances",
            [_Slot(name=f"slot{index}") for index in range(64)],
        )
        app.banks = [view]
        app.current_bank_index = 0
        app._populate_banks()
        app._populate_slots()
        profile_bank = banks.bank(banks.TG500, "int1-performances")
        mem.sent.clear()
        assert app._init_bank_write(profile_bank) is True
        writes = [r for r in _writes(mem) if r.fmt == dumps.FMT_PERF]
        assert len(writes) == 64
        expected = initial.initial_record("performance", mt=0, mn=0).name
        assert all(entry.name == expected for entry in view.slots)
        assert app.backup is not None
        assert len(app.backup.entries) == 64
        status = str(app.query_one("#status").render())
        assert "initialised 64/64" in status
        assert "read back and verified" in status
        assert "browser refreshed" in status
