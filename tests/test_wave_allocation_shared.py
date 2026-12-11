# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""File imports and library sends share one monotonic waveform cursor."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tg500 import sampleexec, sds, wavedevice
from tg500ed import librarywavesend
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice


@dataclass
class Row:
    id: int
    kind: str
    record: bytes
    name: str = "Piano"
    slot: int = 0


class FakeStore:
    def __init__(self, sets: list[object]) -> None:
        self._sets = sets

    def sets_for_records(self, ids: list[int]) -> list[object]:
        return list(self._sets)

    def close(self) -> None:
        pass


class FakeSample:
    def __init__(self, digest: str, number: int, words: tuple[int, ...]) -> None:
        self.digest = digest
        self.number = number
        self.frames = len(words)
        self.words = words

    def to_sds(self) -> sds.SdsSample:
        return sds.SdsSample(
            header=sds.SampleHeader(
                channel=0,
                number=self.number,
                bits=16,
                period_ns=22676,
                frames=len(self.words),
                loop_start=0,
                loop_end=0,
                loop_type=sds.LOOP_OFF,
            ),
            words=self.words,
        )


def make_set() -> SimpleNamespace:
    sample_a = FakeSample("digest-a", 4, (10, 20, 30))
    sample_b = FakeSample("digest-b", 5, (40, 50, 60))
    waveform = SimpleNamespace(
        number=2, name="ProPiano", samples=(4, 5), from_sample=4, to_sample=13
    )
    return SimpleNamespace(
        id=1,
        set_digest="set-digest-1",
        waveforms=(waveform,),
        samples=(sample_a, sample_b),
        keymaps={},
    )


def make_app(tmp_path: Path, *, base: int = 0) -> SimpleNamespace:
    return SimpleNamespace(
        device=SimpleNamespace(transport=object(), channel=0),
        channel=0,
        library_path=str(tmp_path / "library.sqlite"),
        _import_timeout=2.0,
        port="x",
        demo=False,
        _waveform_base=base,
    )


def voice_payload(bank: int, wave: int) -> bytes:
    payload = bytearray(206)
    payload[119] = bank
    payload[120] = (wave >> 7) & 0x7F
    payload[121] = wave & 0x7F
    return bytes(payload)


def test_library_plan_starts_at_the_import_cursor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty device state must not allocate below the file-import cursor."""
    app = make_app(tmp_path, base=5)
    slots = [
        SimpleNamespace(number=index, occupied=False, frames=0) for index in range(4)
    ]
    monkeypatch.setattr("tg500.sampleplan.inventory", lambda *a, **k: slots)
    monkeypatch.setattr("tg500.wavedevice.target_sample_digests", lambda *a, **k: {})

    plan, _present, _slots, _sets = librarywavesend.plan_for_rows(
        app, FakeStore([make_set()]), [Row(1, "voice", b"x")], ids=[1]
    )

    assert plan.base == 5
    assert plan.set_assignments == (("set-digest-1", 5, 1),)


def test_library_commit_advances_the_app_cursor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The committed device cursor is copied back into the app cursor."""
    app = make_app(tmp_path, base=3)
    saved: list[int] = []
    app._save_waveform_base = lambda: saved.append(app._waveform_base)
    state_path = Path(librarywavesend.device_state_path(app))
    state_path.write_text(
        json.dumps({"next_waveform": 6, "set_bases": {"set-digest-1": 6}}),
        encoding="utf-8",
    )
    slots = [
        SimpleNamespace(number=0, occupied=False, frames=0),
        SimpleNamespace(number=1, occupied=False, frames=0),
    ]
    monkeypatch.setattr("tg500.sampleplan.inventory", lambda *a, **k: slots)
    monkeypatch.setattr("tg500.wavedevice.target_sample_digests", lambda *a, **k: {})

    def fake_execute(  # noqa: PLR0913
        plan: Any,
        *,
        device: Any,
        backup_dir: Any,
        samples: Any,
        keymaps: Any,
        record_plan: Any,
        record_writer: Any,
        panel_assignment_confirmed: bool,
    ) -> Any:
        record_writer(None)
        return SimpleNamespace(failed=False, record_written=True, summary="ok")

    monkeypatch.setattr("tg500.sampleexec.execute_sample_import", fake_execute)
    monkeypatch.setattr("tg500.sampleexec.sample_ram_error", lambda *a, **k: None)
    monkeypatch.setattr(
        "tg500ed.screens.library_send._write_rows",
        lambda _app, rows, *, payloads=None: {"label": "Voice1"},
    )

    librarywavesend.send_selection(
        app, FakeStore([make_set()]), [Row(7, "voice", voice_payload(3, 2))]
    )

    assert app._waveform_base == 7
    assert saved and saved[-1] == 7
    committed = wavedevice.DeviceWaveState.load(str(state_path))
    assert committed.next_waveform == 7


def _app(tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=DemoDevice(),
        demo=True,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )


@pytest.mark.asyncio
async def test_import_sample_phase_publishes_its_cursor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A successful import advances the device state to its new cursor."""
    app = _app(tmp_path)
    app._waveform_base = 5
    app._pending_sample_plan = SimpleNamespace(
        samples=[SimpleNamespace(source_number=3, target_slot=0, waveform_number=1)],
        keymaps=[SimpleNamespace(source_number=3, target_slot=0, waveform_number=1)],
        policy="append",
    )
    app._pending_sample_inputs = ({3: object()}, {3: b"x"})
    app._pending_waveform_count = 2

    class _Adapter:
        def __init__(
            self,
            device: Any,
            *,
            timeout: float,
            gap: float,
            sample_verify: str = "full",
            cancel: Any = None,
            **kwargs: Any,
        ) -> None:
            del device, timeout, gap, sample_verify, cancel, kwargs

    def fake_execute(plan: Any, **kwargs: Any) -> Any:
        return SimpleNamespace(failed=False, summary="ok")

    monkeypatch.setattr(sampleexec, "BridgeSampleExecutor", _Adapter)
    monkeypatch.setattr(sampleexec, "execute_sample_import", fake_execute)

    async with app.run_test() as pilot:
        await pilot.pause()
        ok = app._run_sample_phase(SimpleNamespace(), None)

    assert ok is True
    assert app._waveform_base == 7
    state = wavedevice.DeviceWaveState.load(librarywavesend.device_state_path(app))
    assert state.next_waveform >= app._waveform_base
