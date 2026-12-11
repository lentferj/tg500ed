"""Gated parameter editing in the reusable editor screen.

Every test uses a fake bridge and invented names; no MIDI port is opened.
The fake records every write and verifies read-back like the real bridge.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tg500 import banks, dumps, messages, model, params
from tg500.bridge import ReadBackMismatch
from tg500ed import app as app_module
from tg500ed.screens.effects import EffectsScreen


def _size(fmt: str) -> int:
    return int(dumps.FORMATS[fmt][1] or 0) or 288


def _record(fmt: str, mt: int, mn: int, name: str = "Invented") -> dumps.Record:
    data = bytearray(_size(fmt))
    if fmt != dumps.FMT_SETUP:
        data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))


class FakeDevice:
    """In-memory unit: reads, gated writes and byte-exact read-back."""

    def __init__(
        self,
        profile: banks.Profile,
        transport: Any = None,
        *,
        device_number: int = 15,
    ) -> None:
        self.profile = profile
        self.transport = transport
        self.device_number = device_number
        self.channel = 0
        self.gate: Any = None
        self.records: dict[tuple[str, int, int], bytes] = {}
        self.writes: list[dumps.Record] = []
        self.reads: list[tuple[str, int, int]] = []

    def _stored(self, fmt: str, mt: int, mn: int) -> bytes:
        key = (fmt, mt, mn)
        if key not in self.records:
            data = bytearray(_size(fmt))
            if fmt != dumps.FMT_SETUP:
                data[dumps.NAME_SLICE] = dumps.encode_name(f"Slot{mn:03d}")
            self.records[key] = bytes(data)
        return self.records[key]

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        self.reads.append((fmt, mt, mn))
        return dumps.parse_dump(
            messages.bulk_dump(0, fmt, mt, mn, self._stored(fmt, mt, mn))
        )

    def read_edit_buffer(self, fmt: str, mt: int = 127, mn: int = 0) -> dumps.Record:
        return self.read_record(fmt, mt, mn)

    def send(self, frame: bytes) -> None:
        pass

    def write_record(self, record: dumps.Record) -> None:
        self.writes.append(record)
        self.records[(record.fmt, record.mt, record.mn)] = record.data

    def read_back(self, record: dumps.Record) -> dumps.Record:
        stored = self.records.get((record.fmt, record.mt, record.mn))
        if stored != record.data:
            raise ReadBackMismatch("read-back data differs", record, record)
        return record


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> app_module.Tg500edApp:
    monkeypatch.setattr(app_module, "Bridge", FakeDevice)
    monkeypatch.setattr(app_module, "RtMidiTransport", lambda _port: object())
    monkeypatch.setattr(app_module, "cache_bank_names", lambda _banks: None)
    return app_module.Tg500edApp(
        port="fakeport",
        demo=False,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )


async def _wait_device(app: app_module.Tg500edApp, pilot: Any) -> FakeDevice:
    for _ in range(100):
        if isinstance(app.device, FakeDevice):
            return app.device
        await pilot.pause()
    raise AssertionError("app never connected its fake device")


async def _open_voice(app: app_module.Tg500edApp, pilot: Any, index: int = 0) -> Any:
    bank = banks.bank(app.profile_obj, "int1-voices")
    screen = app._editor_screen_for(bank, index)
    app.push_screen(screen)
    await pilot.pause()
    return screen


@pytest.mark.asyncio
async def test_voice_page_has_a_write_target(app: app_module.Tg500edApp) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        await _wait_device(app, pilot)
        screen = await _open_voice(app, pilot)
        assert screen.target is not None
        fmt, _mt, mn = screen.target
        assert fmt == dumps.FMT_VOICE
        assert mn == 0
        assert screen._baseline is not None


@pytest.mark.asyncio
async def test_bump_then_enter_writes_the_record_with_read_back(
    app: app_module.Tg500edApp,
) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        device = await _wait_device(app, pilot)
        app.action_arm_write()
        assert app.gate is not None and app.gate.armed
        screen = await _open_voice(app, pilot)
        binding = screen.screen_data.bindings_list[0]
        before = int(binding.get(screen._edited))

        await pilot.press("plus")
        await pilot.pause()
        assert screen._dirty
        assert int(binding.get(screen._edited)) == min(
            model.scheme_range(binding.encoding, binding.param.bits)[1], before + 1
        )

        await pilot.press("enter")
        await pilot.pause()
        assert len(device.writes) == 1
        written = device.writes[0]
        assert (written.fmt, written.mt, written.mn) == screen.target
        assert not screen._dirty
        status = str(screen.query_one("#editor-status").render())
        assert "read-back verified" in status
        assert "mt=" in status


@pytest.mark.asyncio
async def test_bump_at_the_documented_maximum_stays_at_maximum(
    app: app_module.Tg500edApp,
) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        await _wait_device(app, pilot)
        bank = banks.bank(app.profile_obj, "int1-voices")
        screen = app._editor_screen_for(bank, 0, page="effect")
        app.push_screen(screen)
        await pilot.pause()
        binding = screen.screen_data.bindings_list[0]
        assert binding.key == "effect_mode"
        assert binding.documented_range() == (0, 2)
        binding.set(screen._edited, 2)

        await pilot.press("plus")
        await pilot.pause()

        assert int(binding.get(screen._edited)) == 2
        assert screen._dirty
        status = str(screen.query_one("#editor-status").render())
        assert "effect mode = 2" in status


@pytest.mark.asyncio
async def test_commit_refuses_without_an_armed_gate(app: app_module.Tg500edApp) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        device = await _wait_device(app, pilot)
        screen = await _open_voice(app, pilot)
        await pilot.press("plus")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert device.writes == []
        status = str(screen.query_one("#editor-status").render())
        assert "not armed" in status


@pytest.mark.asyncio
async def test_undo_restores_the_baseline_and_reads_back(
    app: app_module.Tg500edApp,
) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        device = await _wait_device(app, pilot)
        app.action_arm_write()
        screen = await _open_voice(app, pilot)
        baseline = bytes(screen._baseline or b"")

        await pilot.press("plus")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert len(device.writes) == 1

        await pilot.press("u")
        await pilot.pause()
        assert len(device.writes) == 2
        fmt, mt, mn = screen.target
        assert device.records[(fmt, mt, mn)] == baseline
        assert bytes(screen._edited or b"") == baseline
        status = str(screen.query_one("#editor-status").render())
        assert "restored the previous record" in status


@pytest.mark.asyncio
async def test_revert_drops_unsaved_edits(app: app_module.Tg500edApp) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        await _wait_device(app, pilot)
        screen = await _open_voice(app, pilot)
        baseline = bytes(screen._baseline or b"")
        await pilot.press("plus")
        await pilot.pause()
        assert screen._dirty
        await pilot.press("r")
        await pilot.pause()
        assert not screen._dirty
        assert bytes(screen._edited or b"") == baseline


@pytest.mark.asyncio
async def test_effects_page_stays_a_viewer(app: app_module.Tg500edApp) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        await _wait_device(app, pilot)
        bank = banks.bank(app.profile_obj, "int1-voices")
        screen = app._editor_screen_for(bank, 0, page="fx")
        app.push_screen(screen)
        await pilot.pause()
        assert screen.target is None
        await pilot.press("plus")
        await pilot.pause()
        status = str(screen.query_one("#editor-status").render())
        assert "read-only" in status


@pytest.mark.parametrize(
    ("bank_key", "page"),
    [
        ("int1-performances", None),
        ("multi", 1),
        ("int1-drum", 36),
        ("setup", None),
    ],
)
@pytest.mark.asyncio
async def test_every_record_family_page_is_editable(
    app: app_module.Tg500edApp, bank_key: str, page: Any
) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        await _wait_device(app, pilot)
        bank = banks.bank(app.profile_obj, bank_key)
        screen = app._editor_screen_for(bank, 0, page=page)
        app.push_screen(screen)
        await pilot.pause()
        assert screen.target is not None, bank_key
        assert screen.screen_data.bindings_list, bank_key
        assert screen._edited is not None, bank_key
        assert screen._baseline is not None, bank_key


@pytest.mark.asyncio
async def test_multi_page_commits_the_multi_record(app: app_module.Tg500edApp) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        device = await _wait_device(app, pilot)
        app.action_arm_write()
        bank = banks.bank(app.profile_obj, "multi")
        screen = app._editor_screen_for(bank, 0, page=1)
        app.push_screen(screen)
        await pilot.pause()
        assert screen.target is not None
        fmt, _mt, _mn = screen.target
        assert fmt == dumps.FMT_MULTI
        await pilot.press("plus")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert len(device.writes) == 1
        assert device.writes[0].fmt == dumps.FMT_MULTI
        assert "read-back verified" in str(screen.query_one("#editor-status").render())


@pytest.mark.asyncio
async def test_voice_pages_are_scoped_to_the_manual_page(
    app: app_module.Tg500edApp,
) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        await _wait_device(app, pilot)
        bank = banks.bank(app.profile_obj, "int1-voices")
        screen = app._editor_screen_for(bank, 0, page="osc")
        assert "all voice parameters" not in screen.title_text
        names = [binding.param.name for binding in screen.screen_data.bindings_list]
        assert len(names) == 9
        assert "wave number" in names
        assert "cutoff frequency" not in names


def _effects_map(tmp_path: Path) -> Path:
    payload = {
        "version": 1,
        "slots_per_effect": 12,
        "types": {
            "1": {
                "name": "Hall",
                "parameters": {
                    "1": {
                        "name": "Reverb time",
                        "slots": [3],
                        "raw_min": 30,
                        "raw_max": 3000,
                    }
                },
            }
        },
    }
    path = tmp_path / "effects.json"
    path.write_text(__import__("json").dumps(payload), encoding="utf-8")
    return path


@pytest.mark.asyncio
async def test_effects_page_edits_a_measured_parameter(
    app: app_module.Tg500edApp, tmp_path: Path
) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        device = await _wait_device(app, pilot)
        app.action_arm_write()
        table = model.bind_table(params.VOICE)
        data = bytearray(_size(dumps.FMT_VOICE))
        data = bytearray(table.set(data, "effect1_type", 1))
        # Put the measured slot at the map's low edge so +1 is observable.
        data[14] = 0
        data[15] = 30
        screen_data = EffectsScreen(
            data=bytes(data), kind="voice", map_path=_effects_map(tmp_path)
        )
        assert screen_data.rows()[0].startswith("FX1 ")
        bank = banks.bank(app.profile_obj, "int1-voices")
        screen = app._editor_screen_for(bank, 0, screen=screen_data)
        app.push_screen(screen)
        await pilot.pause()
        assert screen.target is not None
        assert "all voice parameters" not in screen.title_text
        field = screen.screen_data.bindings_list[0]
        before = int(field.get(screen._edited))
        await pilot.press("plus")
        await pilot.pause()
        assert int(field.get(screen._edited)) == before + 1
        await pilot.press("enter")
        await pilot.pause()
        assert len(device.writes) == 1
        written = device.writes[0]
        assert written.data != bytes(data)
        assert "read-back verified" in str(screen.query_one("#editor-status").render())


@pytest.mark.asyncio
async def test_name_is_editable_and_saved_with_the_record(
    app: app_module.Tg500edApp,
) -> None:
    from vinsynlib.ui.prompt import PromptScreen

    async with app.run_test() as pilot:
        await pilot.pause()
        device = await _wait_device(app, pilot)
        app.action_arm_write()
        screen = await _open_voice(app, pilot)
        original = screen.current_name
        await pilot.press("n")
        await pilot.pause()
        assert isinstance(app.screen, PromptScreen)
        prompt_input = app.screen.query_one("Input")
        prompt_input.value = "NEWNAME"  # type: ignore[attr-defined]
        await pilot.press("enter")
        await pilot.pause()
        assert screen._dirty
        assert screen.current_name == "NEWNAME"

        await pilot.press("enter")
        await pilot.pause()
        written = device.writes[-1]
        assert dumps.decode_name(bytes(written.data[dumps.NAME_SLICE])) == "NEWNAME"
        assert "read-back verified" in str(screen.query_one("#editor-status").render())

        await pilot.press("u")
        await pilot.pause()
        assert screen.current_name == original


@pytest.mark.asyncio
async def test_undo_different_record_leaves_editor_unchanged(
    app: app_module.Tg500edApp,
) -> None:
    """Undo of a write to a different slot does not modify this editor's buffer."""
    async with app.run_test() as pilot:
        await pilot.pause()
        device = await _wait_device(app, pilot)
        app.action_arm_write()

        # Open editor for voice slot 1
        bank = banks.bank(app.profile_obj, "int1-voices")
        screen1 = app._editor_screen_for(bank, 1)
        app.push_screen(screen1)
        await pilot.pause()
        assert screen1.target is not None
        _fmt1, _mt1, mn1 = screen1.target
        assert mn1 == 1

        # Capture initial state of editor 1
        baseline1 = bytes(screen1._baseline or b"")
        edited1_before = bytes(screen1._edited or b"")
        dirty1_before = screen1._dirty

        # Write to voice slot 0 (different record)
        screen0 = app._editor_screen_for(bank, 0)
        app.push_screen(screen0)
        await pilot.pause()
        await pilot.press("plus")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert len(device.writes) == 1
        assert device.writes[0].mn == 0

        # Go back to editor for slot 1
        app.pop_screen()
        await pilot.pause()

        # Now undo - this should undo the write to slot 0, but editor 1 unchanged
        await pilot.press("u")
        await pilot.pause()

        # Verify editor 1's buffer, baseline, and dirty flag are unchanged
        assert bytes(screen1._edited or b"") == edited1_before
        assert bytes(screen1._baseline or b"") == baseline1
        assert screen1._dirty == dirty1_before
        status = str(screen1.query_one("#editor-status").render())
        assert "different record" in status
        assert "this editor is unchanged" in status


@pytest.mark.asyncio
async def test_enter_after_undo_different_record_writes_current_editors_data(
    app: app_module.Tg500edApp,
) -> None:
    """After undo of a different record, enter still writes this editor's data."""
    async with app.run_test() as pilot:
        await pilot.pause()
        device = await _wait_device(app, pilot)
        app.action_arm_write()

        # Open editor for voice slot 1
        bank = banks.bank(app.profile_obj, "int1-voices")
        screen1 = app._editor_screen_for(bank, 1)
        app.push_screen(screen1)
        await pilot.pause()

        # Modify editor 1's buffer
        binding1 = screen1.screen_data.bindings_list[0]
        before_val = int(binding1.get(screen1._edited))
        await pilot.press("plus")
        await pilot.pause()
        after_val = int(binding1.get(screen1._edited))
        assert after_val == before_val + 1
        assert screen1._dirty

        # Write to voice slot 0 (different record)
        screen0 = app._editor_screen_for(bank, 0)
        app.push_screen(screen0)
        await pilot.pause()
        await pilot.press("plus")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert len(device.writes) == 1
        assert device.writes[0].mn == 0

        # Go back to editor for slot 1
        app.pop_screen()
        await pilot.pause()

        # Undo the write to slot 0
        await pilot.press("u")
        await pilot.pause()

        # Now commit editor 1's changes - should write slot 1's data, not slot 0's
        await pilot.press("enter")
        await pilot.pause()
        assert len(device.writes) == 3  # write slot 0, undo (inverse), write slot 1
        written = device.writes[-1]
        assert written.mn == 1
        # The value should be editor 1's modified value
        assert int(binding1.get(written.data)) == after_val
