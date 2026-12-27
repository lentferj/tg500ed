"""Left and right choose the first or second voice even on a narrow table."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import DataTable

from tg500 import dumps, syxdb
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from vinsynlib.ui.dedupe import DedupeScreen
from vinsynlib.ui.detail import RecordDetailScreen


def _voice(name: str, level: int) -> bytes:
    data = bytearray(DemoDevice().voice)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[119:122] = bytes((0, 0, 10))
    data[117] = level
    return bytes(data)


@pytest.mark.asyncio
@pytest.mark.parametrize("width", [120, 40])
@pytest.mark.parametrize("entry", ["browser", "library"])
async def test_arrows_switch_side_when_the_table_can_scroll(
    tmp_path: Path, width: int, entry: str
) -> None:
    library_path = tmp_path / "similar.db"
    with syxdb.SyxLibrary(str(library_path)) as library:
        library.insert_record(_voice("Alpha", 127), kind="voice")
        library.insert_record(_voice("Beta", 105), kind="voice")
    app = Tg500edApp(demo=True, library_path=str(library_path))
    async with app.run_test(size=(width, 40)) as pilot:
        if entry == "library":
            await pilot.press("L")
            await pilot.pause()
        parent = app.screen
        await pilot.press("D", "s")
        await app.workers.wait_for_complete()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, DedupeScreen)
        assert screen._side == "a"
        await pilot.press("right")
        await pilot.pause()
        assert screen._side == "b"
        table = screen.query_one("#dedupe-table", DataTable)
        assert table.scroll_x == 0
        await pilot.press("left")
        await pilot.pause()
        assert screen._side == "a"
        await pilot.press("tab")
        await pilot.pause()
        assert screen._side == "b"
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, RecordDetailScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is screen
        await pilot.press("escape", "escape")
        await pilot.pause()
        assert app.screen is parent
        if entry == "library":
            assert parent.library.count() == 2
            assert len(parent.current_rows()) == 2
