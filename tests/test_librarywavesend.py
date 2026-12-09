# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from tg500 import sds, wavedevice
from tg500ed import librarywavesend
from tg500ed.screens.library_send import Tg500LibrarySender


@dataclass
class Row:
    id: int
    kind: str
    record: bytes
    name: str = "Piano"
    slot: int = 0


class FakeStore:
    def __init__(self, sets: list[object], path: str = ":memory:") -> None:
        self._sets = sets
        self.path = path
        self.closed = False

    def sets_for_records(self, ids: list[int]) -> list[object]:
        self.ids = ids
        return list(self._sets)

    def close(self) -> None:
        self.closed = True


class FakeSample:
    def __init__(
        self, digest: str, number: int, words: tuple[int, ...] = (1, 2, 3, 4)
    ) -> None:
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
        keymaps={
            4: SimpleNamespace(payload=b"K" * 24),
            5: SimpleNamespace(payload=b"M" * 24),
        },
    )


def make_app(tmp_path: Path) -> SimpleNamespace:
    gate = SimpleNamespace(armed=True)
    return SimpleNamespace(
        device=SimpleNamespace(transport=object(), channel=0),
        channel=0,
        library_path=str(tmp_path / "library.sqlite"),
        _import_timeout=2.0,
        port="x",
        demo=False,
        gate=gate,
    )


def voice_payload(bank: int, wave: int) -> bytes:
    payload = bytearray(206)
    payload[119] = bank
    payload[120] = (wave >> 7) & 0x7F
    payload[121] = wave & 0x7F
    return bytes(payload)


def test_plan_for_rows_raises_when_no_assets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = make_app(tmp_path)
    store = FakeStore([])
    with pytest.raises(wavedevice.WaveDeviceError, match="no linked wave assets"):
        librarywavesend.plan_for_rows(app, store, [Row(1, "voice", b"x")])


def test_send_selection_reuses_present_and_remaps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = make_app(tmp_path)
    wave_set = make_set()
    digest_a = wave_set.samples[0].to_sds()  # real digest computed by wavedevice
    from tg500.waveassets import sample_digest

    digest_a = sample_digest(wave_set.samples[0].to_sds())
    store = FakeStore([wave_set])
    row = Row(7, "voice", voice_payload(3, 2))
    slots = [
        SimpleNamespace(number=0, occupied=False, frames=0),
        SimpleNamespace(number=1, occupied=False, frames=0),
    ]

    monkeypatch.setattr("tg500.sampleplan.inventory", lambda *a, **k: slots)
    monkeypatch.setattr(
        "tg500.wavedevice.target_sample_digests", lambda *a, **k: {digest_a: 9}
    )

    captured: dict[str, object] = {}

    def fake_execute(  # noqa: PLR0913
        plan,
        *,
        device,
        backup_dir,
        samples,
        keymaps,
        record_plan,
        record_writer,
        panel_assignment_confirmed,
    ):
        captured["plan"] = plan
        captured["samples"] = samples
        captured["keymaps"] = keymaps
        captured["backup_dir"] = str(backup_dir)
        captured["panel_assignment_confirmed"] = panel_assignment_confirmed
        record_writer(None)
        return SimpleNamespace(failed=False, record_written=True, summary="ok")

    monkeypatch.setattr("tg500.sampleexec.execute_sample_import", fake_execute)
    monkeypatch.setattr("tg500.sampleexec.sample_ram_error", lambda *a, **k: None)

    written: dict[str, object] = {}

    def fake_write_rows(_app_obj, rows, *, payloads=None):
        written["rows"] = rows
        written["payloads"] = payloads
        return {"label": "Voice1"}

    monkeypatch.setattr("tg500ed.screens.library_send._write_rows", fake_write_rows)

    result = librarywavesend.send_selection(app, store, [row])

    samples = captured["samples"]
    assert isinstance(samples, dict)
    assert len(samples) == 1
    # missing sample was retargeted to the allocated free slot
    assert list(samples.keys()) == [0]
    sent = next(iter(samples.values()))
    assert sent.header.number == 0
    # keymaps always present: reused slot 9 and new slot 0
    keymaps = captured["keymaps"]
    assert isinstance(keymaps, dict)
    assert set(keymaps.keys()) == {9, 0}
    assert captured["panel_assignment_confirmed"] is False
    payloads = written["payloads"]
    assert isinstance(payloads, dict)
    remapped = payloads[0]
    assert remapped[119] == 3
    assert remapped[121] == 0  # target waveform base 0
    assert result.sent_samples == 1
    assert result.reused_samples == 1
    assert result.panel == ((0, "ProPiano", 0, 9),)
    state = wavedevice.DeviceWaveState.load(librarywavesend.device_state_path(app))
    assert state.next_waveform == 1
    assert state.set_bases["set-digest-1"] == 0


def test_capacity_error_before_executor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = make_app(tmp_path)
    store = FakeStore([make_set()])
    row = Row(7, "voice", voice_payload(3, 2))
    slots = [SimpleNamespace(number=0, occupied=False, frames=0)]

    monkeypatch.setattr("tg500.sampleplan.inventory", lambda *a, **k: slots)
    monkeypatch.setattr("tg500.wavedevice.target_sample_digests", lambda *a, **k: {})
    monkeypatch.setattr(
        "tg500.sampleexec.sample_ram_error", lambda *a, **k: "sample RAM would overflow"
    )
    called = {"exec": False}

    def fake_execute(*a, **k):
        called["exec"] = True
        return SimpleNamespace(failed=False)

    monkeypatch.setattr("tg500.sampleexec.execute_sample_import", fake_execute)
    with pytest.raises(wavedevice.WaveDeviceError, match="overflow"):
        librarywavesend.send_selection(app, store, [row])
    assert called["exec"] is False


def test_send_uses_wave_path_when_assets_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = make_app(tmp_path)
    monkeypatch.setattr("tg500ed.screens.library_send._gate_refusal", lambda _app: None)
    row = Row(1, "voice", b"x")
    store = FakeStore([make_set()])

    monkeypatch.setattr("tg500ed.librarywavesend.asset_store_for", lambda _app: store)
    called = {"wave": False, "old": False}

    def fake_send_selection(_app_obj, _store_obj, rows, *, verify="full", ids=None):
        called["wave"] = True
        return librarywavesend.LibraryWaveResult(
            plan=SimpleNamespace(),
            execution=None,
            remaps={2: 0},
            panel=((0, "ProPiano", 0, 9),),
            sent_samples=1,
            reused_samples=0,
        )

    monkeypatch.setattr("tg500ed.librarywavesend.send_selection", fake_send_selection)

    def fake_old(*_a: object, **_k: object) -> dict[str, object]:
        called["old"] = True
        return {}

    monkeypatch.setattr("tg500ed.screens.library_send._write_rows", fake_old)

    sender = Tg500LibrarySender(app)
    sender.send(SimpleNamespace(rows=[row]))
    assert called["wave"] is True
    assert called["old"] is False
    assert store.closed is True


def test_send_uses_old_path_when_no_assets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = make_app(tmp_path)
    monkeypatch.setattr("tg500ed.screens.library_send._gate_refusal", lambda _app: None)
    row = Row(1, "voice", b"x")
    store = FakeStore([])

    monkeypatch.setattr("tg500ed.librarywavesend.asset_store_for", lambda _app: store)
    called = {"wave": False, "old": False}

    def fake_wave(*_a: object, **_k: object) -> None:
        called["wave"] = True

    monkeypatch.setattr("tg500ed.librarywavesend.send_selection", fake_wave)

    def fake_write_rows(*_a: object, **_k: object) -> dict[str, object]:
        called["old"] = True
        return {}

    monkeypatch.setattr("tg500ed.screens.library_send._write_rows", fake_write_rows)

    sender = Tg500LibrarySender(app)
    sender.send(SimpleNamespace(rows=[row]))
    assert called["wave"] is False
    assert called["old"] is True
    assert store.closed is True


def _shared_pcm_wave_set() -> SimpleNamespace:
    """One set whose two waveforms reference identical PCM at different slots."""
    first = FakeSample("digest-first", 4, (7, 8, 9))
    second = FakeSample("digest-second", 5, (7, 8, 9))
    return SimpleNamespace(
        id=9,
        set_digest="shared-pcm",
        waveforms=(
            SimpleNamespace(
                number=0, name="First", samples=(4,), from_sample=4, to_sample=4
            ),
            SimpleNamespace(
                number=1, name="Second", samples=(5,), from_sample=5, to_sample=5
            ),
        ),
        samples=(first, second),
        keymaps={},
    )


def test_panel_rows_keeps_a_row_for_each_shared_pcm_waveform(
    tmp_path: Path,
) -> None:
    """Two waveforms sharing one sample slot still get two panel rows."""
    wave_set = _shared_pcm_wave_set()
    state = wavedevice.DeviceWaveState.load(str(tmp_path / "state.json"))
    plan = wavedevice.plan_wave_send(
        [wave_set], occupied=set(), state=state, present={}
    )

    rows = librarywavesend.panel_rows([wave_set], plan)  # type: ignore[list-item]

    assert len(rows) == 2
    # Both waveforms point at the single target slot the shared PCM occupies.
    slot = plan.samples[0].target_slot
    assert [row[2] for row in rows] == [slot, slot]
    assert [row[3] for row in rows] == [slot, slot]


def test_synthetic_plan_refuses_to_overwrite_a_present_slot(tmp_path: Path) -> None:
    """A missing sample planned onto an occupied slot raises instead of reusing."""
    plan = wavedevice.PlannedWaveSend(
        samples=(
            wavedevice.PlannedWaveSample(
                sample=FakeSample("digest-missing", 4),
                target_slot=9,
                source_waves=(0,),
            ),
        ),
        keymaps=(),
        remaps={},
        panel=(),
        base=0,
        set_digests=(),
    )

    with pytest.raises(wavedevice.WaveDeviceError, match="already occupied"):
        librarywavesend.synthetic_plan(plan, {"other-digest": 9}, [])


def test_remapped_payloads_keys_by_position_even_when_rows_have_ids() -> None:
    """Positional keys cannot collide with a database row's id."""
    server_row = Row(1, "voice", voice_payload(3, 2))
    hand_off_row = Row(0, "voice", voice_payload(3, 2))

    payloads = librarywavesend.remapped_payloads([server_row, hand_off_row], {2: 0})

    assert set(payloads) == {0, 1}
    assert payloads[0] == payloads[1]
    assert payloads[0][121] == 0  # wave 2 remapped to 0
