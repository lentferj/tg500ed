from __future__ import annotations

from pathlib import Path

import pytest

from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from vinsynlib.ui.library import LibraryScreen


def _make_app(tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=DemoDevice(),
        demo=True,
        library_path=str(tmp_path / "library.db"),
    )


@pytest.mark.asyncio
async def test_library_binding_opens_library(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("L")
        await pilot.pause()
        assert isinstance(app.screen, LibraryScreen)
        assert str(app.screen._library.path) == str(tmp_path / "library.db")


@pytest.mark.asyncio
async def test_library_has_import_and_capture_sources(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        assert getattr(screen, "_import_source", None) is not None
        assert getattr(screen, "_capture_source", None) is not None


@pytest.mark.asyncio
async def test_library_search_prompt_is_visible_and_accepts_input(
    tmp_path: Path,
) -> None:
    from textual.widgets import Input, Label

    from vinsynlib.ui.prompt import PromptScreen

    app = _make_app(tmp_path)
    async with app.run_test(size=(100, 30)) as pilot:
        app._open_library()
        await pilot.pause()
        library = app.screen
        await pilot.press("/")
        await pilot.pause()
        assert isinstance(app.screen, PromptScreen)
        label = app.screen.query_one(Label)
        field = app.screen.query_one(Input)
        assert label.region.y > 0
        assert label.region.bottom == field.region.y
        assert label.region.width == field.region.width
        assert label.styles.background.a == 1
        assert field.has_focus
        await pilot.press("p", "i", "a", "n", "o", "enter")
        await pilot.pause()
        assert app.screen is library
        assert library._search == "piano"


@pytest.mark.asyncio
async def test_library_import_key_opens_file_picker(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        await pilot.press("I")
        await pilot.pause()
        from tg500ed.screens.file_picker import FilePickerScreen

        assert isinstance(app.screen, FilePickerScreen)


@pytest.mark.asyncio
async def test_library_import_picker_choice_reaches_start_ingest(
    tmp_path: Path,
) -> None:
    data = bytearray(206)
    from tg500 import dumps

    data[dumps.NAME_SLICE] = dumps.encode_name("Gamma")
    path = tmp_path / "rec.bin"
    path.write_bytes(bytes(data))
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        ingested: list[str] = []
        screen.start_ingest = ingested.append  # type: ignore[method-assign]
        app._library_import_folder = str(tmp_path)
        await pilot.press("I")
        await pilot.pause()
        from tg500ed.screens.file_picker import FilePickerScreen

        assert isinstance(app.screen, FilePickerScreen)
        # The library picker may answer with a whole folder (ctrl+d) and
        # says it imports into the library, not the device.
        assert app.screen.allow_directories is True
        assert "library" in app.screen._title.lower()
        await pilot.press("down")  # `..` -> `rec.bin`
        await pilot.press("enter")
        await pilot.pause()
        # The chosen path goes to the background ingest, unopened here;
        # provenance is written by the ingest service, not by a staging
        # read on this thread.
        assert ingested == [str(path)]
        assert app._library_import_folder == str(tmp_path)


@pytest.mark.asyncio
async def test_library_screen_gets_ui_state_and_digest_note(tmp_path: Path) -> None:
    from tg500ed.syxdblib import row_note

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        assert screen._ui_state_path == app._config_path
        assert screen._ui_state_settings is not None
        assert screen._row_note is row_note


@pytest.mark.asyncio
async def test_demo_library_default_is_memory_only(tmp_path: Path) -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        assert isinstance(app.screen, LibraryScreen)
        assert app.screen._library.path == ":memory:"


@pytest.mark.asyncio
async def test_capture_source_uses_the_visible_slot(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        from vinsynlib.ui.library import LibraryScreen

        assert isinstance(app.screen, LibraryScreen)
        source = app.screen._capture_source  # type: ignore[attr-defined]
        assert source is not None
        app.query_one("#slot-table").move_cursor(row=2)  # type: ignore[attr-defined]
        await pilot.pause()
        items = source.items()
        assert len(items) == 1
        assert items[0].slot == 2
        assert items[0].name == "Demo Voice 3"
        assert items[0].kind == "voice"
        assert len(items[0].record) == 206


@pytest.mark.asyncio
async def test_capture_carries_the_slot_favourite(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        bank_id = app._favourite_bank_id(app.banks[0])
        app.favourites.set_rating(bank_id, 2, 4)
        app.favourites.set_tags(bank_id, 2, "bright")
        app._open_library()
        await pilot.pause()
        source = app.screen._capture_source  # type: ignore[attr-defined]
        app.query_one("#slot-table").move_cursor(row=2)  # type: ignore[attr-defined]
        await pilot.pause()
        item = source.items()[0]
        assert item.favourite is True
        assert item.rating == 4
        assert item.tags == "bright"


@pytest.mark.asyncio
async def test_library_shows_keys_and_an_empty_hint(tmp_path: Path) -> None:
    from textual.widgets import Static

    from tg500ed.ui.legend import BrowserLegend

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        legend = screen.query_one(BrowserLegend)
        assert "I file→library" in legend.blocks
        assert "i send→unit" in legend.blocks
        assert "c capture" in legend.blocks
        assert legend.size.height > 0
        detail = str(screen.query_one("#library-detail", Static).render())
        assert "Press I" in detail and "capture" in detail
        title = str(screen.query_one("#library-title", Static).render())
        assert "empty" in title.lower()


@pytest.mark.asyncio
async def test_library_l_previews_instead_of_switching_panes(
    tmp_path: Path,
) -> None:
    from textual.widgets import Static

    app = _make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        # `l` is a priority next-pane binding on the app; inside the library
        # it must reach the screen's preview action, not the pane switch.
        await pilot.press("l")
        await pilot.pause()
        assert app.screen is screen
        status = str(screen.query_one("#library-status", Static).render())
        assert "no record selected" in status


@pytest.mark.asyncio
async def test_library_import_folder_does_not_move_the_direct_import(
    tmp_path: Path,
) -> None:
    app = _make_app(tmp_path)
    app._import_folder = "/direct/import"
    app._import_cursor = 7
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        app._library_import_folder = str(tmp_path)
        await pilot.press("I")
        await pilot.pause()
        from tg500ed.screens.file_picker import FilePickerScreen

        assert isinstance(app.screen, FilePickerScreen)
        assert app.screen.folder == tmp_path
        await pilot.press("escape")
        await pilot.pause()
        # The library's picker memory is its own.
        assert app._import_folder == "/direct/import"
        assert app._import_cursor == 7


@pytest.mark.asyncio
async def test_library_favourite_toggle_repaints_one_row_without_a_rebuild(
    tmp_path: Path,
) -> None:
    from tg500 import dumps, syxdb
    from vinsynlib.ui.library import _literal  # noqa: F401

    path = str(tmp_path / "library.db")
    library = syxdb.SyxLibrary(path)
    payload = bytearray(DemoDevice().voice)
    payload[dumps.NAME_SLICE] = dumps.encode_name("FavTest1")
    row_id = library.insert_record(bytes(payload), kind="voice")
    library.close()

    app = Tg500edApp(device=DemoDevice(), demo=True, library_path=path)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        rebuilds: list[int] = []
        original = screen._refill_keeping_place
        screen._refill_keeping_place = lambda: (rebuilds.append(1), original())[1]  # type: ignore[method-assign]
        screen.action_toggle_favourite()
        await pilot.pause()
        assert screen._library.get(row_id).favourite is True
        assert screen._rows[0].favourite is True
        table = screen.query_one("#library-table")
        assert "♥" in str(table.get_row(str(row_id)))
        screen.action_toggle_favourite()
        assert screen._library.get(row_id).favourite is False
        assert rebuilds == []


@pytest.mark.asyncio
async def test_library_t_cycles_the_kind_filter(tmp_path: Path) -> None:
    from tg500 import dumps, syxdb

    path = str(tmp_path / "library.db")
    library = syxdb.SyxLibrary(path)
    voice = bytearray(DemoDevice().voice)
    voice[dumps.NAME_SLICE] = dumps.encode_name("KindVce1")
    library.insert_record(bytes(voice), kind="voice")
    performance = bytearray(DemoDevice().performance)
    performance[dumps.NAME_SLICE] = dumps.encode_name("KindPrf1")
    library.insert_record(bytes(performance), kind="performance")
    library.close()

    app = Tg500edApp(device=DemoDevice(), demo=True, library_path=path)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert [row.kind for row in screen._rows] == ["voice", "performance"]
        await pilot.press("T")
        await pilot.pause()
        assert [row.kind for row in screen._rows] == ["voice"]
        await pilot.press("T")
        await pilot.pause()
        assert [row.kind for row in screen._rows] == ["performance"]
        for _ in range(4):
            await pilot.press("T")
        await pilot.pause()
        assert screen._kind_filter is None
        assert len(screen._rows) == 2
