"""Floor edge cases and retention of historical adoption contracts."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from tg500ed import entry


@pytest.mark.parametrize("name", ["app", "cli"])
@pytest.mark.parametrize("version", ["0.7.99", "0.6.99", "", "invalid"])
def test_other_old_and_unparseable_versions_never_import_targets(
    monkeypatch, capsys, name, version
):
    library = ModuleType("vinsynlib")
    library.__version__ = version
    monkeypatch.setitem(sys.modules, "vinsynlib", library)

    def forbidden(*args, **kwargs):
        pytest.fail("the target importer must not run for an invalid dependency")

    monkeypatch.setattr(importlib, "import_module", forbidden)
    assert getattr(entry, name)() == 1
    assert "needs vinsynlib 0.8.0 or newer" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["app", "cli"])
def test_current_target_none_return_is_success(monkeypatch, capsys, name):
    library = ModuleType("vinsynlib")
    library.__version__ = "0.8.0"
    monkeypatch.setitem(sys.modules, "vinsynlib", library)
    calls = []

    def main():
        calls.append(name)

    monkeypatch.setattr(
        importlib, "import_module", lambda module: SimpleNamespace(main=main)
    )
    assert getattr(entry, name)() == 0
    assert calls == [name]
    assert capsys.readouterr().err == ""


def test_docs_distinguish_new_adoption_from_retained_workflows():
    root = Path(entry.__file__).resolve().parents[1]
    status = (root / "docs/STATUS.md").read_text()
    parity = (root / "docs/SIBLING-PARITY-MATRIX.md").read_text()
    for text in (status, parity):
        assert "0.7.1" in text
        assert "vinsynlib[ui]>=0.8.0" in text
        assert "C01" in text and "F01" in text
        assert "`C`" in text and "`I`" in text
        assert "local" in text.lower()
        assert "historical" in text.lower()
    assert "vinsynlib.ui.dedupe" in parity
    assert "window-local" in status.lower()


def test_stricter_library_keys_remain_mandatory():
    from tg500ed.syxdbui import Tg500LibraryScreen
    from vinsynlib.conformance import check_library_screen

    # A subclass which steals any mandatory key must be rejected, even when
    # optional features are not configured.
    for key in ("H", "home", "end"):
        broken = type(
            "BrokenLibrary",
            (Tg500LibraryScreen,),
            {"BINDINGS": [(key, "not_the_shared_action", "Wrong")]},
        )
        problems = check_library_screen(broken)
        assert any(key in problem for problem in problems), problems
