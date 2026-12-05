"""Startup: --config, the first-run scan offer and demo fallback."""

from __future__ import annotations

from typing import ClassVar

import pytest

from tg500ed import app as app_module


class FakeApp:
    instances: ClassVar[list[FakeApp]] = []

    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs
        self.ran = False
        FakeApp.instances.append(self)

    def run(self) -> None:
        self.ran = True


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> type[FakeApp]:
    FakeApp.instances = []
    monkeypatch.setattr(app_module, "Tg500edApp", FakeApp)
    monkeypatch.setattr(app_module.config, "port", lambda *_a, **_k: "")
    return FakeApp


def test_first_run_offer_accepts_and_scans(
    fake: type[FakeApp], monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setattr(app_module, "scan_for_tg500", lambda: "Scanned port")
    monkeypatch.setattr("builtins.input", lambda *_a: "y")
    code = app_module.main(["--config", str(tmp_path / "config.toml")])
    assert code == 0
    app = fake.instances[-1]
    assert app.kwargs["port"] == "Scanned port"
    assert app.kwargs["demo"] is False
    assert app.kwargs["config_path"] == str(tmp_path / "config.toml")
    assert app.ran is True


def test_first_run_offer_declined_starts_demo(
    fake: type[FakeApp], monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    called: list[bool] = []

    def scan() -> str | None:
        called.append(True)
        return None

    monkeypatch.setattr(app_module, "scan_for_tg500", scan)
    monkeypatch.setattr("builtins.input", lambda *_a: "n")
    code = app_module.main(["--config", str(tmp_path / "config.toml")])
    assert code == 0
    app = fake.instances[-1]
    assert app.kwargs["port"] == ""
    assert app.kwargs["demo"] is True
    assert called == []


def test_demo_flag_skips_the_offer(
    fake: type[FakeApp], monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    def fail(*_a: object) -> str:
        raise AssertionError("input must not be read with --demo")

    monkeypatch.setattr("builtins.input", fail)
    code = app_module.main(["--demo", "--config", str(tmp_path / "config.toml")])
    assert code == 0
    assert fake.instances[-1].kwargs["demo"] is True
