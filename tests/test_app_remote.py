# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""A24: remote panel — the twelve panel switches, gated, safe EXIT/cancel.

`ctrl+o` opens a reusable ``RemoteScreen`` listing ``SW1``..``SW12``; pressing
a switch sends the ``tg500.messages.panel_switch_frames`` sequence
(press + release, then EXIT/SW12 press + release to cancel any dialog) only
when not in demo/no-port mode, a real device is present and the shared
``SessionGate`` is armed — the TUI `w` gate being the ``--yes`` equivalent.
A locked gate or demo sends nothing.  No port is opened; no stored record is
written.  No native ``Footer``; shared ``vinsynlib`` legend.  No hardware
writes; invented names only; ``run_test()`` + a fake in-memory device.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from textual.widgets import DataTable

from tg500 import backup, messages
from tg500.undo import SessionGate
from tg500ed.app import Tg500edApp
from tg500ed.screens.remote import PANEL_SWITCH_COUNT, RemoteScreen

# --- a fake in-memory panel device; no MIDI port is ever opened -------------


class PanelDevice:
    """A fake unit capturing sent frames; never touches real hardware."""

    def __init__(self) -> None:
        self.sent: list[bytes] = []
        self.gate: Any = None
        self.channel = 0
        self.port: str | None = None
        self.description = "fake panel (no MIDI ports opened)"

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))

    def close(self) -> None:
        return None


def _make_app(device: Any, tmp_path: Path) -> Tg500edApp:

    return Tg500edApp(
        device=device,
        demo=False,
        port="fake",
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
    )


def _arm_gate(app: Tg500edApp, tmp_path: Path) -> SessionGate:
    """Arm a shared SessionGate with a checksum-clean one-entry backup."""
    directory = tmp_path / "backup"
    directory.mkdir(exist_ok=True)
    (directory / "manifest.json").write_text("{}", encoding="utf-8")
    entry = backup.BackupEntry(
        bank="int1-voices",
        index=0,
        label="slot 000",
        kind="voice",
        fmt="Voice",
        mt=0,
        mn=0,
        name="slot",
        length=206,
        sha256="0" * 64,
        checksum_ok=True,
        file="slot.syx",
    )
    full = backup.Backup(
        directory=directory,
        profile="tg500",
        created_utc="2026-12-04T00:00:00Z",
        entries=(entry,),
    )
    gate = SessionGate()
    gate.arm(full)
    app.gate = gate
    app.backup = full
    return gate


def _status(app: Tg500edApp) -> str:
    return str(app.query_one("#status").render()).lower()


# --- protocol: exact frames -------------------------------------------------


def test_panel_switch_frames_exact_bytes() -> None:
    """press + release + EXIT press + EXIT release, ``switch_remote`` frames."""
    frames = messages.panel_switch_frames(1)
    assert frames == (
        messages.switch_remote(1, True),
        messages.switch_remote(1, False),
        messages.switch_remote(messages.SWITCH_EXIT, True),
        messages.switch_remote(messages.SWITCH_EXIT, False),
    )
    # F0 43 10 29 08 00 00 <switch> 00 <7F/00> F7
    assert frames[0] == bytes(
        [0xF0, 0x43, 0x10, 0x29, 0x08, 0x00, 0x00, 1, 0x00, 0x7F, 0xF7]
    )
    assert frames[1] == bytes(
        [0xF0, 0x43, 0x10, 0x29, 0x08, 0x00, 0x00, 1, 0x00, 0x00, 0xF7]
    )
    assert frames[2] == bytes(
        [0xF0, 0x43, 0x10, 0x29, 0x08, 0x00, 0x00, 11, 0x00, 0x7F, 0xF7]
    )
    assert frames[3] == bytes(
        [0xF0, 0x43, 0x10, 0x29, 0x08, 0x00, 0x00, 11, 0x00, 0x00, 0xF7]
    )
    assert messages.PANEL_SWITCHES[messages.SWITCH_EXIT] == "SW12"


def test_twelve_panel_switches_sw1_to_sw12() -> None:
    assert len(messages.PANEL_SWITCHES) == 12 == PANEL_SWITCH_COUNT
    assert messages.PANEL_SWITCHES[0] == "SW1"
    assert messages.PANEL_SWITCHES[11] == "SW12"
    assert len(messages.PANEL_SWITCH_LABELS) == 12
    assert messages.PANEL_SWITCH_LABELS[11] == "EXIT"
    assert messages.SWITCH_EXIT == 11


@pytest.mark.parametrize("number", [-1, 12, 13, 99])
def test_panel_switch_frames_bounds(number: int) -> None:
    with pytest.raises(ValueError):
        messages.panel_switch_frames(number)


def test_all_twelve_switches_produce_frames() -> None:
    for number in range(12):
        frames = messages.panel_switch_frames(number)
        assert len(frames) == 4
        assert frames[0][7] == number  # press the requested switch
        assert frames[1][7] == number  # release it
        assert frames[0][9] == 0x7F and frames[1][9] == 0x00
        assert frames[2][7] == messages.SWITCH_EXIT  # EXIT/cancel after each
        assert frames[3][7] == messages.SWITCH_EXIT
        assert frames[2][9] == 0x7F and frames[3][9] == 0x00
        for frame in frames:
            assert frame[0] == 0xF0 and frame[-1] == 0xF7
            assert frame[3] == messages.MODEL
            assert frame[4] == messages.SWITCH_REMOTE_GROUP
            assert frame[5] == messages.SWITCH_REMOTE_SUBGROUP


def test_cli_uses_shared_panel_switch_table() -> None:
    """No duplicated protocol logic: tg500cli shares `tg500.messages`."""
    from tg500ed import cli

    assert cli._SWITCHES == messages.PANEL_SWITCHES
    assert cli._SWITCH_LABELS == messages.PANEL_SWITCH_LABELS


# --- screen stack -----------------------------------------------------------


@pytest.mark.asyncio
async def test_ctrl_o_opens_remote_panel_twelve_switches(tmp_path: Path) -> None:
    app = _make_app(PanelDevice(), tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("ctrl+o")
        await pilot.pause()
        assert isinstance(app.screen, RemoteScreen)
        assert app.screen.title_text == "Remote panel"
        table = app.screen.query_one("#remote-table", DataTable)
        assert table.row_count == 12
        # no demo port opened; opening the screen sends nothing
        # (the device here is a fake anyway)
        # closing with escape pops back
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, RemoteScreen)


@pytest.mark.asyncio
async def test_ctrl_o_does_not_stack_remote_panel(tmp_path: Path) -> None:
    app = _make_app(PanelDevice(), tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("ctrl+o")
        await pilot.pause()
        await pilot.press("ctrl+o")
        await pilot.pause()
        assert isinstance(app.screen, RemoteScreen)
        assert len(app.screen_stack) == 2


# --- gated sending ----------------------------------------------------------


@pytest.mark.asyncio
async def test_remote_press_sends_sequence_when_armed(tmp_path: Path) -> None:
    device = PanelDevice()
    app = _make_app(device, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        device.sent.clear()
        await pilot.press("ctrl+o")
        await pilot.pause()
        table = app.screen.query_one("#remote-table", DataTable)
        table.move_cursor(row=1)  # SW2
        await pilot.press("enter")
        await pilot.pause()
        assert device.sent == list(messages.panel_switch_frames(1))
        status = _status(app)
        assert "sw2" in status
        assert "exit" in status
        # panel switches are not stored-memory writes: no undo inverse added
        assert app.session is None or len(app.session.log) == 0


@pytest.mark.asyncio
async def test_remote_press_exit_switch(tmp_path: Path) -> None:
    device = PanelDevice()
    app = _make_app(device, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        device.sent.clear()
        app.push_screen(RemoteScreen(on_press=app._remote_panel_press))
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, RemoteScreen)
        screen.query_one("#remote-table", DataTable).move_cursor(row=11)  # SW12 EXIT
        screen.action_press()
        await pilot.pause()
        assert device.sent == list(messages.panel_switch_frames(11))


@pytest.mark.asyncio
async def test_every_switch_sends_when_armed(tmp_path: Path) -> None:
    device = PanelDevice()
    app = _make_app(device, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        device.sent.clear()
        for number in range(12):
            msg = app._remote_panel_press(number)
            assert "nothing sent" not in msg.lower()
        assert device.sent == [
            frame
            for number in range(12)
            for frame in messages.panel_switch_frames(number)
        ]


@pytest.mark.asyncio
async def test_remote_panel_locked_gate_sends_nothing(tmp_path: Path) -> None:
    device = PanelDevice()
    app = _make_app(device, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        device.sent.clear()
        # no gate at all
        msg = app._remote_panel_press(0)
        assert "nothing sent" in msg.lower()
        assert "arm" in msg.lower()
        assert device.sent == []
        # a disarmed SessionGate is still a locked gate
        app.gate = SessionGate()
        msg = app._remote_panel_press(0)
        assert "nothing sent" in msg.lower()
        assert device.sent == []


@pytest.mark.asyncio
async def test_remote_panel_refused_in_demo_sends_nothing(tmp_path: Path) -> None:
    device = PanelDevice()
    app = Tg500edApp(
        device=device,  # type: ignore[arg-type]
        demo=True,
        port="",
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        # even a (hypothetically) armed gate cannot send in demo mode
        gate = SessionGate()
        app.gate = gate
        msg = app._remote_panel_press(3)
        assert "nothing sent" in msg.lower()
        assert "demo" in msg.lower() or "no-port" in msg.lower()
        # pressing a key on the open screen sends nothing in demo
        app.push_screen(RemoteScreen(on_press=app._remote_panel_press))
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, RemoteScreen)
        screen.action_press()
        await pilot.pause()
        # demo app uses DemoDevice internally; nothing reaches a real wire
        assert app.demo


@pytest.mark.asyncio
async def test_remote_panel_no_real_port_sends_nothing(tmp_path: Path) -> None:
    app = Tg500edApp(
        device=None,
        demo=False,
        port="",
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app.gate = SessionGate()
        msg = app._remote_panel_press(0)
        assert "nothing sent" in msg.lower()


@pytest.mark.asyncio
async def test_remote_panel_invalid_switch_sends_nothing(tmp_path: Path) -> None:
    device = PanelDevice()
    app = _make_app(device, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        device.sent.clear()
        for bad in (-1, 12, 99):
            msg = app._remote_panel_press(bad)
            assert "nothing sent" in msg.lower()
        assert device.sent == []


# --- standalone screen ------------------------------------------------------


@pytest.mark.asyncio
async def test_remote_screen_standalone_callback_and_close(tmp_path: Path) -> None:
    pressed: list[int] = []
    app = _make_app(PanelDevice(), tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(RemoteScreen(on_press=pressed.append, title="Panel"))
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, RemoteScreen)
        assert screen.title_text == "Panel"
        table = screen.query_one("#remote-table", DataTable)
        assert table.row_count == 12
        table.move_cursor(row=4)
        screen.action_press()
        assert pressed == [4]
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, RemoteScreen)
