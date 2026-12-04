from __future__ import annotations

import pytest
from textual.widgets import Static

from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice


@pytest.mark.asyncio
async def test_import_write_demo_refuses(tmp_path) -> None:
    data = bytearray(206)
    from tg500 import dumps as d

    data[d.NAME_SLICE] = d.encode_name("Gamma")
    path = tmp_path / "rec.bin"
    path.write_bytes(bytes(data))
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        assert app._import_write() is False
        assert "demo mode" in str(app.query_one("#status", Static).content).lower()


def test_import_screen_target_mapping() -> None:
    from tg500ed.screens.library_import import LibraryImportScreen

    screen = LibraryImportScreen(records=[], bank="int1-voices", slot=3)
    # empty records -> fallback
    assert screen.target_mapping("int1-voices", 3) == ["import"]
    rec = type("R", (), {"name": "Alpha", "rating": 0, "data": b""})()
    screen2 = LibraryImportScreen(records=[rec], bank="int1-voices", slot=3)
    assert screen2.target_mapping("int1-voices", 3) == ["Alpha -> int1-voices 003"]
