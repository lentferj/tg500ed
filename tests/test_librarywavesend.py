# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from tg500 import banks, dumps, messages, sds, wavedevice
from tg500.bridge import DeviceTimeout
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


def test_panel_rows_refuses_non_contiguous_reused_plus_new() -> None:
    """panel_rows refuses when a waveform has reused + new non-contiguous slots."""
    # Waveform with 2 samples, target slots [0, 8] (reused at 8, new at 0)
    wave_set = _make_wave_set_with_slots(0, "TestWave", (4, 5), [0, 8])
    plan = _make_plan_with_target_slots([0, 8])

    with pytest.raises(wavedevice.WaveDeviceError, match="not contiguous"):
        librarywavesend.panel_rows([wave_set], plan)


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


def test_send_planned_uses_wave_path_when_assets_present(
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
    sender.send_planned(SimpleNamespace(rows=[row]))
    assert called["wave"] is True
    assert called["old"] is False
    assert store.closed is True


def test_send_planned_uses_write_rows_when_no_assets(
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
    sender.send_planned(SimpleNamespace(rows=[row]))
    assert called["wave"] is False
    assert called["old"] is True
    assert store.closed is True


def test_send_refuses_direct_send_and_emits_no_bulk_dump(tmp_path: Path) -> None:
    """Direct send() refuses via the reviewed import flow; nothing is sent."""

    class SpyDevice:
        def __init__(self) -> None:
            self.transport = object()
            self.channel = 0
            self.sent: list[bytes] = []

        def send(self, frame: bytes) -> None:
            self.sent.append(bytes(frame))

    device = SpyDevice()
    app = make_app(tmp_path)
    app.device = device
    row = Row(1, "voice", b"x")
    sender = Tg500LibrarySender(app)
    before = list(device.sent)

    with pytest.raises(ValueError, match="reviewed import flow") as excinfo:
        sender.send(SimpleNamespace(rows=[row]))

    assert "mapping" in str(excinfo.value)
    assert device.sent == before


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


def test_panel_rows_refuses_shared_pcm_waveform(tmp_path: Path) -> None:
    """Two waveforms sharing one sample slot must refuse automatic panel rows.

    The unit cannot point two waveforms at one sample via the automatic
    sequence; the operator must assign the panel manually.
    """
    wave_set = _shared_pcm_wave_set()
    state = wavedevice.DeviceWaveState.load(str(tmp_path / "state.json"))
    plan = wavedevice.plan_wave_send(
        [wave_set], occupied=set(), state=state, present={}
    )

    # The second waveform sharing the same slot fails the "next free slot" check
    with pytest.raises(
        wavedevice.WaveDeviceError,
        match=r"does not start at the next free slot.*assign the panel manually",
    ):
        librarywavesend.panel_rows([wave_set], plan)  # type: ignore[list-item]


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


def _plan_with_remaps_by_set(
    remaps_by_set: dict[str, dict[int, int]],
) -> wavedevice.PlannedWaveSend:
    """A hand-built plan carrying per-set maps; global remaps is their union."""
    union: dict[int, int] = {}
    for set_remaps in remaps_by_set.values():
        union.update(set_remaps)
    return wavedevice.PlannedWaveSend(
        samples=(),
        keymaps=(),
        remaps=union,
        panel=(),
        base=0,
        set_digests=tuple(remaps_by_set),
        remaps_by_set=remaps_by_set,
    )


def test_remaps_for_rows_keeps_a_single_linked_set_off_unlinked_rows() -> None:
    """One linked set must not remap an unrelated row in the same selection."""
    plan = _plan_with_remaps_by_set({"linked-set": {0: 7}})
    rows = [
        Row(1, "voice", voice_payload(3, 0)),
        Row(2, "voice", voice_payload(3, 0)),
    ]

    remaps = librarywavesend._remaps_for_rows(
        None, plan, [1, 2], len(rows), row_set_digests=["linked-set", ""]
    )

    assert remaps == [{0: 7}, {}]
    payloads = librarywavesend.remapped_payloads(rows, remaps)
    assert payloads[0][121] == 7
    assert payloads.get(1, rows[1].record)[121] == 0


def test_remaps_for_rows_applies_the_set_map_to_every_linked_row() -> None:
    """When both rows link the same set, both get that set's map."""
    plan = _plan_with_remaps_by_set({"linked-set": {0: 7}})

    remaps = librarywavesend._remaps_for_rows(
        None, plan, [1, 2], 2, row_set_digests=["linked-set", "linked-set"]
    )

    assert remaps == [{0: 7}, {0: 7}]


def test_remaps_for_rows_legacy_plan_uses_the_global_remaps() -> None:
    """A plan without per-set maps keeps the legacy global mapping."""
    plan = wavedevice.PlannedWaveSend(
        samples=(),
        keymaps=(),
        remaps={0: 7},
        panel=(),
        base=0,
        set_digests=(),
    )

    remaps = librarywavesend._remaps_for_rows(
        None, plan, [1, 2], 2, row_set_digests=["", ""]
    )

    assert remaps == {0: 7}


def _make_wave_set_with_slots(
    waveform_number: int,
    waveform_name: str,
    source_slots: tuple[int, ...],
    target_slots: list[int],
) -> SimpleNamespace:
    """Create a fake wave set with specific source and target slots."""
    samples = []
    for i, src in enumerate(source_slots):
        samples.append(FakeSample(f"digest-{src}", src, (10 + i, 20 + i, 30 + i)))
    waveform = SimpleNamespace(
        number=waveform_number,
        name=waveform_name,
        samples=source_slots,
        from_sample=source_slots[0] if source_slots else 0,
        to_sample=source_slots[-1] if source_slots else 0,
    )
    return SimpleNamespace(
        id=1,
        set_digest=f"set-digest-{waveform_number}",
        waveforms=(waveform,),
        samples=tuple(samples),
        keymaps={},
    )


def _make_plan_with_target_slots(
    target_slots: list[int], source_waves: tuple[int, ...] = (0,)
) -> wavedevice.PlannedWaveSend:
    """Create a PlannedWaveSend with specific target slots."""
    entries = []
    for i, slot in enumerate(target_slots):
        sample = FakeSample(f"digest-{i}", i, (10, 20, 30))
        entries.append(
            wavedevice.PlannedWaveSample(
                sample=sample,
                target_slot=slot,
                source_waves=source_waves,
            )
        )
    return wavedevice.PlannedWaveSend(
        samples=tuple(entries),
        keymaps=(),
        remaps={},
        panel=(),
        base=0,
        set_digests=(),
    )


def test_panel_rows_refuses_non_contiguous_target_slots() -> None:
    """Non-contiguous target slots (reused + new) raise WaveDeviceError."""
    # Waveform with 2 samples, target slots [0, 8] (gap)
    wave_set = _make_wave_set_with_slots(0, "TestWave", (4, 5), [0, 8])
    plan = _make_plan_with_target_slots([0, 8])

    with pytest.raises(wavedevice.WaveDeviceError, match="not contiguous"):
        librarywavesend.panel_rows([wave_set], plan)


def test_panel_rows_refuses_wrong_slot_count() -> None:
    """Target slot count mismatch raises WaveDeviceError."""
    # Waveform with 3 samples but only 2 target slots
    wave_set = _make_wave_set_with_slots(0, "TestWave", (4, 5, 6), [0, 1])
    plan = _make_plan_with_target_slots([0, 1])

    with pytest.raises(
        wavedevice.WaveDeviceError, match="has 2 target slots but 3 samples"
    ):
        librarywavesend.panel_rows([wave_set], plan)


def test_panel_rows_refuses_slot_order_mismatch() -> None:
    """Target slots not in ascending order raises WaveDeviceError."""
    # Target slots [5, 0] instead of [0, 5] - fails contiguous check first
    wave_set = _make_wave_set_with_slots(0, "TestWave", (4, 5), [5, 0])
    plan = _make_plan_with_target_slots([5, 0])

    with pytest.raises(wavedevice.WaveDeviceError, match="not contiguous"):
        librarywavesend.panel_rows([wave_set], plan)


def test_panel_rows_refuses_overlapping_ranges_across_waveforms() -> None:
    """Overlapping ranges across waveforms raise WaveDeviceError.

    The new validation requires each subsequent waveform to start exactly at
    previous_to + 1. An overlap (second waveform starting before or at
    previous_to) is refused.
    """
    # First uses slots 0-1, second 1-2 (overlap at 1).
    wave_set1 = _make_wave_set_with_slots(0, "Wave1", (4, 5), [0, 1])
    wave_set2 = _make_wave_set_with_slots(1, "Wave2", (6, 7), [1, 2])

    sample1a = FakeSample("digest-a", 4, (10, 20, 30))
    sample1b = FakeSample("digest-b", 5, (40, 50, 60))
    sample2a = FakeSample("digest-c", 6, (70, 80, 90))
    sample2b = FakeSample("digest-d", 7, (100, 110, 120))
    plan = wavedevice.PlannedWaveSend(
        samples=(
            wavedevice.PlannedWaveSample(
                sample=sample1a, target_slot=0, source_waves=(0,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample1b, target_slot=1, source_waves=(0,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample2a, target_slot=1, source_waves=(1,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample2b, target_slot=2, source_waves=(1,)
            ),
        ),
        keymaps=(),
        remaps={0: 0, 1: 1},
        panel=(),
        base=0,
        set_digests=(),
    )

    with pytest.raises(
        wavedevice.WaveDeviceError, match="does not start at the next free slot"
    ):
        librarywavesend.panel_rows([wave_set1, wave_set2], plan)


def test_panel_rows_refuses_non_ascending_ranges_across_waveforms() -> None:
    """Non-ascending ranges across waveforms raise WaveDeviceError.

    The new validation requires each subsequent waveform to start exactly at
    previous_to + 1. Going backwards (second waveform starting before
    previous_to + 1) is refused.
    """
    # First waveform at slots 4-5, second at slots 0-1 (goes backwards)
    wave_set1 = _make_wave_set_with_slots(0, "Wave1", (4, 5), [4, 5])
    wave_set2 = _make_wave_set_with_slots(1, "Wave2", (6, 7), [0, 1])

    sample1a = FakeSample("digest-a", 4, (10, 20, 30))
    sample1b = FakeSample("digest-b", 5, (40, 50, 60))
    sample2a = FakeSample("digest-c", 6, (70, 80, 90))
    sample2b = FakeSample("digest-d", 7, (100, 110, 120))
    plan = wavedevice.PlannedWaveSend(
        samples=(
            wavedevice.PlannedWaveSample(
                sample=sample1a, target_slot=4, source_waves=(0,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample1b, target_slot=5, source_waves=(0,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample2a, target_slot=0, source_waves=(1,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample2b, target_slot=1, source_waves=(1,)
            ),
        ),
        keymaps=(),
        remaps={0: 0, 1: 1},
        panel=(),
        base=0,
        set_digests=(),
    )

    with pytest.raises(
        wavedevice.WaveDeviceError, match="does not start at the next free slot"
    ):
        librarywavesend.panel_rows([wave_set1, wave_set2], plan)


def test_panel_rows_accepts_contiguous_ascending_ranges() -> None:
    """Contiguous ascending ranges are accepted and produce correct rows."""
    # Single waveform with contiguous slots 0-1
    wave_set = _make_wave_set_with_slots(0, "TestWave", (4, 5), [0, 1])
    plan = _make_plan_with_target_slots([0, 1])

    rows = librarywavesend.panel_rows([wave_set], plan)
    assert rows == ((0, "TestWave", 0, 1),)


def test_panel_rows_accepts_multiple_waveforms_ascending_ranges() -> None:
    """Multiple waveforms with ascending non-overlapping ranges are accepted."""
    wave_set1 = _make_wave_set_with_slots(0, "Wave1", (4, 5), [0, 1])
    wave_set2 = _make_wave_set_with_slots(1, "Wave2", (6, 7), [2, 3])

    sample1a = FakeSample("digest-a", 4, (10, 20, 30))
    sample1b = FakeSample("digest-b", 5, (40, 50, 60))
    sample2a = FakeSample("digest-c", 6, (70, 80, 90))
    sample2b = FakeSample("digest-d", 7, (100, 110, 120))
    plan = wavedevice.PlannedWaveSend(
        samples=(
            wavedevice.PlannedWaveSample(
                sample=sample1a, target_slot=0, source_waves=(0,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample1b, target_slot=1, source_waves=(0,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample2a, target_slot=2, source_waves=(1,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample2b, target_slot=3, source_waves=(1,)
            ),
        ),
        keymaps=(),
        remaps={0: 0, 1: 1},
        panel=(),
        base=0,
        set_digests=(),
    )

    rows = librarywavesend.panel_rows([wave_set1, wave_set2], plan)
    assert rows == ((0, "Wave1", 0, 1), (1, "Wave2", 2, 3))


def test_panel_steps_refuses_inverted_range() -> None:
    """Inverted range (from > to) raises WaveDeviceError."""
    rows = [(0, "Wave0", 5, 3)]  # from=5, to=3 (inverted)
    with pytest.raises(wavedevice.WaveDeviceError, match="inverted range"):
        librarywavesend.panel_steps(rows)


def test_panel_steps_valid_ranges_produce_correct_steps() -> None:
    """Valid contiguous ranges produce the expected step sequences."""
    # Single sample (extra=0)
    rows = [(0, "Wave0", 0, 0)]
    steps = librarywavesend.panel_steps(rows)
    assert steps[0][0] == 0
    assert "right" not in steps[0][1]
    assert steps[0][1].count("plus") == 2  # only enable sequence

    # Multi-sample (extra=2)
    rows = [(0, "Wave0", 0, 2)]
    steps = librarywavesend.panel_steps(rows)
    assert steps[0][0] == 0
    assert "right" in steps[0][1]
    assert steps[0][1].count("plus") == 2 + 2  # enable(2) + extra(2)

    # Multiple waveforms with ascending targets
    rows = [
        (0, "Wave0", 0, 1),  # extra=1
        (2, "Wave2", 2, 4),  # extra=2, gap=2
    ]
    steps = librarywavesend.panel_steps(rows)
    assert len(steps) == 2
    # Wave0: no advance, extra=1 -> enable(2) + extra(1) = 3
    assert steps[0][1].count("plus") == 2 + 1
    # Wave2: advance by 2 (gap), extra=2 -> gap(2) + enable(2) + extra(2) = 6
    assert steps[1][1].count("plus") == 2 + 2 + 2


def test_send_selection_contiguous_allocation_remaps_and_panel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A contiguous allocation still sends both keymaps and one panel row."""
    app = make_app(tmp_path)
    wave_set = make_set()
    extra_sample = FakeSample("digest-extra", 6, (70, 80, 90))
    wave_set.samples = (*wave_set.samples, extra_sample)
    wave_set.waveforms = (
        *wave_set.waveforms,
        SimpleNamespace(
            number=7,
            name="Unselected",
            samples=(6,),
            from_sample=6,
            to_sample=6,
        ),
    )
    wave_set.keymaps[6] = SimpleNamespace(payload=b"X" * 24)
    store = FakeStore([wave_set])
    row = Row(7, "voice", voice_payload(3, 2))
    slots = [
        SimpleNamespace(number=0, occupied=False, frames=0),
        SimpleNamespace(number=1, occupied=False, frames=0),
    ]

    monkeypatch.setattr("tg500.sampleplan.inventory", lambda *a, **k: slots)
    monkeypatch.setattr("tg500.wavedevice.target_sample_digests", lambda *a, **k: {})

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
        captured["samples"] = samples
        captured["keymaps"] = keymaps
        record_writer(None)
        return SimpleNamespace(failed=False, record_written=True, summary="ok")

    written: dict[str, object] = {}

    def fake_write_rows(_app_obj, rows, *, payloads=None):
        written["payloads"] = payloads
        return {"label": "Voice1"}

    monkeypatch.setattr("tg500.sampleexec.execute_sample_import", fake_execute)
    monkeypatch.setattr("tg500.sampleexec.sample_ram_error", lambda *a, **k: None)
    monkeypatch.setattr("tg500ed.screens.library_send._write_rows", fake_write_rows)

    result = librarywavesend.send_selection(
        app, store, [row], row_set_digests=[wave_set.set_digest]
    )

    samples = captured["samples"]
    assert isinstance(samples, dict)
    assert sorted(samples) == [0, 1]
    keymaps = captured["keymaps"]
    assert isinstance(keymaps, dict)
    assert sorted(keymaps) == [0, 1]
    assert result.plan.set_assignments[0][2] == 1
    assert all(
        entry.source_waves == (2,) for entry in result.plan.samples
    )
    payloads = written["payloads"]
    assert isinstance(payloads, dict)
    assert payloads[0][121] == 0
    assert result.panel == ((0, "ProPiano", 0, 1),)


def _single_sample_set(digest: str, set_digest: str) -> SimpleNamespace:
    sample = FakeSample(digest, 4, (1, 2, 3))
    return SimpleNamespace(
        id=1,
        set_digest=set_digest,
        waveforms=(
            SimpleNamespace(
                number=2, name="Wave2", samples=(4,), from_sample=4, to_sample=4
            ),
        ),
        samples=(sample,),
        keymaps={4: SimpleNamespace(payload=b"K" * 24)},
    )


def test_send_selection_remaps_each_row_by_its_own_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With store=None, per-row set digests keep equal wave numbers apart."""
    app = make_app(tmp_path)
    set_a = _single_sample_set("digest-a", "set-a")
    set_b = _single_sample_set("digest-b", "set-b")
    rows = [
        Row(1, "voice", voice_payload(3, 2)),
        Row(2, "voice", voice_payload(3, 2)),
    ]
    slots = [
        SimpleNamespace(number=0, occupied=False, frames=0),
        SimpleNamespace(number=1, occupied=False, frames=0),
    ]

    monkeypatch.setattr("tg500.sampleplan.inventory", lambda *a, **k: slots)
    monkeypatch.setattr("tg500.wavedevice.target_sample_digests", lambda *a, **k: {})

    written: dict[str, object] = {}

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
        record_writer(None)
        return SimpleNamespace(failed=False, record_written=True, summary="ok")

    def fake_write_rows(_app_obj, rows, *, payloads=None):
        written["payloads"] = payloads
        return {"label": "Voice1"}

    monkeypatch.setattr("tg500.sampleexec.execute_sample_import", fake_execute)
    monkeypatch.setattr("tg500.sampleexec.sample_ram_error", lambda *a, **k: None)
    monkeypatch.setattr("tg500ed.screens.library_send._write_rows", fake_write_rows)

    librarywavesend.send_selection(
        app,
        None,
        rows,
        ids=[1, 2],
        sets=[set_a, set_b],
        row_set_digests=["set-a", "set-b"],
    )

    payloads = written["payloads"]
    assert isinstance(payloads, dict)
    assert payloads[0][121] == 0
    assert payloads[1][121] == 1


def test_panel_rows_distinguishes_equal_wave_numbers_across_sets() -> None:
    """panel_rows matches a waveform by (set, number), not number alone."""
    set_a = _single_sample_set("digest-a", "set-a")
    set_b = _single_sample_set("digest-b", "set-b")
    plan = wavedevice.PlannedWaveSend(
        samples=(
            wavedevice.PlannedWaveSample(
                sample=FakeSample("digest-a", 4),
                target_slot=0,
                source_waves=(2,),
                source_wave_sets=(("set-a", 2),),
            ),
            wavedevice.PlannedWaveSample(
                sample=FakeSample("digest-b", 4),
                target_slot=1,
                source_waves=(2,),
                source_wave_sets=(("set-b", 2),),
            ),
        ),
        keymaps=(),
        remaps={2: 1},
        panel=(),
        base=0,
        set_digests=("set-a", "set-b"),
        remaps_by_set={"set-a": {2: 0}, "set-b": {2: 1}},
    )

    rows = librarywavesend.panel_rows([set_a, set_b], plan)  # type: ignore[list-item]

    assert rows == ((0, "Wave2", 0, 0), (1, "Wave2", 1, 1))


def test_panel_rows_refuses_shared_pcm_same_wave_number_across_sets(
    tmp_path: Path,
) -> None:
    """Two sets sharing identical PCM/keymap and wave 0 must refuse automatic rows.

    The unit cannot point two waveforms at one sample via the automatic
    sequence; the operator must assign the panel manually.
    """
    sample = FakeSample("same-digest", 0, (10, 20, 30))

    def make_one(set_digest: str) -> SimpleNamespace:
        return SimpleNamespace(
            id=1,
            set_digest=set_digest,
            waveforms=(
                SimpleNamespace(
                    number=0, name="W0", samples=(0,), from_sample=0, to_sample=0
                ),
            ),
            samples=(sample,),
            keymaps={0: SimpleNamespace(payload=b"K" * 24)},
        )

    set_a = make_one("set-a")
    set_b = make_one("set-b")
    state = wavedevice.DeviceWaveState.load(str(tmp_path / "state.json"))
    plan = wavedevice.plan_wave_send(
        [set_a, set_b], occupied=set(), state=state, present={}
    )

    # The second waveform sharing the same slot fails the "next free slot" check
    with pytest.raises(
        wavedevice.WaveDeviceError,
        match=r"does not start at the next free slot.*assign the panel manually",
    ):
        librarywavesend.panel_rows([set_a, set_b], plan)  # type: ignore[list-item]


def test_send_selection_survives_unprogrammable_panel_range(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reused slot sends, but asks for manual assignment."""
    from tg500 import wvall
    from tg500.waveassets import sample_digest

    app = make_app(tmp_path)
    wave_set = make_set()
    digest_a = sample_digest(wave_set.samples[0].to_sds())
    store = FakeStore([wave_set])
    row = Row(7, "voice", voice_payload(3, 2))
    # Slot 9 has the sample with a matching keymap (payload b"K" * 24)
    keymap_a = wvall.parse_keymap_payload(b"K" * 24)
    slots = [
        SimpleNamespace(number=0, occupied=False, frames=0),
        SimpleNamespace(number=1, occupied=False, frames=0),
        SimpleNamespace(number=9, occupied=True, frames=100, keymap=keymap_a),
    ]

    monkeypatch.setattr("tg500.sampleplan.inventory", lambda *a, **k: slots)
    monkeypatch.setattr(
        "tg500.wavedevice.target_sample_digests", lambda *a, **k: {digest_a: 9}
    )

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
        record_writer(None)
        return SimpleNamespace(failed=False, record_written=True, summary="ok")

    monkeypatch.setattr("tg500.sampleexec.execute_sample_import", fake_execute)
    monkeypatch.setattr("tg500.sampleexec.sample_ram_error", lambda *a, **k: None)
    monkeypatch.setattr(
        "tg500ed.screens.library_send._write_rows",
        lambda *_a, **_k: {"label": "Voice1"},
    )

    result = librarywavesend.send_selection(app, store, [row])

    assert result.panel == ()
    assert "references a reused device slot" in result.panel_warning
    assert "assign the panel manually" in result.panel_warning
    assert result.sent_samples == 1


def test_panel_rows_accepts_all_fresh_nonzero_start() -> None:
    """All-fresh plan with ranges starting at nonzero slot is accepted."""
    # Single waveform with 2 samples at slots 5-6
    wave_set = _make_wave_set_with_slots(0, "TestWave", (4, 5), [5, 6])
    plan = _make_plan_with_target_slots([5, 6])

    rows = librarywavesend.panel_rows([wave_set], plan)
    assert rows == ((0, "TestWave", 5, 6),)


def test_panel_rows_accepts_all_fresh_contiguous_ranges() -> None:
    """All-fresh contiguous ranges 0-1, 2-3 are accepted."""
    wave_set1 = _make_wave_set_with_slots(0, "Wave1", (4, 5), [0, 1])
    wave_set2 = _make_wave_set_with_slots(1, "Wave2", (6, 7), [2, 3])

    sample1a = FakeSample("digest-a", 4, (10, 20, 30))
    sample1b = FakeSample("digest-b", 5, (40, 50, 60))
    sample2a = FakeSample("digest-c", 6, (70, 80, 90))
    sample2b = FakeSample("digest-d", 7, (100, 110, 120))
    plan = wavedevice.PlannedWaveSend(
        samples=(
            wavedevice.PlannedWaveSample(
                sample=sample1a, target_slot=0, source_waves=(0,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample1b, target_slot=1, source_waves=(0,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample2a, target_slot=2, source_waves=(1,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample2b, target_slot=3, source_waves=(1,)
            ),
        ),
        keymaps=(),
        remaps={0: 0, 1: 1},
        panel=(),
        base=0,
        set_digests=(),
    )

    rows = librarywavesend.panel_rows([wave_set1, wave_set2], plan)
    assert rows == ((0, "Wave1", 0, 1), (1, "Wave2", 2, 3))


def test_panel_rows_refuses_gap_in_all_fresh_ranges() -> None:
    """All-fresh ranges with a gap (0-1, 3-4) are refused."""
    wave_set1 = _make_wave_set_with_slots(0, "Wave1", (4, 5), [0, 1])
    wave_set2 = _make_wave_set_with_slots(1, "Wave2", (6, 7), [3, 4])

    sample1a = FakeSample("digest-a", 4, (10, 20, 30))
    sample1b = FakeSample("digest-b", 5, (40, 50, 60))
    sample2a = FakeSample("digest-c", 6, (70, 80, 90))
    sample2b = FakeSample("digest-d", 7, (100, 110, 120))
    plan = wavedevice.PlannedWaveSend(
        samples=(
            wavedevice.PlannedWaveSample(
                sample=sample1a, target_slot=0, source_waves=(0,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample1b, target_slot=1, source_waves=(0,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample2a, target_slot=3, source_waves=(1,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample2b, target_slot=4, source_waves=(1,)
            ),
        ),
        keymaps=(),
        remaps={0: 0, 1: 1},
        panel=(),
        base=0,
        set_digests=(),
    )

    with pytest.raises(
        wavedevice.WaveDeviceError, match="does not start at the next free slot"
    ):
        librarywavesend.panel_rows([wave_set1, wave_set2], plan)


def test_panel_rows_refues_reused_true_plan() -> None:
    """A plan with PlannedWaveSample(reused=True) refuses automatic rows."""
    sample = FakeSample("digest-reused", 0, (10, 20, 30))
    wave_set = _make_wave_set_with_slots(0, "TestWave", (0,), [5])
    # Create a plan where the entry is marked reused=True
    plan = wavedevice.PlannedWaveSend(
        samples=(
            wavedevice.PlannedWaveSample(
                sample=sample, target_slot=5, source_waves=(0,), reused=True
            ),
        ),
        keymaps=(),
        remaps={0: 0},
        panel=(),
        base=0,
        set_digests=(),
    )

    with pytest.raises(
        wavedevice.WaveDeviceError,
        match=r"references a reused device slot.*assign the panel manually",
    ):
        librarywavesend.panel_rows([wave_set], plan)


# --- record preflight before any sample mutation ----------------------------


class PreflightDevice:
    """Fake bridge/device for preflight tests.

    ``send`` records frames; ``read_record`` answers with a valid voice
    record, or times out on one chosen memory number.  Nothing opens a
    MIDI port.
    """

    def __init__(self, timeout_mn: int | None = None) -> None:
        self.transport = object()
        self.channel = 0
        self.profile = banks.TG500
        self.sent: list[bytes] = []
        self.timeout_mn = timeout_mn

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        if mn == self.timeout_mn:
            raise DeviceTimeout(f"timed out reading {mn}")
        data = bytearray(206)
        data[dumps.NAME_SLICE] = dumps.encode_name(f"r{mn:03d}")
        return dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))


def _patch_safety_dirs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> list[str]:
    prefixes: list[str] = []
    counter = [0]

    def fake_new_safety_dir(prefix: str) -> Path:
        prefixes.append(prefix)
        counter[0] += 1
        path = tmp_path / f"safety-{counter[0]}-{prefix}"
        path.mkdir(parents=True, exist_ok=True)
        return path

    monkeypatch.setattr("tg500ed.safety.new_safety_dir", fake_new_safety_dir)
    return prefixes


def _spy_backups(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    from tg500 import backup as backup_module

    counts = {"complete": 0, "targets": 0}
    real_complete = backup_module.backup_complete_targets
    real_targets = backup_module.backup_targets

    def spy_complete(*args: object, **kwargs: object) -> object:
        counts["complete"] += 1
        return real_complete(*args, **kwargs)

    def spy_targets(*args: object, **kwargs: object) -> object:
        counts["targets"] += 1
        return real_targets(*args, **kwargs)

    monkeypatch.setattr("tg500.backup.backup_complete_targets", spy_complete)
    monkeypatch.setattr("tg500.backup.backup_targets", spy_targets)
    return counts


def _install_recording_session(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    instances: list[object] = []

    class RecordingSession:
        def __init__(self, device: object) -> None:
            self.device = device
            self.writes: list[tuple[int, str]] = []
            instances.append(self)

        def write(self, record: dumps.Record, action: str = "") -> dumps.Record:
            self.writes.append((record.mn, action))
            return record

    monkeypatch.setattr("tg500.undo.WriteSession", RecordingSession)
    return instances


def _prepare_preflight(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, timeout_mn: int | None = None
) -> tuple[SimpleNamespace, PreflightDevice, dict[str, int], list[str], list, dict]:
    device = PreflightDevice(timeout_mn=timeout_mn)
    app = SimpleNamespace(
        device=device,
        channel=0,
        library_path=str(tmp_path / "library.sqlite"),
        _import_timeout=2.0,
        port="x",
        demo=False,
    )
    monkeypatch.setattr(
        "tg500ed.screens.library_send._gate_refusal", lambda _app: None
    )
    prefixes = _patch_safety_dirs(monkeypatch, tmp_path)
    counts = _spy_backups(monkeypatch)
    sessions = _install_recording_session(monkeypatch)
    slots = [
        SimpleNamespace(number=number, occupied=False, frames=0)
        for number in range(4)
    ]
    monkeypatch.setattr("tg500.sampleplan.inventory", lambda *a, **k: slots)
    monkeypatch.setattr("tg500.wavedevice.target_sample_digests", lambda *a, **k: {})
    executed: dict[str, bool] = {"called": False}
    fake_device = device

    def fake_execute(  # noqa: PLR0913
        _plan,
        *,
        device: object,
        backup_dir,
        samples,
        keymaps,
        record_plan,
        record_writer,
        panel_assignment_confirmed,
    ):
        executed["called"] = True
        fake_device.sent.append(b"sample-frame")
        record_writer(None)
        return SimpleNamespace(failed=False, record_written=True, summary="ok")

    monkeypatch.setattr("tg500.sampleexec.execute_sample_import", fake_execute)
    monkeypatch.setattr("tg500.sampleexec.sample_ram_error", lambda *a, **k: None)
    return app, device, counts, prefixes, sessions, executed


def test_preflight_bad_record_width_refuses_before_any_sample_frame(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A wrong-width record refuses in preflight; nothing is sent."""
    app, device, counts, _prefixes, sessions, executed = _prepare_preflight(
        monkeypatch, tmp_path
    )
    row = Row(7, "voice", b"short", slot=0)

    with pytest.raises(wavedevice.WaveDeviceError, match="bad record for voice"):
        librarywavesend.send_selection(app, FakeStore([make_set()]), [row])

    assert executed["called"] is False
    assert device.sent == []
    assert counts == {"complete": 0, "targets": 0}
    assert sessions == []


def test_preflight_slot_outside_bank_refuses_before_any_sample_frame(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A planned slot past the end of the bank refuses in preflight."""
    app, device, counts, _prefixes, sessions, executed = _prepare_preflight(
        monkeypatch, tmp_path
    )
    # First row takes the last bank slot (62 of 63); the duplicate second
    # row would plan slot 63, outside the bank.
    rows = [
        Row(1, "voice", voice_payload(3, 2), slot=62),
        Row(2, "voice", voice_payload(3, 2), slot=62),
    ]

    with pytest.raises(
        wavedevice.WaveDeviceError, match=r"refusing to write 063"
    ):
        librarywavesend.send_selection(app, FakeStore([make_set()]), rows)

    assert executed["called"] is False
    assert device.sent == []
    assert counts == {"complete": 0, "targets": 0}
    assert sessions == []


def test_preflight_backup_timeout_refuses_and_sends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A destination slot that times out blocks the whole send."""
    app, device, counts, _prefixes, sessions, executed = _prepare_preflight(
        monkeypatch, tmp_path, timeout_mn=1
    )
    rows = [
        Row(1, "voice", voice_payload(3, 2), slot=0),
        Row(2, "voice", voice_payload(3, 2), slot=1),
    ]

    with pytest.raises(
        wavedevice.WaveDeviceError, match="could not be read"
    ):
        librarywavesend.send_selection(app, FakeStore([make_set()]), rows)

    assert executed["called"] is False
    assert device.sent == []
    assert counts == {"complete": 1, "targets": 0}
    assert sessions == []


def test_normal_wave_selection_takes_exactly_one_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preflight backup is reused by the record write; no second backup."""
    app, _device, counts, prefixes, sessions, executed = _prepare_preflight(
        monkeypatch, tmp_path
    )
    row = Row(7, "voice", voice_payload(3, 2), slot=0)

    result = librarywavesend.send_selection(app, FakeStore([make_set()]), [row])

    assert executed["called"] is True
    assert counts == {"complete": 1, "targets": 0}
    assert prefixes.count("pre-library-send-") == 1
    assert len(sessions) == 1
    assert [mn for mn, _action in sessions[0].writes] == [0]
    assert result.sent_samples == 2


def test_wave_free_selection_writes_records_once_with_one_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No sample sends still writes the records exactly once, one backup."""
    app, _device, counts, prefixes, sessions, executed = _prepare_preflight(
        monkeypatch, tmp_path
    )
    # Every sample is already on the device: nothing to send, records only.
    monkeypatch.setattr(
        "tg500ed.librarywavesend.synthetic_plan",
        lambda *a, **k: (SimpleNamespace(), {}, {}, 2),
    )
    row = Row(7, "voice", voice_payload(3, 2), slot=0)

    result = librarywavesend.send_selection(app, FakeStore([make_set()]), [row])

    assert executed["called"] is False
    assert counts == {"complete": 1, "targets": 0}
    assert prefixes.count("pre-library-send-") == 1
    assert len(sessions) == 1
    assert [mn for mn, _action in sessions[0].writes] == [0]
    assert result.sent_samples == 0


def test_cancellation_before_preflight_sends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancel between phases still aborts before backup, samples or records."""
    app, device, counts, _prefixes, sessions, executed = _prepare_preflight(
        monkeypatch, tmp_path
    )
    sequence = iter([False, False, True])
    row = Row(7, "voice", voice_payload(3, 2), slot=0)

    with pytest.raises(wavedevice.WaveDeviceError, match="cancelled"):
        librarywavesend.send_selection(
            app,
            FakeStore([make_set()]),
            [row],
            cancel=lambda: next(sequence, True),
        )

    assert executed["called"] is False
    assert device.sent == []
    assert counts == {"complete": 0, "targets": 0}
    assert sessions == []
