"""The scoped 0.8 adoption: real entry guards and configured UI conformance."""

from __future__ import annotations

import importlib
import sys
import tomllib
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from tg500ed import entry


@pytest.mark.parametrize(
    ("name", "target"), [("app", "tg500ed.app"), ("cli", "tg500ed.cli")]
)
@pytest.mark.parametrize("version", [None, "0.7.1", "0.8.0"])
def test_real_entry_checks_floor_before_target_import(
    monkeypatch, capsys, name, target, version
):
    imported = []
    called = []
    library = ModuleType("vinsynlib")
    library.__version__ = version
    monkeypatch.setitem(sys.modules, "vinsynlib", library if version else None)

    def main():
        called.append(target)
        return 23

    def load(module):
        imported.append(module)
        assert module == target
        return SimpleNamespace(main=main)

    monkeypatch.setattr(importlib, "import_module", load)
    result = getattr(entry, name)()
    error = capsys.readouterr().err
    if version == "0.8.0":
        assert result == 23
        assert imported == called == [target]
        assert error == ""
    else:
        assert result == 1
        assert imported == called == []
        command = "tg500ed" if name == "app" else "tg500cli"
        assert command in error
        if version is None:
            assert '"vinsynlib" is not installed' in error
        else:
            assert "needs vinsynlib 0.8.0 or newer" in error
            assert "0.7.1 is installed" in error


def test_manifest_and_guard_agree_on_current_floor():
    root = Path(entry.__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    dependencies = project["dependencies"]
    assert [dep for dep in dependencies if dep.startswith("vinsynlib")] == [
        "vinsynlib[ui]>=0.8.0"
    ]
    assert entry.MINIMUM == (0, 8, 0)
    assert entry.SOURCE == "vinsynlib[ui]>=0.8.0"
    assert project["scripts"]["tg500ed"] == "tg500ed.entry:app"
    assert project["scripts"]["tg500cli"] == "tg500ed.entry:cli"


def test_conformance_uses_actual_constructor_features(monkeypatch, tmp_path):
    from tg500 import syxdb
    from tg500ed.syxdbui import Tg500LibraryScreen
    from vinsynlib.conformance import check_library_screen
    from vinsynlib.ui.library import LibraryScreen

    captured = {}
    original = LibraryScreen.__init__

    def recording(self, *args, **kwargs):
        captured.update(kwargs)
        original(self, *args, **kwargs)

    monkeypatch.setattr(LibraryScreen, "__init__", recording)
    with syxdb.SyxLibrary(str(tmp_path / "library.db")) as library:
        screen = Tg500LibraryScreen(library)
        assert captured["kind_cycle"] == (
            "voice",
            "performance",
            "multi",
            "drum",
            "setup",
        )
        assert callable(captured["detail_provider"])
        assert captured["help_sections"]
        assert callable(captured["backup_dir"])
        # Do not supply dummy features just to make the static check pass.
        options = {
            key: captured[key]
            for key in ("kind_cycle", "detail_provider", "help_sections", "backup_dir")
        }
        assert check_library_screen(type(screen), **options) == []
        for action in (
            "cycle_kind",
            "detail",
            "help",
            "backup_library",
            "clear_library",
        ):
            assert screen.check_action(action, ()) is not False


@pytest.mark.asyncio
async def test_retained_clear_routes_through_real_key(tmp_path):
    from tg500ed.app import Tg500edApp
    from tg500ed.demo import DemoDevice
    from tg500ed.syxdbui import Tg500LibraryScreen
    from vinsynlib.ui.confirm import ConfirmScreen

    app = Tg500edApp(
        device=DemoDevice(), demo=True, library_path=str(tmp_path / "library.db")
    )
    async with app.run_test() as pilot:
        app._open_library()
        await pilot.pause()
        library = app.screen
        assert isinstance(library, Tg500LibraryScreen)
        await pilot.press("C")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is library
