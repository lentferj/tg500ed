from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from textual.widgets import Static

sys.path.insert(0, str(Path(__file__).parent))
from test_app_import_write import _make_app, _memory_bridge, _raw_file, _writes

from tg500 import banks, dumps, importplan, messages
from tg500ed.screens.import_fence import ImportFenceScreen
from tg500ed.screens.import_plan import ImportPlanScreen
from tg500ed.screens.import_single import ImportSingleScreen


async def _wait_for_screen(app: Any, screen_type: type) -> Any:
    for _ in range(500):
        if isinstance(app.screen, screen_type):
            return app.screen
        await asyncio.sleep(0.01)
    return app.screen


async def _accept_prefilled_mapping(app: Any, pilot: Any) -> ImportSingleScreen:
    """Wait for the pre-filled mapping screen and accept it (``ctrl+s``)."""
    mapping = await _wait_for_screen(app, ImportSingleScreen)
    assert isinstance(mapping, ImportSingleScreen)
    await pilot.pause()
    app.action_arm_write()
    await pilot.press("ctrl+s")  # accept the pre-filled mapping
    return mapping


def _fence_lines(screen: ImportFenceScreen) -> list[str]:
    return [
        str(widget.content)
        for widget in screen.query(".import-fence-line")
        if isinstance(widget, Static)
    ]


def _dump_frames(frames: list[bytes]) -> list[bytes]:
    out: list[bytes] = []
    for frame in frames:
        try:
            kind = messages.parse(frame).kind
        except Exception:
            continue
        if kind == messages.KIND_BULK_DUMP:
            out.append(frame)
    return out


def _voice_bytes(name: str, marker: int = 0) -> bytes:
    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[0] = marker % 256
    return bytes(data)


@pytest.mark.asyncio
async def test_plan_to_fence_to_write_sends_nothing_before_the_fence(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Alpha", "Beta"))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        await pilot.press("enter")  # Whole bank
        await pilot.pause()
        await pilot.press("enter")  # first target bank
        await _accept_prefilled_mapping(app, pilot)
        plan_screen = await _wait_for_screen(app, ImportPlanScreen)
        assert isinstance(plan_screen, ImportPlanScreen)
        # The reviewed plan names the flow and shows current/state.
        assert plan_screen._title == "Import plan — Int1 voices"
        assert plan_screen.review_counts is not None
        assert plan_screen.review_counts.overwrites == 2

        app.action_arm_write()
        mem.sent.clear()
        await pilot.press("ctrl+s")
        fence = await _wait_for_screen(app, ImportFenceScreen)
        assert isinstance(fence, ImportFenceScreen)
        # No bulk dump before the fence fires.  (The plan's BulkPr check
        # on ctrl+s sends one setup *request*; it is not a dump.)
        assert _writes(mem) == []
        assert _dump_frames(mem.sent) == []
        sent_at_fence = list(mem.sent)
        assert fence._title == "Write to Int1 voices"
        assert _fence_lines(fence) == [
            'Int1 voices 00: "Orig000" -> "Alpha"',
            'Int1 voices 01: "Orig001" -> "Beta"',
        ]
        assert list(fence._named) == [True, True]
        summary = str(fence.query_one("#import-fence-summary", Static).content)
        assert summary.startswith(
            "2 record(s) will change. "
            "2 destination(s) hold a named program that will be replaced."
        )

        # Firing before arming refuses and still sends nothing.
        await pilot.press("w")
        await pilot.pause()
        assert isinstance(app.screen, ImportFenceScreen)
        assert list(mem.sent) == sent_at_fence
        # Arming alone also sends nothing.
        await pilot.press("a")
        await pilot.pause()
        assert fence.armed
        assert list(mem.sent) == sent_at_fence
        assert _writes(mem) == []

        await pilot.press("w")
        for _ in range(300):
            names = [w.name for w in _writes(mem) if w.name in ("Alpha", "Beta")]
            if names == ["Alpha", "Beta"]:
                break
            await asyncio.sleep(0.01)
        assert [w.name for w in _writes(mem) if w.name in ("Alpha", "Beta")] == [
            "Alpha",
            "Beta",
        ]


@pytest.mark.asyncio
async def test_cancelling_the_fence_reshows_the_same_plan(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Alpha", "Beta"))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        await pilot.press("enter")  # Whole bank
        await pilot.pause()
        await pilot.press("enter")  # first target bank
        await _accept_prefilled_mapping(app, pilot)
        plan_screen = await _wait_for_screen(app, ImportPlanScreen)
        assert isinstance(plan_screen, ImportPlanScreen)
        original_plan = plan_screen.plan

        app.action_arm_write()
        mem.sent.clear()
        await pilot.press("ctrl+s")
        fence = await _wait_for_screen(app, ImportFenceScreen)
        assert isinstance(fence, ImportFenceScreen)
        sent_at_fence = list(mem.sent)

        await pilot.press("escape")
        reshown = await _wait_for_screen(app, ImportPlanScreen)
        assert isinstance(reshown, ImportPlanScreen)
        assert reshown.plan is original_plan
        # Nothing was written: no dump in the whole run, and none after
        # the fence either (the reshown plan's BulkPr read is a request).
        assert _writes(mem) == []
        assert _dump_frames(mem.sent) == []
        assert _dump_frames(list(mem.sent)[len(sent_at_fence) :]) == []


@pytest.mark.asyncio
async def test_a_64_step_plan_builds_64_fence_lines_and_marks_named(
    tmp_path: Path,
) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    records: dict[int, bytes] = {}
    for slot in range(48):
        name = f"Kept{slot:03d}" if slot < 32 else "INIT VCE"
        records[slot] = _voice_bytes(name, marker=slot + 1)
    destination = importplan.Destination.from_profile(
        banks.TG500, {"int2-voices": records}
    )
    steps = tuple(
        importplan.Step(
            kind=dumps.VOICE,
            target=importplan.Target("int2-voices", slot),
            data=_voice_bytes(f"New{slot:03d}", marker=200 - slot),
            source_bank="voice2",
            source_number=slot,
            source_name=f"New{slot:03d}",
            root=True,
        )
        for slot in range(64)
    )
    plan = importplan.ImportPlan(steps=steps)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._plan_destination = destination
        app._import_destination = destination
        app._pending_sample_plan = SimpleNamespace(samples=[object()], keymaps=[])
        app._import_plan_selected(plan)
        fence = await _wait_for_screen(app, ImportFenceScreen)
        assert isinstance(fence, ImportFenceScreen)
        await pilot.pause()

        lines = _fence_lines(fence)
        assert len(lines) == 64
        assert len(fence._lines) == 64
        assert list(fence._named) == [True] * 32 + [False] * 32
        assert lines[0] == 'Int2 voices 00: "Kept000" -> "New000"'
        assert lines[5] == 'Int2 voices 05: "Kept005" -> "New005"'
        assert lines[32] == 'Int2 voices 32: "INIT VCE" -> "New032"'
        assert lines[63] == 'Int2 voices 63: "unknown" -> "New063"'
        assert fence._title == "Write to Int2 voices"
        summary = str(fence.query_one("#import-fence-summary", Static).content)
        assert summary.startswith(
            "64 record(s) will change. "
            "32 destination(s) hold a named program that will be replaced."
        )
        # One extra sentence points at the pending sample work.
        assert "sample" in summary.lower()
        named_widgets = [
            widget
            for widget in fence.query(".import-fence-line")
            if isinstance(widget, Static) and widget.has_class("named")
        ]
        assert len(named_widgets) == 32
