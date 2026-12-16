# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Non-voice rows skip full wave sets; legacy full-set bases are reused.

A performance linked (pre link-scope fix) to a whole wave set must not pull
that set in: only its voice dependency row selects the narrowed per-wave
subset.  When device state still maps the old full-set digest to a base,
each subset reuses ``old_base + position`` instead of allocating afresh,
unless that candidate is out of range or conflicts with another
assignment in the same plan.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tg500 import sds, wavedevice
from tg500ed import librarywavesend


@dataclass
class Row:
    id: int
    kind: str
    record: bytes
    name: str = "Row"
    slot: int = 0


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


def make_two_wave_set(set_digest: str = "legacy-set") -> SimpleNamespace:
    """A two-waveform set: wave 2 (position 0) and wave 7 (position 1)."""
    sample_a = FakeSample("digest-a", 4, (10, 20, 30))
    sample_b = FakeSample("digest-b", 5, (40, 50, 60))
    return SimpleNamespace(
        id=1,
        set_digest=set_digest,
        waveforms=(
            SimpleNamespace(
                number=2, name="WaveA", samples=(4,), from_sample=4, to_sample=4
            ),
            SimpleNamespace(
                number=7, name="WaveB", samples=(5,), from_sample=5, to_sample=5
            ),
        ),
        samples=(sample_a, sample_b),
        keymaps={
            4: SimpleNamespace(payload=b"K" * 24),
            5: SimpleNamespace(payload=b"M" * 24),
        },
    )


def make_app(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(
        device=SimpleNamespace(transport=object(), channel=0),
        channel=0,
        library_path=str(tmp_path / "library.sqlite"),
        _import_timeout=2.0,
        _waveform_base=0,
        port="x",
        demo=False,
    )


def voice_payload(bank: int, wave: int) -> bytes:
    payload = bytearray(206)
    payload[119] = bank
    payload[120] = (wave >> 7) & 0x7F
    payload[121] = wave & 0x7F
    return bytes(payload)


def _write_state(app: Any, data: dict[str, Any]) -> Path:
    path = Path(librarywavesend.device_state_path(app))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _free_slots(count: int = 8) -> list[SimpleNamespace]:
    return [
        SimpleNamespace(number=index, occupied=False, frames=0)
        for index in range(count)
    ]


def _patch_inventory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tg500.sampleplan.inventory", lambda *a, **k: _free_slots())
    monkeypatch.setattr("tg500.wavedevice.target_sample_digests", lambda *a, **k: {})


def _select(
    rows: list[Row], wave_set: Any, digests: list[str]
) -> tuple[list[Any], list[str], dict[str, tuple[str, int]]]:
    return librarywavesend._selected_wave_assets(
        rows, [wave_set], digests, None, [row.id for row in rows]
    )


def test_non_voice_row_linked_to_full_set_selects_nothing() -> None:
    """A performance alone must not select its (legacy) whole linked set."""
    perf = Row(1, "performance", bytes(206))
    with pytest.raises(
        wavedevice.WaveDeviceError,
        match="no selected records require linked wave assets",
    ):
        _select([perf], make_two_wave_set(), ["legacy-set"])


def test_mixed_performance_and_voice_select_only_voice_subset() -> None:
    """Only the voice dependency's narrowed subset is selected."""
    wave_set = make_two_wave_set()
    perf = Row(1, "performance", bytes(206))
    voice = Row(2, "voice", voice_payload(3, 7))
    selected, digests, hints = _select(
        [perf, voice], wave_set, ["legacy-set", "legacy-set"]
    )

    assert digests[0] == ""
    assert digests[1].startswith("wave-")
    assert digests[1] != "legacy-set"
    assert len(selected) == 1
    subset = selected[0]
    assert subset.set_digest == digests[1]
    assert [wave.number for wave in subset.waveforms] == [7]
    assert [sample.number for sample in subset.samples] == [5]
    # Wave 7 is position 1 in the original set's waveforms tuple.
    assert hints == {digests[1]: ("legacy-set", 1)}


def test_legacy_bases_reused_per_position_without_advancing_next_wave(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both subsets reuse old_base+position; the cursor does not advance."""
    app = make_app(tmp_path)
    state_path = _write_state(
        app, {"next_waveform": 5, "set_bases": {"legacy-set": 3}}
    )
    _patch_inventory(monkeypatch)
    captured: dict[str, Any] = {}

    def fake_execute(  # noqa: PLR0913
        plan: Any,
        *,
        device: Any,
        backup_dir: Any,
        samples: Any,
        keymaps: Any,
        record_plan: Any,
        record_writer: Any,
        panel_assignment_confirmed: Any,
    ) -> Any:
        captured["samples"] = samples
        record_writer(None)
        return SimpleNamespace(failed=False, record_written=True, summary="ok")

    written: dict[str, Any] = {}

    def fake_write_rows(_app: Any, rows: Any, *, payloads: Any = None) -> Any:
        written["payloads"] = payloads
        return {"label": "Voice"}

    monkeypatch.setattr("tg500.sampleexec.execute_sample_import", fake_execute)
    monkeypatch.setattr("tg500.sampleexec.sample_ram_error", lambda *a, **k: None)
    monkeypatch.setattr("tg500ed.screens.library_send._write_rows", fake_write_rows)

    rows = [
        Row(1, "voice", voice_payload(3, 2)),
        Row(2, "voice", voice_payload(3, 7)),
    ]
    result = librarywavesend.send_selection(
        app,
        None,
        rows,
        ids=[1, 2],
        sets=[make_two_wave_set()],
        row_set_digests=["legacy-set", "legacy-set"],
    )

    bases = {digest: base for digest, base, _count in result.plan.set_assignments}
    assert sorted(bases.values()) == [3, 4]
    remaps = [
        result.plan.remap_for_set(digest)
        for digest, _base, _count in result.plan.set_assignments
    ]
    assert remaps == [{2: 3}, {7: 4}]
    assert sorted(captured["samples"]) == [0, 1]
    assert written["payloads"][0][121] == 3
    assert written["payloads"][1][121] == 4

    committed = wavedevice.DeviceWaveState.load(str(state_path))
    assert committed.next_waveform == 5
    assert committed.set_bases["legacy-set"] == 3
    assert sorted(committed.set_bases[d] for d in bases) == [3, 4]


def test_legacy_conflict_falls_back_to_normal_allocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two subsets candidating the same block: the second allocates afresh."""
    app = make_app(tmp_path)
    _write_state(
        app,
        {
            "next_waveform": 6,
            "set_bases": {"legacy-a": 3, "legacy-b": 3},
        },
    )
    _patch_inventory(monkeypatch)
    set_a = make_two_wave_set("legacy-a")
    set_b = make_two_wave_set("legacy-b")
    rows = [
        Row(1, "voice", voice_payload(3, 2)),
        Row(2, "voice", voice_payload(3, 2)),
    ]
    subsets_a, _digests_a, hints_a = librarywavesend._selected_wave_assets(
        rows[:1], [set_a], ["legacy-a"], None, [1]
    )
    subsets_b, _digests_b, hints_b = librarywavesend._selected_wave_assets(
        rows[1:], [set_b], ["legacy-b"], None, [2]
    )
    hints = {**hints_a, **hints_b}

    plan, _present, _slots, _sets = librarywavesend.plan_for_rows(
        app,
        None,
        rows,
        ids=[1, 2],
        sets=[*subsets_a, *subsets_b],
        legacy_bases=hints,
    )

    bases = [base for _digest, base, _count in plan.set_assignments]
    assert bases == [3, 6]


@pytest.mark.parametrize(
    "old_base",
    [63, -2],
    ids=["candidate-64", "candidate--1"],
)
def test_legacy_out_of_range_falls_back_safely(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    old_base: int,
) -> None:
    """A candidate outside 0..63 allocates normally instead of erroring."""
    app = make_app(tmp_path)
    _write_state(
        app, {"next_waveform": 10, "set_bases": {"legacy-set": old_base}}
    )
    _patch_inventory(monkeypatch)
    rows = [Row(1, "voice", voice_payload(3, 7))]
    subsets, _digests, hints = _select(rows, make_two_wave_set(), ["legacy-set"])

    plan, _present, _slots, _sets = librarywavesend.plan_for_rows(
        app, None, rows, ids=[1], sets=subsets, legacy_bases=hints
    )

    assert [base for _digest, base, _count in plan.set_assignments] == [10]


def test_no_legacy_state_allocates_normally(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hints without a recorded source base change nothing."""
    app = make_app(tmp_path)
    _patch_inventory(monkeypatch)
    rows = [
        Row(1, "voice", voice_payload(3, 2)),
        Row(2, "voice", voice_payload(3, 7)),
    ]
    subsets, _digests, hints = _select(
        rows, make_two_wave_set(), ["legacy-set", "legacy-set"]
    )

    plan, _present, _slots, _sets = librarywavesend.plan_for_rows(
        app, None, rows, ids=[1, 2], sets=subsets, legacy_bases=hints
    )

    assert [base for _digest, base, _count in plan.set_assignments] == [0, 1]
