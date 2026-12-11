# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY OR FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""Tests for tg500.wavedevice module."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from typing import Any

import pytest

from tg500 import sampleplan, wavedevice

# ---------------------------------------------------------------------------
# Test fixtures and helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FakeStoredSample:
    """Duck type for StoredSample."""

    digest: str
    number: int
    bits: int = 16
    period_ns: int = 1000000
    frames: int = 100
    loop_start: int = 0
    loop_end: int = 50
    loop_type: int = 0
    pcm: bytes = b"\x00" * 200

    def to_sds(self) -> Any:
        from tg500 import sds

        return sds.SdsSample(
            header=sds.SampleHeader(
                channel=0,
                number=self.number,
                bits=self.bits,
                period_ns=self.period_ns,
                frames=self.frames,
                loop_start=self.loop_start,
                loop_end=self.loop_end,
                loop_type=self.loop_type,
            ),
            words=tuple(
                int.from_bytes(self.pcm[i : i + 2], "big", signed=True)
                for i in range(0, len(self.pcm), 2)
            ),
        )


@dataclass(frozen=True)
class FakeStoredKeymap:
    """Duck type for StoredKeymap."""

    digest: str
    payload: bytes = b"K" * 24


@dataclass(frozen=True)
class FakeStoredWaveform:
    """Duck type for StoredWaveform."""

    number: int
    name: str
    samples: tuple[int, ...]
    from_sample: int
    to_sample: int


@dataclass(frozen=True)
class FakeStoredWaveSet:
    """Duck type for StoredWaveSet."""

    id: int
    set_digest: str
    source_path: str
    source_container: str
    panel_assignment: str
    samples: tuple[FakeStoredSample, ...]
    keymaps: dict[int, FakeStoredKeymap]
    waveforms: tuple[FakeStoredWaveform, ...]


class FakeClient:
    """Fake SDS client that returns predetermined samples."""

    def __init__(self, samples: dict[int, Any]):
        self._samples = samples

    def download(self, number: int) -> Any:
        return self._samples[number]


class FakeSlot:
    """Duck type for SampleSlot."""

    def __init__(self, number: int, occupied: bool = False, frames: int = 0):
        self.number = number
        self.occupied = occupied
        self.frames = frames
        self.name = f"Sample{number}"
        self.rate = 44100.0
        self.loop_start = 0
        self.loop_end = frames
        self.loop_type = 0
        self.keymap = None


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def sample_a() -> FakeStoredSample:
    return FakeStoredSample(digest="aaaa" + "0" * 60, number=0, pcm=b"A" * 200)


@pytest.fixture
def sample_b() -> FakeStoredSample:
    return FakeStoredSample(digest="bbbb" + "0" * 60, number=1, pcm=b"B" * 200)


@pytest.fixture
def sample_c() -> FakeStoredSample:
    return FakeStoredSample(digest="cccc" + "0" * 60, number=2, pcm=b"C" * 200)


@pytest.fixture
def keymap_a() -> FakeStoredKeymap:
    return FakeStoredKeymap(digest="kaaa" + "0" * 60, payload=b"KMAP_A" + b"\x00" * 17)


@pytest.fixture
def keymap_b() -> FakeStoredKeymap:
    return FakeStoredKeymap(digest="kbbb" + "0" * 60, payload=b"KMAP_B" + b"\x00" * 17)


@pytest.fixture
def waveform_0() -> FakeStoredWaveform:
    return FakeStoredWaveform(
        number=0, name="Wave0", samples=(0,), from_sample=0, to_sample=0
    )


@pytest.fixture
def waveform_1() -> FakeStoredWaveform:
    return FakeStoredWaveform(
        number=1, name="Wave1", samples=(1,), from_sample=1, to_sample=1
    )


@pytest.fixture
def set1(sample_a, keymap_a, waveform_0) -> FakeStoredWaveSet:
    return FakeStoredWaveSet(
        id=1,
        set_digest="set1" + "0" * 60,
        source_path="/fake/set1.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(sample_a,),
        keymaps={0: keymap_a},
        waveforms=(waveform_0,),
    )


@pytest.fixture
def set2(sample_b, keymap_b, waveform_1) -> FakeStoredWaveSet:
    return FakeStoredWaveSet(
        id=2,
        set_digest="set2" + "0" * 60,
        source_path="/fake/set2.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(sample_b,),
        keymaps={1: keymap_b},
        waveforms=(waveform_1,),
    )


@pytest.fixture
def set3(sample_a, sample_c, keymap_a, waveform_0, waveform_1) -> FakeStoredWaveSet:
    """Set that shares sample_a with set1, has two waveforms."""
    return FakeStoredWaveSet(
        id=3,
        set_digest="set3" + "0" * 60,
        source_path="/fake/set3.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(sample_a, sample_c),
        keymaps={0: keymap_a, 2: FakeStoredKeymap(digest="kccc" + "0" * 60)},
        waveforms=(
            FakeStoredWaveform(
                number=0, name="Wave0", samples=(0,), from_sample=0, to_sample=0
            ),
            FakeStoredWaveform(
                number=1, name="Wave1", samples=(2,), from_sample=2, to_sample=2
            ),
        ),
    )


@pytest.fixture
def temp_state_path() -> str:
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
        return f.name


# ---------------------------------------------------------------------------
# Tests for DeviceWaveState
# ---------------------------------------------------------------------------


def test_device_wave_state_load_missing(temp_state_path):
    """Loading a non-existent path returns a fresh state."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    assert state.next_waveform == 0
    assert state.set_bases == {}
    assert state.path == temp_state_path


def test_device_wave_state_save_and_load(temp_state_path):
    """State can be saved and loaded back."""
    state = wavedevice.DeviceWaveState(
        next_waveform=5, set_bases={"abc": 2, "def": 10}, path=temp_state_path
    )
    state.save()

    loaded = wavedevice.DeviceWaveState.load(temp_state_path)
    assert loaded.next_waveform == 5
    assert loaded.set_bases == {"abc": 2, "def": 10}
    assert loaded.path == temp_state_path


def test_device_wave_state_save_no_path():
    """Saving a state with no path raises WaveDeviceError."""
    state = wavedevice.DeviceWaveState(next_waveform=1, path="")
    with pytest.raises(wavedevice.WaveDeviceError, match="no path"):
        state.save()


# ---------------------------------------------------------------------------
# Tests for target_sample_digests
# ---------------------------------------------------------------------------


def test_target_sample_digests_empty():
    """Empty slots returns empty map."""
    client = FakeClient({})
    slots = []
    result = wavedevice.target_sample_digests(client, slots)
    assert result == {}


def test_target_sample_digests_skips_unoccupied(sample_a):
    """Unoccupied slots are skipped."""
    client = FakeClient({0: sample_a.to_sds()})
    slots = [
        FakeSlot(0, occupied=False, frames=0),
        FakeSlot(1, occupied=True, frames=0),
    ]
    result = wavedevice.target_sample_digests(client, slots)
    assert result == {}


def test_target_sample_digests_skips_zero_frames(sample_a):
    """Occupied slots with zero frames are skipped."""
    client = FakeClient({0: sample_a.to_sds()})
    slots = [FakeSlot(0, occupied=True, frames=0)]
    result = wavedevice.target_sample_digests(client, slots)
    assert result == {}


def test_target_sample_digests_hashes_occupied(sample_a):
    """Occupied slots with frames>0 are downloaded and hashed."""
    sds_sample = sample_a.to_sds()
    client = FakeClient({0: sds_sample})
    slots = [FakeSlot(0, occupied=True, frames=100)]
    result = wavedevice.target_sample_digests(client, slots)
    assert len(result) == 1
    digest = wavedevice._sample_digest(sds_sample)
    assert result[digest] == 0


def test_target_sample_digests_download_error():
    """Download errors are wrapped in WaveDeviceError."""
    client = FakeClient({})
    slots = [FakeSlot(0, occupied=True, frames=100)]
    with pytest.raises(wavedevice.WaveDeviceError, match="failed to download"):
        wavedevice.target_sample_digests(client, slots)


# ---------------------------------------------------------------------------
# Tests for plan_wave_send
# ---------------------------------------------------------------------------


def test_plan_wave_send_missing_only_allocation(set1, temp_state_path):
    """Only missing samples get allocated slots; present ones are reused."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {5, 6}  # slots 5,6 already used
    sample_a = set1.samples[0]
    present = {wavedevice._sample_digest(sample_a): 10}  # sample_a already at slot 10

    plan = wavedevice.plan_wave_send(
        [set1], occupied=occupied, state=state, present=present
    )

    # sample_a is present -> reused at slot 10, no new allocation
    # Should have 1 planned sample (the present one)
    assert len(plan.samples) == 1
    assert plan.samples[0].target_slot == 10
    assert plan.samples[0].sample.digest == sample_a.digest


def test_plan_wave_send_allocates_missing(set1, temp_state_path):
    """Missing samples get allocated free slots in ascending order."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {0, 1}
    present = {}  # nothing present

    plan = wavedevice.plan_wave_send(
        [set1], occupied=occupied, state=state, present=present
    )

    assert len(plan.samples) == 1
    # Should allocate first free slot (2)
    assert plan.samples[0].target_slot == 2


def test_plan_wave_send_reuse_present_slot_for_keymap(set1, keymap_a, temp_state_path):
    """Present samples reuse their slot for keymap targeting."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {0}
    sample_a = set1.samples[0]
    present = {wavedevice._sample_digest(sample_a): 5}  # sample_a at slot 5

    plan = wavedevice.plan_wave_send(
        [set1], occupied=occupied, state=state, present=present
    )

    # Keymap should target slot 5 (the present slot)
    assert len(plan.keymaps) == 1
    assert plan.keymaps[0][0] == 5
    assert plan.keymaps[0][1] == keymap_a.payload


def test_plan_wave_send_new_slot_for_keymap(set1, keymap_a, temp_state_path):
    """Missing samples get new slot, keymap targets that new slot."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {0}
    present = {}

    plan = wavedevice.plan_wave_send(
        [set1], occupied=occupied, state=state, present=present
    )

    assert len(plan.keymaps) == 1
    target_slot = plan.samples[0].target_slot
    assert plan.keymaps[0][0] == target_slot
    assert plan.keymaps[0][1] == keymap_a.payload


def test_plan_wave_send_dense_bases_new_sets(set1, set2, temp_state_path):
    """New sets get dense bases starting from next_waveform."""
    state = wavedevice.DeviceWaveState(
        next_waveform=3, set_bases={}, path=temp_state_path
    )

    plan = wavedevice.plan_wave_send(
        [set1, set2], occupied=set(), state=state, present={}
    )

    # set1 has 1 waveform -> base 3, set2 has 1 waveform -> base 4
    assert plan.base == 3
    assert plan.remaps == {0: 3, 1: 4}
    assert len(plan.panel) == 2
    assert plan.panel[0][0] == 3  # target wave for set1
    assert plan.panel[1][0] == 4  # target wave for set2


def test_plan_wave_send_reuses_existing_base(set1, set2, temp_state_path):
    """Sets with known digest reuse their base from state."""
    state = wavedevice.DeviceWaveState(
        next_waveform=5, set_bases={set1.set_digest: 10}, path=temp_state_path
    )

    plan = wavedevice.plan_wave_send(
        [set1, set2], occupied=set(), state=state, present={}
    )

    # set1 reuses base 10, set2 gets next_waveform (5)
    assert plan.base == 5  # first NEW base
    assert plan.remaps[0] == 10  # set1's waveform
    assert plan.remaps[1] == 5  # set2's waveform


def test_plan_wave_send_refuses_over_63(temp_state_path):
    """Raise WaveDeviceError if more than 63 waveforms would be used."""
    state = wavedevice.DeviceWaveState(
        next_waveform=60, set_bases={}, path=temp_state_path
    )

    # Create a set with 5 waveforms
    samples = tuple(
        FakeStoredSample(digest=f"d{i}" + "0" * 60, number=i) for i in range(5)
    )
    keymaps = {i: FakeStoredKeymap(digest=f"k{i}" + "0" * 60) for i in range(5)}
    waveforms = tuple(
        FakeStoredWaveform(
            number=i, name=f"W{i}", samples=(i,), from_sample=i, to_sample=i
        )
        for i in range(5)
    )
    big_set = FakeStoredWaveSet(
        id=99,
        set_digest="bigset" + "0" * 60,
        source_path="/fake/big.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=samples,
        keymaps=keymaps,
        waveforms=waveforms,
    )

    with pytest.raises(wavedevice.WaveDeviceError, match="exceed 64"):
        wavedevice.plan_wave_send([big_set], occupied=set(), state=state, present={})


def test_plan_wave_send_dedup_samples_across_sets(set1, set3, temp_state_path):
    """Samples shared across sets are deduplicated."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = set()
    present = {}

    plan = wavedevice.plan_wave_send(
        [set1, set3], occupied=occupied, state=state, present=present
    )

    # set1 has sample_a, set3 has sample_a and sample_c
    # sample_a should appear once in planned samples
    digests = [s.sample.digest for s in plan.samples]
    assert len(digests) == 2  # sample_a and sample_c
    assert digests.count(set1.samples[0].digest) == 1


def test_plan_wave_send_dedup_keymaps_across_sets(
    set1, set3, keymap_a, temp_state_path
):
    """Keymaps shared across sets are deduplicated."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = set()
    present = {}

    plan = wavedevice.plan_wave_send(
        [set1, set3], occupied=occupied, state=state, present=present
    )

    # keymap_a appears in both sets, should be planned once
    keymap_payloads = [k[1] for k in plan.keymaps]
    assert keymap_payloads.count(keymap_a.payload) == 1


def test_plan_wave_send_panel_rows(set1, set2, temp_state_path):
    """Panel rows contain target wave, name, from, to."""
    state = wavedevice.DeviceWaveState(
        next_waveform=7, set_bases={}, path=temp_state_path
    )

    plan = wavedevice.plan_wave_send(
        [set1, set2], occupied=set(), state=state, present={}
    )

    assert len(plan.panel) == 2
    # (target_wave, name, from_sample, to_sample)
    assert plan.panel[0] == (7, "Wave0", 0, 0)
    assert plan.panel[1] == (8, "Wave1", 1, 1)


def test_plan_wave_send_set_digests_order(set1, set2, set3, temp_state_path):
    """set_digests in plan matches input order."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    plan = wavedevice.plan_wave_send(
        [set2, set1, set3], occupied=set(), state=state, present={}
    )
    assert list(plan.set_digests) == [set2.set_digest, set1.set_digest, set3.set_digest]


def test_plan_wave_send_base_is_first_new_base(set1, set2, temp_state_path):
    """base field is the first newly allocated base (or 0)."""
    state = wavedevice.DeviceWaveState(
        next_waveform=5, set_bases={set1.set_digest: 10}, path=temp_state_path
    )

    plan = wavedevice.plan_wave_send(
        [set1, set2], occupied=set(), state=state, present={}
    )
    assert plan.base == 5  # set2 is new, gets base 5


def test_plan_wave_send_base_zero_when_all_reused(set1, temp_state_path):
    """base is 0 when all sets reuse existing bases."""
    state = wavedevice.DeviceWaveState(
        next_waveform=0, set_bases={set1.set_digest: 10}, path=temp_state_path
    )

    plan = wavedevice.plan_wave_send([set1], occupied=set(), state=state, present={})
    assert plan.base == 0


# ---------------------------------------------------------------------------
# Tests for remap_voice_payload
# ---------------------------------------------------------------------------


def test_remap_voice_payload_user_bank():
    """User bank voice payload gets remapped."""
    # Create a voice payload with bank=3 (user), wave=5
    payload = bytearray(206)
    payload[sampleplan.VOICE_WAVE_BANK_OFFSET] = sampleplan.VOICE_WAVE_USER_BANK
    payload[sampleplan.VOICE_WAVE_NUMBER_OFFSET] = 0
    payload[sampleplan.VOICE_WAVE_NUMBER_OFFSET + 1] = 5

    remaps = {5: 12}
    result = wavedevice.remap_voice_payload(bytes(payload), remaps)

    assert result[sampleplan.VOICE_WAVE_BANK_OFFSET] == sampleplan.VOICE_WAVE_USER_BANK
    assert result[sampleplan.VOICE_WAVE_NUMBER_OFFSET] == 0
    assert result[sampleplan.VOICE_WAVE_NUMBER_OFFSET + 1] == 12


def test_remap_voice_payload_non_user_bank():
    """Non-user bank payloads are unchanged."""
    payload = bytearray(206)
    payload[sampleplan.VOICE_WAVE_BANK_OFFSET] = 0  # pre1
    payload[sampleplan.VOICE_WAVE_NUMBER_OFFSET] = 0
    payload[sampleplan.VOICE_WAVE_NUMBER_OFFSET + 1] = 5

    remaps = {5: 12}
    result = wavedevice.remap_voice_payload(bytes(payload), remaps)

    assert result == bytes(payload)


def test_remap_voice_payload_unmapped():
    """User bank payload with unmapped wave is unchanged."""
    payload = bytearray(206)
    payload[sampleplan.VOICE_WAVE_BANK_OFFSET] = sampleplan.VOICE_WAVE_USER_BANK
    payload[sampleplan.VOICE_WAVE_NUMBER_OFFSET] = 0
    payload[sampleplan.VOICE_WAVE_NUMBER_OFFSET + 1] = 5

    remaps = {6: 12}  # different source wave
    result = wavedevice.remap_voice_payload(bytes(payload), remaps)

    assert result == bytes(payload)


def test_remap_voice_payload_malformed():
    """Malformed payload is returned unchanged."""
    payload = b"short"
    remaps = {5: 12}
    result = wavedevice.remap_voice_payload(payload, remaps)
    assert result == payload


# ---------------------------------------------------------------------------
# Tests for commit_wave_state
# ---------------------------------------------------------------------------


def test_commit_wave_state_updates_bases(set1, set2, temp_state_path):
    """commit updates set_bases and next_waveform."""
    state = wavedevice.DeviceWaveState(
        next_waveform=3, set_bases={}, path=temp_state_path
    )

    plan = wavedevice.plan_wave_send(
        [set1, set2], occupied=set(), state=state, present={}
    )
    new_state = wavedevice.commit_wave_state(state, plan)

    assert new_state.set_bases[set1.set_digest] == 3
    assert new_state.set_bases[set2.set_digest] == 4
    assert new_state.next_waveform == 5
    assert new_state.path == temp_state_path


def test_commit_wave_state_preserves_existing_bases(set1, set2, temp_state_path):
    """Existing set_bases are preserved and updated."""
    state = wavedevice.DeviceWaveState(
        next_waveform=5,
        set_bases={set1.set_digest: 10, "other": 20},
        path=temp_state_path,
    )

    plan = wavedevice.plan_wave_send(
        [set1, set2], occupied=set(), state=state, present={}
    )
    new_state = wavedevice.commit_wave_state(state, plan)

    assert new_state.set_bases[set1.set_digest] == 10  # unchanged
    assert new_state.set_bases[set2.set_digest] == 5  # new
    assert new_state.set_bases["other"] == 20  # preserved
    # next_waveform = max(5, 10+1, 5+1) = 11
    assert new_state.next_waveform == 11


def test_commit_wave_state_saves_to_disk(set1, temp_state_path):
    """New state is saved to disk."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    plan = wavedevice.plan_wave_send([set1], occupied=set(), state=state, present={})
    new_state = wavedevice.commit_wave_state(state, plan)

    loaded = wavedevice.DeviceWaveState.load(temp_state_path)
    assert loaded.next_waveform == new_state.next_waveform
    assert loaded.set_bases == new_state.set_bases


def test_commit_wave_state_max_next_waveform(set1, set2, temp_state_path):
    """next_waveform advances to max of current and base+count."""
    state = wavedevice.DeviceWaveState(
        next_waveform=10, set_bases={}, path=temp_state_path
    )

    plan = wavedevice.plan_wave_send(
        [set1, set2], occupied=set(), state=state, present={}
    )
    new_state = wavedevice.commit_wave_state(state, plan)

    # set1 base=10, count=1 -> 11; set2 base=11, count=1 -> 12
    # max(10, 11, 12) = 12
    assert new_state.next_waveform == 12


# ---------------------------------------------------------------------------
# Tests for waveform_count helper
# ---------------------------------------------------------------------------


def test_waveform_count(set1, set3):
    """waveform_count returns number of waveforms in set."""
    assert wavedevice._waveform_count(set1) == 1
    assert wavedevice._waveform_count(set3) == 2


# ---------------------------------------------------------------------------
# Integration-style test: full round trip
# ---------------------------------------------------------------------------


def test_full_plan_commit_round_trip(set1, set2, temp_state_path):
    """Full cycle: plan -> commit -> load -> plan again reuses bases."""
    # Create a third set with non-overlapping source wave numbers
    sample_c = FakeStoredSample(digest="cccc" + "0" * 60, number=10, pcm=b"C" * 200)
    keymap_c = FakeStoredKeymap(digest="kccc" + "0" * 60)
    set3 = FakeStoredWaveSet(
        id=3,
        set_digest="set3" + "0" * 60,
        source_path="/fake/set3.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(sample_c,),
        keymaps={10: keymap_c},
        waveforms=(
            FakeStoredWaveform(
                number=10, name="Wave10", samples=(10,), from_sample=10, to_sample=10
            ),
        ),
    )

    # Initial state
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {0, 1}
    present = {}

    # First plan and commit
    plan1 = wavedevice.plan_wave_send(
        [set1, set2, set3], occupied=occupied, state=state, present=present
    )
    state1 = wavedevice.commit_wave_state(state, plan1)

    # Load fresh and plan again
    state2 = wavedevice.DeviceWaveState.load(temp_state_path)
    plan2 = wavedevice.plan_wave_send(
        [set1, set2, set3], occupied=occupied, state=state2, present=present
    )

    # All sets should reuse their bases
    assert plan2.base == 0  # no new bases
    # Check bases are reused via panel rows
    base1 = state1.set_bases[set1.set_digest]
    base2 = state1.set_bases[set2.set_digest]
    base3 = state1.set_bases[set3.set_digest]
    assert plan2.panel[0][0] == base1  # set1's waveform target
    assert plan2.panel[1][0] == base2  # set2's waveform target
    assert plan2.panel[2][0] == base3  # set3's waveform target


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_plan_wave_send_empty_sets(temp_state_path):
    """Empty sets list produces empty plan."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    plan = wavedevice.plan_wave_send([], occupied=set(), state=state, present={})

    assert plan.samples == ()
    assert plan.keymaps == ()
    assert plan.remaps == {}
    assert plan.panel == ()
    assert plan.base == 0
    assert plan.set_digests == ()


def test_plan_wave_send_set_with_no_waveforms(temp_state_path):
    """Set with zero waveforms contributes nothing to plan."""
    empty_set = FakeStoredWaveSet(
        id=1,
        set_digest="empty" + "0" * 60,
        source_path="/fake/empty.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(),
        keymaps={},
        waveforms=(),
    )
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    plan = wavedevice.plan_wave_send(
        [empty_set], occupied=set(), state=state, present={}
    )

    assert plan.samples == ()
    assert plan.keymaps == ()
    assert plan.remaps == {}
    assert plan.panel == ()
    assert plan.base == 0
    assert plan.set_digests == ("empty" + "0" * 60,)


def test_plan_wave_send_sample_without_keymap(set1, temp_state_path):
    """Sample without keymap still gets planned for send, no keymap entry."""
    # Remove keymap from set1
    set_no_keymap = FakeStoredWaveSet(
        id=set1.id,
        set_digest=set1.set_digest,
        source_path=set1.source_path,
        source_container=set1.source_container,
        panel_assignment=set1.panel_assignment,
        samples=set1.samples,
        keymaps={},  # no keymaps
        waveforms=set1.waveforms,
    )
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    plan = wavedevice.plan_wave_send(
        [set_no_keymap], occupied=set(), state=state, present={}
    )

    assert len(plan.samples) == 1
    assert len(plan.keymaps) == 0


def test_plan_wave_send_keymap_without_sample(keymap_a, waveform_0, temp_state_path):
    """Keymap for non-existent sample is ignored."""
    set_orphan_keymap = FakeStoredWaveSet(
        id=1,
        set_digest="orphan" + "0" * 60,
        source_path="/fake/orphan.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(),  # no samples
        keymaps={0: keymap_a},  # but has keymap for sample 0
        waveforms=(waveform_0,),
    )
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    plan = wavedevice.plan_wave_send(
        [set_orphan_keymap], occupied=set(), state=state, present={}
    )

    assert len(plan.samples) == 0
    assert len(plan.keymaps) == 0  # keymap ignored because no sample


# ---------------------------------------------------------------------------
# Regression tests: shared PCM and set assignment recording
# ---------------------------------------------------------------------------


def _shared_pcm_set() -> FakeStoredWaveSet:
    """Two waveforms referencing distinct sample numbers with identical PCM."""
    sample_x = FakeStoredSample(digest="x" + "0" * 63, number=0)
    sample_y = FakeStoredSample(digest="y" + "0" * 63, number=1)
    return FakeStoredWaveSet(
        id=7,
        set_digest="shared" + "0" * 57,
        source_path="/fake/shared.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(sample_x, sample_y),
        keymaps={
            0: FakeStoredKeymap(digest="kx" + "0" * 62),
            1: FakeStoredKeymap(digest="ky" + "0" * 62),
        },
        waveforms=(
            FakeStoredWaveform(
                number=0, name="First", samples=(0,), from_sample=0, to_sample=0
            ),
            FakeStoredWaveform(
                number=1, name="Second", samples=(1,), from_sample=1, to_sample=1
            ),
        ),
    )


def test_plan_wave_send_shared_pcm_keeps_both_waveforms(temp_state_path):
    """Identical PCM under two waveforms sends one sample but keeps both waves."""
    wave_set = _shared_pcm_set()
    state = wavedevice.DeviceWaveState.load(temp_state_path)

    plan = wavedevice.plan_wave_send(
        [wave_set], occupied=set(), state=state, present={}
    )

    # One device slot, because the PCM is byte-identical.
    assert len(plan.samples) == 1
    assert plan.samples[0].source_waves == (0, 1)
    # Both waveforms still need their own panel assignment.
    assert [row[0] for row in plan.panel] == [0, 1]


def test_plan_wave_send_shared_pcm_writes_keymap_once(temp_state_path):
    """Two source numbers sharing a target slot write that keymap once."""
    wave_set = _shared_pcm_set()
    state = wavedevice.DeviceWaveState.load(temp_state_path)

    plan = wavedevice.plan_wave_send(
        [wave_set], occupied=set(), state=state, present={}
    )

    slots = [slot for slot, _payload in plan.keymaps]
    assert len(slots) == 1
    assert slots == [plan.samples[0].target_slot]


def test_plan_wave_send_records_set_assignments(set1, set2, temp_state_path):
    """The planner records (digest, base, count) for the commit step."""
    state = wavedevice.DeviceWaveState(
        next_waveform=3, set_bases={}, path=temp_state_path
    )

    plan = wavedevice.plan_wave_send(
        [set1, set2], occupied=set(), state=state, present={}
    )

    assert plan.set_assignments == (
        (set1.set_digest, 3, 1),
        (set2.set_digest, 4, 1),
    )


def test_commit_wave_state_reused_base_below_new_set(set1, set2, temp_state_path):
    """A reused base below a newly allocated one commits to the right set."""
    state = wavedevice.DeviceWaveState(
        next_waveform=0,
        set_bases={set2.set_digest: 5},
        path=temp_state_path,
    )

    plan = wavedevice.plan_wave_send(
        [set1, set2], occupied=set(), state=state, present={}
    )
    # set1 is new (base 0), set2 reuses base 5: the panel order is not sorted
    # by target wave, so the commit must use the recorded assignments.
    assert [row[0] for row in plan.panel] == [0, 5]

    new_state = wavedevice.commit_wave_state(state, plan)

    assert new_state.set_bases[set1.set_digest] == 0
    assert new_state.set_bases[set2.set_digest] == 5
    assert new_state.next_waveform == 6


def test_commit_wave_state_falls_back_to_panel_rows(set1, temp_state_path):
    """A hand-built plan without assignments still commits from panel rows."""
    plan = wavedevice.PlannedWaveSend(
        samples=(),
        keymaps=(),
        remaps={},
        panel=((4, "Wave0", 0, 0),),
        base=4,
        set_digests=(set1.set_digest,),
    )
    state = wavedevice.DeviceWaveState(
        next_waveform=0, set_bases={}, path=temp_state_path
    )

    new_state = wavedevice.commit_wave_state(state, plan)

    assert new_state.set_bases[set1.set_digest] == 4
    assert new_state.next_waveform == 5


# ---------------------------------------------------------------------------
# Regression tests: PCM shared by samples with different keymaps
# ---------------------------------------------------------------------------


def test_plan_wave_send_duplicates_pcm_for_different_keymaps(temp_state_path):
    """Same PCM with different keymaps gets a slot and keymap each."""
    set_dup = FakeStoredWaveSet(
        id=11,
        set_digest="dup" + "0" * 60,
        source_path="/fake/dup.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(
            FakeStoredSample(digest="x" + "0" * 63, number=0),
            FakeStoredSample(digest="y" + "0" * 63, number=1),
        ),
        keymaps={
            0: FakeStoredKeymap(digest="k0" + "0" * 62, payload=b"K" * 24),
            1: FakeStoredKeymap(digest="k1" + "0" * 62, payload=b"M" * 24),
        },
        waveforms=(
            FakeStoredWaveform(
                number=0, name="Wave0", samples=(0,), from_sample=0, to_sample=0
            ),
            FakeStoredWaveform(
                number=1, name="Wave1", samples=(1,), from_sample=1, to_sample=1
            ),
        ),
    )
    state = wavedevice.DeviceWaveState.load(temp_state_path)

    plan = wavedevice.plan_wave_send([set_dup], occupied=set(), state=state, present={})

    assert len(plan.samples) == 2
    assert len({entry.target_slot for entry in plan.samples}) == 2
    assert len(plan.keymaps) == 2
    assert {payload for _slot, payload in plan.keymaps} == {b"K" * 24, b"M" * 24}


def test_plan_wave_send_identical_pcm_and_keymap_still_shared(temp_state_path):
    """Same PCM and same keymap still share one slot and one keymap."""
    set_dup = FakeStoredWaveSet(
        id=12,
        set_digest="same" + "0" * 60,
        source_path="/fake/same.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(
            FakeStoredSample(digest="x" + "0" * 63, number=0),
            FakeStoredSample(digest="y" + "0" * 63, number=1),
        ),
        keymaps={
            0: FakeStoredKeymap(digest="k" + "0" * 63, payload=b"K" * 24),
            1: FakeStoredKeymap(digest="k" + "0" * 63, payload=b"K" * 24),
        },
        waveforms=(
            FakeStoredWaveform(
                number=0, name="Wave0", samples=(0,), from_sample=0, to_sample=0
            ),
            FakeStoredWaveform(
                number=1, name="Wave1", samples=(1,), from_sample=1, to_sample=1
            ),
        ),
    )
    state = wavedevice.DeviceWaveState.load(temp_state_path)

    plan = wavedevice.plan_wave_send([set_dup], occupied=set(), state=state, present={})

    assert len(plan.samples) == 1
    assert len(plan.keymaps) == 1


def test_plan_wave_send_does_not_reuse_present_slot_for_split_keymaps(temp_state_path):
    """Two keymaps for one PCM digest must not overwrite a shared present slot."""
    sample = FakeStoredSample(digest="x" + "0" * 63, number=0)
    set_dup = FakeStoredWaveSet(
        id=13,
        set_digest="present" + "0" * 56,
        source_path="/fake/present.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(sample, FakeStoredSample(digest="y" + "0" * 63, number=1)),
        keymaps={
            0: FakeStoredKeymap(digest="k0" + "0" * 62, payload=b"K" * 24),
            1: FakeStoredKeymap(digest="k1" + "0" * 62, payload=b"M" * 24),
        },
        waveforms=(
            FakeStoredWaveform(
                number=0, name="Wave0", samples=(0,), from_sample=0, to_sample=0
            ),
            FakeStoredWaveform(
                number=1, name="Wave1", samples=(1,), from_sample=1, to_sample=1
            ),
        ),
    )
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    digest = wavedevice._sample_digest(sample)

    plan = wavedevice.plan_wave_send(
        [set_dup], occupied={9}, state=state, present={digest: 9}
    )

    assert all(entry.target_slot != 9 for entry in plan.samples)
    assert len(plan.samples) == 2


def test_plan_wave_send_records_source_wave_sets(temp_state_path):
    """source_wave_sets names the set and waveform, not just the number."""
    wave_set = _shared_pcm_set()
    state = wavedevice.DeviceWaveState.load(temp_state_path)

    plan = wavedevice.plan_wave_send(
        [wave_set], occupied=set(), state=state, present={}
    )

    assert plan.samples[0].source_wave_sets == (
        (wave_set.set_digest, 0),
        (wave_set.set_digest, 1),
    )


def test_plan_wave_send_keeps_per_set_remaps(temp_state_path):
    """Two sets that reuse wave 0 keep separate remap maps."""
    sample_a = FakeStoredSample(digest="a" + "0" * 63, number=0)
    sample_b = FakeStoredSample(digest="b" + "0" * 63, number=0)
    wave = FakeStoredWaveform(
        number=0, name="W0", samples=(0,), from_sample=0, to_sample=0
    )
    set_a = FakeStoredWaveSet(
        id=20,
        set_digest="seta" + "0" * 60,
        source_path="/fake/a.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(sample_a,),
        keymaps={0: FakeStoredKeymap(digest="ka" + "0" * 62)},
        waveforms=(wave,),
    )
    set_b = FakeStoredWaveSet(
        id=21,
        set_digest="setb" + "0" * 60,
        source_path="/fake/b.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(sample_b,),
        keymaps={0: FakeStoredKeymap(digest="kb" + "0" * 62)},
        waveforms=(wave,),
    )
    state = wavedevice.DeviceWaveState.load(temp_state_path)

    plan = wavedevice.plan_wave_send(
        [set_a, set_b], occupied=set(), state=state, present={}
    )

    assert plan.remaps_by_set[set_a.set_digest] == {0: 0}
    assert plan.remaps_by_set[set_b.set_digest] == {0: 1}
    assert plan.remap_for_set(set_a.set_digest) != plan.remap_for_set(set_b.set_digest)


def test_plan_wave_send_shared_pcm_same_wave_number_keeps_both_set_pairs(
    temp_state_path,
):
    """Two sets sharing identical PCM/keymap and wave 0 keep both (set, wave) pairs."""
    pcm = b"S" * 200
    keymap_payload = b"K" * 24
    sample_a = FakeStoredSample(digest="samea" + "0" * 59, number=0, pcm=pcm)
    sample_b = FakeStoredSample(digest="sameb" + "0" * 59, number=0, pcm=pcm)
    wave = FakeStoredWaveform(
        number=0, name="W0", samples=(0,), from_sample=0, to_sample=0
    )
    set_a = FakeStoredWaveSet(
        id=30,
        set_digest="seta" + "0" * 60,
        source_path="/fake/a.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(sample_a,),
        keymaps={0: FakeStoredKeymap(digest="ka" + "0" * 62, payload=keymap_payload)},
        waveforms=(wave,),
    )
    set_b = FakeStoredWaveSet(
        id=31,
        set_digest="setb" + "0" * 60,
        source_path="/fake/b.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(sample_b,),
        keymaps={0: FakeStoredKeymap(digest="kb" + "0" * 62, payload=keymap_payload)},
        waveforms=(wave,),
    )
    state = wavedevice.DeviceWaveState.load(temp_state_path)

    plan = wavedevice.plan_wave_send(
        [set_a, set_b], occupied=set(), state=state, present={}
    )

    assert len(plan.samples) == 1
    entry = plan.samples[0]
    assert entry.source_wave_sets == (
        (set_a.set_digest, 0),
        (set_b.set_digest, 0),
    )
    assert entry.source_waves == (0,)
    assert plan.remaps_by_set[set_a.set_digest] == {0: 0}
    assert plan.remaps_by_set[set_b.set_digest] == {0: 1}


# ---------------------------------------------------------------------------
# Tests for present_keymaps compatibility (bug fix)
# ---------------------------------------------------------------------------


def _make_keymap(payload: bytes):
    """Helper to parse a keymap payload using wvall."""
    from tg500 import wvall

    return wvall.parse_keymap_payload(payload)


@pytest.fixture
def keymap_24_a() -> FakeStoredKeymap:
    """Keymap with 24-byte payload 'K' * 24."""
    return FakeStoredKeymap(digest="kaaa" + "0" * 60, payload=b"K" * 24)


@pytest.fixture
def keymap_24_b() -> FakeStoredKeymap:
    """Keymap with 24-byte payload 'M' * 24."""
    return FakeStoredKeymap(digest="kbbb" + "0" * 60, payload=b"M" * 24)


@pytest.fixture
def set_with_keymap_a(sample_a, keymap_24_a, waveform_0) -> FakeStoredWaveSet:
    """Set with sample_a and keymap_24_a."""
    return FakeStoredWaveSet(
        id=1,
        set_digest="seta" + "0" * 60,
        source_path="/fake/seta.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(sample_a,),
        keymaps={0: keymap_24_a},
        waveforms=(waveform_0,),
    )


@pytest.fixture
def set_with_keymap_b(sample_a, keymap_24_b, waveform_0) -> FakeStoredWaveSet:
    """Set with sample_a (same PCM) but keymap_24_b."""
    return FakeStoredWaveSet(
        id=2,
        set_digest="setb" + "0" * 60,
        source_path="/fake/setb.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(sample_a,),  # same PCM as sample_a
        keymaps={0: keymap_24_b},
        waveforms=(waveform_0,),
    )


@pytest.fixture
def set_without_keymap(sample_a, waveform_0) -> FakeStoredWaveSet:
    """Set with sample_a but no keymap."""
    return FakeStoredWaveSet(
        id=3,
        set_digest="setc" + "0" * 60,
        source_path="/fake/setc.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(sample_a,),
        keymaps={},
        waveforms=(waveform_0,),
    )


def test_plan_wave_send_reuses_present_slot_when_keymaps_match(
    set_with_keymap_a, keymap_24_a, temp_state_path
):
    """Matching present keymap allows slot reuse."""
    from tg500 import wvall

    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {0}
    sample_a = set_with_keymap_a.samples[0]
    digest = wavedevice._sample_digest(sample_a)
    # Present slot 5 has the same keymap as required
    present = {digest: 5}
    present_keymaps = {digest: wvall.parse_keymap_payload(keymap_24_a.payload)}

    plan = wavedevice.plan_wave_send(
        [set_with_keymap_a],
        occupied=occupied,
        state=state,
        present=present,
        present_keymaps=present_keymaps,
    )

    # Should reuse slot 5
    assert len(plan.samples) == 1
    assert plan.samples[0].target_slot == 5


def test_plan_wave_send_allocates_fresh_slot_when_keymaps_mismatch(
    set_with_keymap_a, keymap_24_b, temp_state_path
):
    """Mismatched present keymap forces fresh slot allocation."""
    from tg500 import wvall

    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {0}
    sample_a = set_with_keymap_a.samples[0]
    digest = wavedevice._sample_digest(sample_a)
    # Present slot 5 has a DIFFERENT keymap (K48 vs K72 scenario)
    different_keymap = wvall.parse_keymap_payload(keymap_24_b.payload)
    present = {digest: 5}
    present_keymaps = {digest: different_keymap}

    plan = wavedevice.plan_wave_send(
        [set_with_keymap_a],
        occupied=occupied,
        state=state,
        present=present,
        present_keymaps=present_keymaps,
    )

    # Should NOT reuse slot 5, should allocate fresh slot
    assert len(plan.samples) == 1
    assert plan.samples[0].target_slot != 5
    assert plan.samples[0].target_slot not in occupied


def test_plan_wave_send_reuses_when_both_keymaps_none(
    set_without_keymap, temp_state_path
):
    """Present None keymap and required None keymap -> reuses."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {0}
    sample_a = set_without_keymap.samples[0]
    digest = wavedevice._sample_digest(sample_a)
    present = {digest: 5}
    present_keymaps = {digest: None}  # explicitly None

    plan = wavedevice.plan_wave_send(
        [set_without_keymap],
        occupied=occupied,
        state=state,
        present=present,
        present_keymaps=present_keymaps,
    )

    # Should reuse slot 5
    assert len(plan.samples) == 1
    assert plan.samples[0].target_slot == 5


def test_plan_wave_send_fresh_slot_when_required_keymap_present_none(
    set_with_keymap_a, temp_state_path
):
    """Required keymap but present keymap is None -> fresh slot."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {0}
    sample_a = set_with_keymap_a.samples[0]
    digest = wavedevice._sample_digest(sample_a)
    present = {digest: 5}
    present_keymaps = {digest: None}  # present slot has no keymap

    plan = wavedevice.plan_wave_send(
        [set_with_keymap_a],
        occupied=occupied,
        state=state,
        present=present,
        present_keymaps=present_keymaps,
    )

    # Should NOT reuse slot 5
    assert len(plan.samples) == 1
    assert plan.samples[0].target_slot != 5
    assert plan.samples[0].target_slot not in occupied


def test_plan_wave_send_malformed_keymap_payload_raises(temp_state_path):
    """Malformed keymap payload raises WaveDeviceError."""
    from tg500 import wvall

    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {0}
    # Create a sample with invalid keymap payload (too short)
    sample_bad = FakeStoredSample(digest="bad" + "0" * 61, number=0, pcm=b"X" * 200)
    set_bad = FakeStoredWaveSet(
        id=1,
        set_digest="badset" + "0" * 58,
        source_path="/fake/bad.g01",
        source_container="Disk1",
        panel_assignment="unknown",
        samples=(sample_bad,),
        keymaps={0: FakeStoredKeymap(digest="kbad" + "0" * 60, payload=b"short")},
        waveforms=(
            FakeStoredWaveform(
                number=0, name="Wave0", samples=(0,), from_sample=0, to_sample=0
            ),
        ),
    )
    digest = wavedevice._sample_digest(sample_bad)
    present = {digest: 5}
    present_keymaps = {digest: wvall.parse_keymap_payload(b"K" * 24)}

    with pytest.raises(wavedevice.WaveDeviceError, match="malformed keymap payload"):
        wavedevice.plan_wave_send(
            [set_bad],
            occupied=occupied,
            state=state,
            present=present,
            present_keymaps=present_keymaps,
        )


def test_plan_wave_send_without_present_keymaps_keeps_old_behavior(
    set_with_keymap_a, temp_state_path
):
    """When present_keymaps is None, old behavior is preserved (reuses slot)."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {0}
    sample_a = set_with_keymap_a.samples[0]
    digest = wavedevice._sample_digest(sample_a)
    present = {digest: 5}
    # present_keymaps not provided (None)

    plan = wavedevice.plan_wave_send(
        [set_with_keymap_a], occupied=occupied, state=state, present=present
    )

    # Old behavior: reuses slot based only on PCM digest
    assert len(plan.samples) == 1
    assert plan.samples[0].target_slot == 5


def test_planned_wave_sample_reused_true_for_present_slot(
    set_with_keymap_a, keymap_24_a, temp_state_path
):
    """A reused present sample is marked reused=True."""
    from tg500 import wvall

    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {0}
    sample_a = set_with_keymap_a.samples[0]
    digest = wavedevice._sample_digest(sample_a)
    # Present slot 5 has the same keymap as required
    present = {digest: 5}
    present_keymaps = {digest: wvall.parse_keymap_payload(keymap_24_a.payload)}

    plan = wavedevice.plan_wave_send(
        [set_with_keymap_a],
        occupied=occupied,
        state=state,
        present=present,
        present_keymaps=present_keymaps,
    )

    # Should reuse slot 5 and mark it reused=True
    assert len(plan.samples) == 1
    assert plan.samples[0].target_slot == 5
    assert plan.samples[0].reused is True


def test_planned_wave_sample_reused_false_for_fresh_allocation(
    set_with_keymap_a, temp_state_path
):
    """A fresh allocation is marked reused=False."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {0}
    present = {}
    present_keymaps = {}

    plan = wavedevice.plan_wave_send(
        [set_with_keymap_a],
        occupied=occupied,
        state=state,
        present=present,
        present_keymaps=present_keymaps,
    )

    # Should allocate fresh slot and mark it reused=False
    assert len(plan.samples) == 1
    assert plan.samples[0].target_slot not in occupied
    assert plan.samples[0].reused is False


def test_planned_wave_sample_reused_false_when_keymap_mismatch(
    set_with_keymap_a, keymap_24_b, temp_state_path
):
    """Mismatched present keymap forces fresh slot (reused=False)."""
    from tg500 import wvall

    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {0}
    sample_a = set_with_keymap_a.samples[0]
    digest = wavedevice._sample_digest(sample_a)
    # Present slot 5 has a DIFFERENT keymap
    different_keymap = wvall.parse_keymap_payload(keymap_24_b.payload)
    present = {digest: 5}
    present_keymaps = {digest: different_keymap}

    plan = wavedevice.plan_wave_send(
        [set_with_keymap_a],
        occupied=occupied,
        state=state,
        present=present,
        present_keymaps=present_keymaps,
    )

    # Should NOT reuse slot 5, should allocate fresh slot marked reused=False
    assert len(plan.samples) == 1
    assert plan.samples[0].target_slot != 5
    assert plan.samples[0].target_slot not in occupied
    assert plan.samples[0].reused is False


def test_planned_wave_sample_reused_false_when_required_keymap_present_none(
    set_with_keymap_a, temp_state_path
):
    """Required keymap but present keymap is None -> fresh slot (reused=False)."""
    state = wavedevice.DeviceWaveState.load(temp_state_path)
    occupied = {0}
    sample_a = set_with_keymap_a.samples[0]
    digest = wavedevice._sample_digest(sample_a)
    present = {digest: 5}
    present_keymaps = {digest: None}  # present slot has no keymap

    plan = wavedevice.plan_wave_send(
        [set_with_keymap_a],
        occupied=occupied,
        state=state,
        present=present,
        present_keymaps=present_keymaps,
    )

    # Should NOT reuse slot 5, should allocate fresh slot marked reused=False
    assert len(plan.samples) == 1
    assert plan.samples[0].target_slot != 5
    assert plan.samples[0].target_slot not in occupied
    assert plan.samples[0].reused is False


def test_planned_wave_sample_hand_built_default_reused_false(temp_state_path):
    """Hand-built PlannedWaveSample defaults reused=False."""
    sample = FakeStoredSample(digest="hand" + "0" * 60, number=0)
    entry = wavedevice.PlannedWaveSample(
        sample=sample, target_slot=3, source_waves=(0,)
    )
    assert entry.reused is False
    # Explicit True still works
    entry_true = wavedevice.PlannedWaveSample(
        sample=sample, target_slot=3, source_waves=(0,), reused=True
    )
    assert entry_true.reused is True
