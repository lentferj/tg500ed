"""Family keymap: shared functions keep the siblings' keys."""

from __future__ import annotations

from typing import Any

import pytest

from tg500ed import app as app_module


def _spy(monkeypatch: pytest.MonkeyPatch, app: Any, name: str) -> list[Any]:
    calls: list[Any] = []
    original = getattr(app, name)

    def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append((args, kwargs))
        return original(*args, **kwargs)

    monkeypatch.setattr(app, name, spy)
    return calls


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, tmp_path) -> app_module.Tg500edApp:
    monkeypatch.setattr(app_module, "cache_bank_names", lambda _b: None)
    return app_module.Tg500edApp(
        demo=True,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("key", "action"),
    [
        ("z", "action_undo"),
        ("Z", "action_undo_all"),
        ("S", "action_preset_scan"),
        ("ctrl+f", "action_search_fields"),
        ("g", "action_open_global"),
        ("i", "action_device_info"),
        ("B", "action_backup"),
        ("e", "action_open_editor"),
        ("ctrl+e", "action_export"),
        ("E", "action_export_bank"),
        ("ctrl+s", "action_scan"),
        ("u", "action_undo"),
        ("U", "action_undo_all"),
    ],
)
async def test_family_key_reaches_its_action(
    app: app_module.Tg500edApp, monkeypatch: pytest.MonkeyPatch, key: str, action: str
) -> None:
    calls = _spy(monkeypatch, app, action)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press(key)
        await pilot.pause()
    assert calls, f"{key} did not reach {action}"
