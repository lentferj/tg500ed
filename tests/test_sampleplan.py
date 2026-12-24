# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""The sample-import plan manifest: dataclasses, JSON and device inventory."""

from __future__ import annotations

import dataclasses
import json
import types

import pytest
from fake_midi import FakeTransport

from tg500 import bundle, dumps, messages, model, sampleplan, sds, wvall


def _sample(
    number: int = 0, *, low: int = 1, high: int = 71, org: int = 48
) -> wvall.Sample:
    return wvall.Sample(
        index=number,
        original_key=org,
        low_key=low,
        high_key=high,
        base=0,
        loop_start=0,
        loop_end=100,
        frames=100,
        raw=b"\x00" * 30,
    )


def _payload(number: int, *, mapped: bool) -> bytes:
    if not mapped:
        return bytes(24)
    return wvall.keymap_payload(_sample(number), volume=0)


def _empty_frames() -> list[bytes]:
    return [messages.bulk_dump(15, "0040SA", 0, n, bytes(24)) for n in range(64)]


def _mapped_frames() -> list[bytes]:
    return [
        messages.bulk_dump(
            15, "0040SA", 0, number, _payload(number, mapped=number == 0)
        )
        for number in range(64)
    ]


class _FakeDevice:
    """A device-like reader for the read-only sample inventory."""

    device_number = 15

    def __init__(
        self,
        frames: list[bytes],
        *,
        transport: FakeTransport | None = None,
        fail_numbers: frozenset[int] = frozenset(),
    ) -> None:
        self.timeout = 2.0
        self.transport = transport if transport is not None else FakeTransport()
        self.frames = frames
        self.fail_numbers = fail_numbers
        self.requests: list[tuple[str, int, int]] = []

    def read_bulk_frame(self, fmt: str, mt: int, mn: int) -> bytes:
        self.requests.append((fmt, mt, mn))
        if mn in self.fail_numbers:
            raise RuntimeError(f"sample {mn}: read failed")
        return self.frames[mn]


class _BareDevice:
    """A device-shaped object with a bulk reader but no transport."""

    timeout = 2.0

    def read_bulk_frame(self, fmt: str, mt: int, mn: int) -> bytes:
        del fmt, mt, mn
        return bytes(24)


class _ProbeTransport(FakeTransport):
    """A FakeTransport answering one SDS dump request with a canned header."""

    def __init__(self, header: bytes) -> None:
        super().__init__()
        self._header = header

    def send(self, frame: bytes) -> None:
        super().send(frame)
        if len(frame) == 7 and frame[3] == sds.SDS_DUMP_REQUEST:
            self.enqueue(self._header)


def test_default_manifest_is_unknown_and_empty() -> None:
    manifest = sampleplan.Manifest()
    assert manifest.waveforms == ()
    assert manifest.samples == ()
    assert manifest.provenance == {}
    assert manifest.panel_assignment == sampleplan.PANEL_ASSIGNMENT_UNKNOWN
    assert manifest.panel_assignment == "unknown"


def test_sample_slot_defaults_are_cheap() -> None:
    slot = sampleplan.SampleSlot(number=7)
    assert slot.occupied is False
    assert slot.name == ""
    assert slot.rate is None
    assert slot.frames == 0
    assert slot.loop_start == 0
    assert slot.loop_end == 0
    assert slot.loop_type == 0
    assert slot.keymap is None


def test_sample_slot_seconds_divides_frames_by_rate() -> None:
    assert sampleplan.SampleSlot(number=0, rate=100.0, frames=10).seconds == 0.1
    assert sampleplan.SampleSlot(number=0).seconds == 0.0
    assert sampleplan.SampleSlot(number=0, rate=None, frames=10).seconds == 0.0


def test_waveform_plan_samples_is_a_tuple() -> None:
    assert sampleplan.WaveformPlan(number=1, name="Kick").samples == ()
    assert isinstance(sampleplan.WaveformPlan(number=1, name="Kick").samples, tuple)
    group = sampleplan.WaveformPlan(
        number=2, name="Pad", samples=(0, 1), low_key=1, high_key=36
    )
    assert group.samples == (0, 1)


def test_manifest_json_round_trips_waveforms_samples_and_provenance() -> None:
    manifest = sampleplan.Manifest(
        waveforms=(
            sampleplan.WaveformPlan(
                number=1, name="Kick", samples=(0,), low_key=1, high_key=36
            ),
        ),
        samples=(
            sampleplan.SampleEntry(
                number=0,
                waveform_number=1,
                original_key=36,
                low_key=1,
                high_key=36,
                frames=120,
                loop_start=10,
                loop_end=100,
            ),
        ),
        provenance={"source": "ambient.g01", "set": "techno"},
        panel_assignment="confirmed",
    )
    restored = sampleplan.Manifest.from_json(manifest.to_json())
    assert restored.waveforms == manifest.waveforms
    assert restored.samples == manifest.samples
    assert restored.provenance == {"source": "ambient.g01", "set": "techno"}
    assert restored.panel_assignment == "confirmed"


def test_manifest_json_writes_schema_version_one() -> None:
    document = json.loads(sampleplan.Manifest().to_json())
    assert document["schema_version"] == sampleplan.MANIFEST_SCHEMA_VERSION
    assert document["schema_version"] == 1


def test_from_json_refuses_schema_version_two() -> None:
    text = json.dumps({"schema_version": 2})
    with pytest.raises(sampleplan.SamplePlanError):
        sampleplan.Manifest.from_json(text)


def test_inventory_reads_every_empty_slot() -> None:
    device = _FakeDevice(_empty_frames())
    slots = sampleplan.inventory(device, first=0, last=63, timeout=0.1)

    assert len(slots) == 64
    assert [slot.number for slot in slots] == list(range(64))
    assert all(slot.occupied is False for slot in slots)
    assert all(slot.keymap is None for slot in slots)
    assert device.timeout == 2.0  # restored after the read


def test_inventory_fills_a_mapped_slot_from_the_sds_probe() -> None:
    header = sds.SampleHeader(
        channel=0,
        number=0,
        bits=16,
        period_ns=22675,
        frames=100,
        loop_start=0,
        loop_end=99,
        loop_type=sds.LOOP_FORWARD,
    )
    device = _FakeDevice(
        _mapped_frames(),
        transport=_ProbeTransport(sds.build_header(header)),
    )
    slots = sampleplan.inventory(device, first=0, last=63, timeout=0.2)

    slot = slots[0]
    assert slot.occupied is True
    assert slot.frames == 100
    assert slot.rate == pytest.approx(1.0e9 / 22675)
    assert slot.loop_start == 0
    assert slot.loop_end == 99
    assert slot.loop_type == sds.LOOP_FORWARD


def test_inventory_tolerates_an_sds_probe_timeout() -> None:
    device = _FakeDevice(_mapped_frames(), transport=FakeTransport())
    slots = sampleplan.inventory(device, first=0, last=63, timeout=0.2)

    slot = slots[0]
    assert slot.keymap is not None
    assert slot.occupied is True
    assert slot.frames == 0
    assert slot.rate is None


def test_inventory_probes_with_the_requested_channel() -> None:
    header = sds.SampleHeader(
        channel=5,
        number=0,
        bits=16,
        period_ns=22675,
        frames=100,
        loop_start=0,
        loop_end=99,
        loop_type=sds.LOOP_FORWARD,
    )
    transport = _ProbeTransport(sds.build_header(header))
    device = _FakeDevice(_mapped_frames(), transport=transport)

    sampleplan.inventory(device, first=0, last=0, timeout=0.2, channel=5)

    assert transport.sent
    assert all(frame[2] == 5 for frame in transport.sent)
    assert any(frame[3] == sds.SDS_DUMP_REQUEST for frame in transport.sent)


def test_inventory_tolerates_a_failing_slot_read() -> None:
    device = _FakeDevice(_empty_frames(), fail_numbers=frozenset({5}))
    slots = sampleplan.inventory(device, first=0, last=63, timeout=0.1)

    assert len(slots) == 64
    assert slots[5].occupied is False
    assert slots[6].occupied is False
    assert device.requests[-1][2] == 63  # reads continued past the failure


def test_inventory_requires_a_read_bulk_frame() -> None:
    with pytest.raises(TypeError):
        sampleplan.inventory(object())


def test_inventory_requires_a_transport() -> None:
    with pytest.raises(TypeError):
        sampleplan.inventory(_BareDevice())


def test_select_free_slots_appends_after_the_occupied_prefix() -> None:
    assert sampleplan.select_free_slots({0, 1, 2}, count=2) == [3, 4]


def test_select_free_slots_takes_free_slots_in_ascending_order() -> None:
    assert sampleplan.select_free_slots(set(), count=3) == [0, 1, 2]


def test_select_free_slots_refuses_when_nothing_is_free() -> None:
    with pytest.raises(sampleplan.SamplePlanError):
        sampleplan.select_free_slots(set(range(64)), count=1)


def test_free_slot_report_names_the_appended_slots() -> None:
    report = sampleplan.free_slot_report({0, 1, 2}, count=2)

    assert "[3, 4]" in report
    assert "61 of 64 slots free" in report


def _hml(value: int) -> bytes:
    return bytes(((value >> 16) & 0x7F, (value >> 8) & 0xFF, value & 0xFF))


def _mlh(value: int) -> bytes:
    return bytes(((value >> 8) & 0xFF, value & 0xFF, (value >> 16) & 0x7F))


def _record(
    org: int,
    *,
    base: int,
    loop_start: int,
    loop_end: int,
    frames: int,
) -> bytes:
    raw = bytearray(wvall.SAMPLE_RECORD_LENGTH)
    raw[0] = 0x17
    raw[1] = 0x55
    raw[2] = org
    raw[4] = 0x10
    raw[5] = 0x28
    raw[7:9] = base.to_bytes(2, "big")
    raw[8:11] = _hml(base + loop_start - 1)
    raw[11:14] = _mlh(base + loop_end)
    raw[14:17] = _hml(base + frames - 1)
    raw[17:30] = bytes.fromhex("0200013f000000283f3fff00")[:13]
    return bytes(raw)


def _image() -> bytes:
    data = bytearray(0x2000)
    data[:9] = b"SY85WVALL"
    for index, name in enumerate((b"Test 1  ", b"Test 2  ")):
        start = wvall.WAVE_NAME_OFFSET + index * wvall.WAVE_NAME_LENGTH
        data[start : start + 8] = name
    data[wvall.SAMPLE_FLAG_OFFSET : wvall.SAMPLE_FLAG_OFFSET + 4] = b"\x03" * 4
    for index, runtime in enumerate(
        (
            wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET,
            wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET + 3 * 30,
        )
    ):
        start = wvall.WAVE_TABLE_OFFSET + index * 2
        data[start : start + 2] = runtime.to_bytes(2, "big")
    records = (
        _record(48, base=0x0000, loop_start=9, loop_end=1359, frames=1500),
        _record(72, base=0x0600, loop_start=229, loop_end=566, frames=660),
        _record(84, base=0x0900, loop_start=185, loop_end=522, frames=540),
        _record(60, base=0x0C00, loop_start=10, loop_end=100, frames=200),
    )
    for index, record in enumerate(records):
        start = wvall.SAMPLE_TABLE_OFFSET + index * wvall.SAMPLE_RECORD_LENGTH
        data[start : start + wvall.SAMPLE_RECORD_LENGTH] = record
    return bytes(data)


def test_manifest_from_image_builds_waveforms_and_samples() -> None:
    manifest = sampleplan.manifest_from_image(
        wvall.parse(_image()), source="ambient.g01"
    )

    assert manifest.provenance == {"source": "ambient.g01"}
    assert manifest.panel_assignment == sampleplan.PANEL_ASSIGNMENT_UNKNOWN
    assert [wave.number for wave in manifest.waveforms] == [0, 1]

    first, second = manifest.waveforms
    assert first.name == "Test 1"
    assert first.samples == (0, 1, 2)
    assert (first.low_key, first.high_key) == (wvall.LOWEST_KEY, wvall.HIGHEST_KEY)
    assert second.name == "Test 2"
    assert second.samples == (3,)
    assert (second.low_key, second.high_key) == (wvall.LOWEST_KEY, wvall.HIGHEST_KEY)

    assert [entry.number for entry in manifest.samples] == [0, 1, 2, 3]
    first_group = manifest.samples[:3]
    assert [entry.waveform_number for entry in first_group] == [0, 0, 0]
    assert [
        (entry.original_key, entry.low_key, entry.high_key, entry.frames)
        for entry in first_group
    ] == [
        (48, wvall.LOWEST_KEY, 71, 1500),
        (72, 72, 83, 660),
        (84, 84, wvall.HIGHEST_KEY, 540),
    ]
    second_entry = manifest.samples[3]
    assert second_entry.waveform_number == 1
    assert (second_entry.original_key, second_entry.low_key, second_entry.high_key) == (
        60,
        wvall.LOWEST_KEY,
        wvall.HIGHEST_KEY,
    )
    assert (
        second_entry.frames,
        second_entry.loop_start,
        second_entry.loop_end,
    ) == (200, 10, 100)


def test_manifest_from_image_json_round_trip() -> None:
    manifest = sampleplan.manifest_from_image(
        wvall.parse(_image()), source="techno.g01"
    )
    restored = sampleplan.Manifest.from_json(manifest.to_json())

    assert restored.waveforms == manifest.waveforms
    assert restored.samples == manifest.samples
    assert restored.provenance == {"source": "techno.g01"}
    assert restored.panel_assignment == "unknown"


def test_manifest_from_image_without_waveforms_is_empty() -> None:
    data = bytearray(0x2000)
    data[:9] = b"SY85WVALL"
    manifest = sampleplan.manifest_from_image(wvall.parse(bytes(data)))

    assert manifest.waveforms == ()
    assert manifest.samples == ()
    assert manifest.panel_assignment == sampleplan.PANEL_ASSIGNMENT_UNKNOWN


def _voice_payload(bank: int = 0, number: int = 0, *, length: int = 206) -> bytes:
    payload = bytearray(length)
    if length > sampleplan.VOICE_WAVE_BANK_OFFSET:
        payload[sampleplan.VOICE_WAVE_BANK_OFFSET] = bank
    if length > sampleplan.VOICE_WAVE_NUMBER_OFFSET:
        payload[sampleplan.VOICE_WAVE_NUMBER_OFFSET] = (number >> 7) & 0x7F
    if length > sampleplan.VOICE_WAVE_NUMBER_OFFSET + 1:
        payload[sampleplan.VOICE_WAVE_NUMBER_OFFSET + 1] = number & 0x7F
    return bytes(payload)


def test_parse_voice_wave_reads_a_preset_voice() -> None:
    wave = sampleplan.parse_voice_wave(_voice_payload(bank=0, number=12))

    assert wave.bank == 0
    assert wave.bank_name == "pre1"
    assert wave.number == 12


def test_parse_voice_wave_reads_a_card_voice() -> None:
    wave = sampleplan.parse_voice_wave(_voice_payload(bank=2, number=7))

    assert wave.bank == 2
    assert wave.bank_name == "card"


def test_parse_voice_wave_reads_a_user_ram_voice() -> None:
    wave = sampleplan.parse_voice_wave(_voice_payload(bank=3, number=7))

    assert wave.bank == 3
    assert wave.bank_name == "int"


def test_parse_voice_wave_reads_a_14_bit_preset_wave_number() -> None:
    wave = sampleplan.parse_voice_wave(_voice_payload(bank=0, number=0x1234))

    assert wave.number == 0x1234
    assert sampleplan.parse_voice_wave(_voice_payload(number=0x3FFF)).number == 0x3FFF


def test_parse_voice_wave_rejects_undocumented_bank_byte_bits() -> None:
    # b0-b1 are the bank and b2 the reverse switch; anything above is unknown.
    for byte in (0x08, 0x10, 0x40, 0x0B):
        with pytest.raises(sampleplan.SamplePlanError, match="bank byte"):
            sampleplan.parse_voice_wave(_voice_payload(bank=byte))


@pytest.mark.parametrize(
    ("byte", "bank", "reverse"),
    [(0, 0, False), (3, 3, False), (4, 0, True), (5, 1, True), (7, 3, True)],
)
def test_parse_voice_wave_reads_the_bank_and_the_reverse_switch(
    byte: int, bank: int, reverse: bool
) -> None:
    wave = sampleplan.parse_voice_wave(_voice_payload(bank=byte, number=5))
    assert (wave.bank, wave.number, wave.reverse) == (bank, 5, reverse)


def test_a_reversed_user_voice_is_the_same_wave_and_needs_samples() -> None:
    plain = sampleplan.parse_voice_wave(_voice_payload(bank=3, number=2))
    reversed_ = sampleplan.parse_voice_wave(_voice_payload(bank=7, number=2))
    assert plain == reversed_  # reverse is not part of the wave's identity
    assert sampleplan.payload_needs_samples("voice", _voice_payload(bank=7))
    assert not sampleplan.payload_needs_samples("voice", _voice_payload(bank=4))


def test_remap_voice_wave_keeps_the_reverse_switch() -> None:
    reversed_user = _voice_payload(bank=7, number=0)
    remapped = sampleplan.remap_voice_wave(reversed_user, 9)
    assert remapped[sampleplan.VOICE_WAVE_BANK_OFFSET] == 7
    assert sampleplan.parse_voice_wave(remapped).number == 9
    # a reversed preset voice becomes a user voice, still reversed
    from_preset = sampleplan.remap_voice_wave(_voice_payload(bank=4), 3)
    assert from_preset[sampleplan.VOICE_WAVE_BANK_OFFSET] == 7
    # and a plain one is unchanged in behaviour
    plain = sampleplan.remap_voice_wave(_voice_payload(bank=0), 3)
    assert plain[sampleplan.VOICE_WAVE_BANK_OFFSET] == 3


def test_parse_voice_wave_rejects_a_wave_number_over_14_bits() -> None:
    payload = bytearray(_voice_payload())
    payload[sampleplan.VOICE_WAVE_NUMBER_OFFSET] = 0x80

    with pytest.raises(sampleplan.SamplePlanError, match="14 bits"):
        sampleplan.parse_voice_wave(bytes(payload))


def test_parse_voice_wave_rejects_a_short_payload() -> None:
    with pytest.raises(sampleplan.SamplePlanError, match="at least"):
        sampleplan.parse_voice_wave(
            _voice_payload(length=sampleplan.VOICE_WAVE_FIELD_LENGTH - 1)
        )


def test_source_waveform_maps_user_ram_wave_to_sample_group() -> None:
    image = wvall.parse(_image())

    first = sampleplan.source_waveform(image, 0)
    assert first.number == 0
    assert first.name == "Test 1"
    assert first.samples == (0, 1, 2)
    assert (first.low_key, first.high_key) == (
        wvall.LOWEST_KEY,
        wvall.HIGHEST_KEY,
    )

    second = sampleplan.source_waveform(image, 1)
    assert second.number == 1
    assert second.name == "Test 2"
    assert second.samples == (3,)


def test_source_waveform_refuses_an_absent_wave_number() -> None:
    image = wvall.parse(_image())

    with pytest.raises(sampleplan.SamplePlanError, match="no waveform"):
        sampleplan.source_waveform(image, 7)


def test_voice_source_waveform_maps_a_user_ram_voice() -> None:
    image = wvall.parse(_image())
    voice = sampleplan.VoiceWave(bank=sampleplan.VOICE_WAVE_USER_BANK, number=1)

    plan = sampleplan.voice_source_waveform(voice, image)

    assert plan is not None
    assert plan.number == 1
    assert plan.samples == (3,)


def test_voice_source_waveform_refuses_an_absent_user_ram_wave() -> None:
    image = wvall.parse(_image())
    voice = sampleplan.VoiceWave(bank=sampleplan.VOICE_WAVE_USER_BANK, number=7)

    with pytest.raises(sampleplan.SamplePlanError, match="no waveform"):
        sampleplan.voice_source_waveform(voice, image)


def test_voice_source_waveform_needs_no_samples_for_preset_and_card() -> None:
    image = wvall.parse(_image())

    assert (
        sampleplan.voice_source_waveform(sampleplan.VoiceWave(bank=0, number=0), image)
        is None
    )
    assert (
        sampleplan.voice_source_waveform(sampleplan.VoiceWave(bank=2, number=1), image)
        is None
    )


def test_sample_plan_defaults_are_empty() -> None:
    plan = sampleplan.SamplePlan()

    assert plan.voices == ()
    assert plan.samples == ()
    assert plan.keymaps == ()
    assert plan.keymap_steps == ()
    assert plan.remaps == ()
    assert plan.policy == "strict"
    assert plan.strict is True
    assert plan.append is False
    assert plan.mode == "strict"


def test_sample_plan_is_frozen() -> None:
    plan = sampleplan.SamplePlan()

    with pytest.raises(dataclasses.FrozenInstanceError, match="policy"):
        plan.policy = "append"  # type: ignore[misc]


def test_sample_plan_shape_accepts_collections() -> None:
    plan = sampleplan.SamplePlan(
        voices=(1, 2),
        samples=(3, 4),
        keymap_steps=(5,),
        remaps=((1, 2),),
        policy="append",
    )

    assert plan.voices == (1, 2)
    assert plan.voice_numbers == (1, 2)
    assert plan.samples == (3, 4)
    assert plan.source_samples == (3, 4)
    assert plan.keymaps == (5,)
    assert plan.keymap_steps == (5,)
    assert plan.remaps == ((1, 2),)
    assert plan.voice_wave_remaps == ((1, 2),)
    assert plan.policy == "append"
    assert plan.strict is False
    assert plan.append is True
    assert plan.mode == "append"


def test_plan_sample_voices_skips_preset_and_card() -> None:
    image = wvall.parse(_image())
    voices = [
        sampleplan.VoiceWave(bank=0, number=0),
        sampleplan.VoiceWave(bank=2, number=1),
    ]

    plan = sampleplan.plan_sample_voices(
        voices, source=image, occupied=(), policy="append"
    )

    assert plan.voices == tuple(voices)
    assert plan.samples == ()
    assert plan.keymaps == ()
    assert plan.remaps == ()


def test_plan_sample_voices_user_ram_append_allocates_slots() -> None:
    image = wvall.parse(_image())
    voices = [sampleplan.VoiceWave(bank=sampleplan.VOICE_WAVE_USER_BANK, number=1)]

    plan = sampleplan.plan_sample_voices(
        voices, source=image, occupied=(), policy="append"
    )

    assert len(plan.samples) == 1
    assert len(plan.keymaps) == 1
    assert plan.samples[0].source_number == 3
    assert plan.samples[0].target_slot == 0
    assert plan.samples[0].waveform_number == 1
    assert plan.keymaps[0].source_number == 3
    assert plan.keymaps[0].target_slot == 0
    assert plan.remaps == ((1, 1),)


def test_plan_sample_voices_multi_sample_waveform_allocates_in_append_order() -> None:
    image = wvall.parse(_image())
    voices = [sampleplan.VoiceWave(bank=sampleplan.VOICE_WAVE_USER_BANK, number=0)]

    plan = sampleplan.plan_sample_voices(
        voices, source=image, occupied={2}, policy="append"
    )

    assert [entry.source_number for entry in plan.samples] == [0, 1, 2]
    assert [entry.target_slot for entry in plan.samples] == [0, 1, 3]
    assert [entry.waveform_number for entry in plan.samples] == [0, 0, 0]
    assert [(entry.source_number, entry.target_slot) for entry in plan.keymaps] == [
        (0, 0),
        (1, 1),
        (2, 3),
    ]
    assert plan.remaps == ((0, 0),)


def test_plan_sample_voices_dedupes_shared_waveform() -> None:
    image = wvall.parse(_image())
    voices = [
        sampleplan.VoiceWave(bank=sampleplan.VOICE_WAVE_USER_BANK, number=1),
        sampleplan.VoiceWave(bank=sampleplan.VOICE_WAVE_USER_BANK, number=1),
    ]

    plan = sampleplan.plan_sample_voices(
        voices, source=image, occupied=(), policy="append"
    )

    assert len(plan.samples) == 1
    assert len(plan.keymaps) == 1
    assert [entry.source_number for entry in plan.samples] == [3]
    assert plan.remaps == ((1, 1),)


def test_plan_sample_voices_reuses_matching_target_manifest_waveform() -> None:
    image = wvall.parse(_image())
    target_manifest = sampleplan.Manifest(
        waveforms=(
            sampleplan.WaveformPlan(
                number=9, name="Test 2", samples=(3,), low_key=1, high_key=127
            ),
        )
    )
    voices = [sampleplan.VoiceWave(bank=sampleplan.VOICE_WAVE_USER_BANK, number=1)]

    plan = sampleplan.plan_sample_voices(
        voices,
        source=image,
        target_manifest=target_manifest,
        occupied=(),
        policy="append",
    )

    assert plan.samples == ()
    assert plan.keymaps == ()
    assert plan.remaps == ((1, 9),)


def test_plan_sample_voices_strict_refuses_when_no_reuse() -> None:
    image = wvall.parse(_image())
    voices = [sampleplan.VoiceWave(bank=sampleplan.VOICE_WAVE_USER_BANK, number=1)]

    with pytest.raises(sampleplan.SamplePlanError):
        sampleplan.plan_sample_voices(
            voices, source=image, target_manifest=None, occupied=(), policy="strict"
        )


def test_plan_sample_voices_strict_reuses_matching_target_manifest_waveform() -> None:
    image = wvall.parse(_image())
    target_manifest = sampleplan.Manifest(
        waveforms=(
            sampleplan.WaveformPlan(
                number=9, name="Test 2", samples=(3,), low_key=1, high_key=127
            ),
        )
    )
    voices = [sampleplan.VoiceWave(bank=sampleplan.VOICE_WAVE_USER_BANK, number=1)]

    plan = sampleplan.plan_sample_voices(
        voices,
        source=image,
        target_manifest=target_manifest,
        occupied=(),
        policy="strict",
    )

    assert plan.samples == ()
    assert plan.keymaps == ()
    assert plan.remaps == ((1, 9),)
    assert plan.strict is True


def test_plan_sample_voices_append_refuses_when_no_free_slot() -> None:
    image = wvall.parse(_image())
    voices = [sampleplan.VoiceWave(bank=sampleplan.VOICE_WAVE_USER_BANK, number=1)]

    with pytest.raises(sampleplan.SamplePlanError):
        sampleplan.plan_sample_voices(
            voices,
            source=image,
            occupied=range(64),
            limit=64,
            policy="append",
        )


def test_dense_wave_remaps_places_referenced_waveforms_consecutively() -> None:
    image = wvall.parse(_image())
    plan = sampleplan.SamplePlan(remaps=((0, 0), (1, 0)), policy="append")

    shifted = sampleplan.dense_wave_remaps(plan, image, base=26)

    assert shifted.remaps == ((0, 26), (1, 27))


def test_dense_wave_remaps_follows_the_sample_allocation_order() -> None:
    image = wvall.parse(_image())
    plan = sampleplan.SamplePlan(
        samples=(
            sampleplan.PlannedSampleSend(3, 0, 1),
            sampleplan.PlannedSampleSend(0, 1, 0),
        ),
        remaps=((0, 0), (1, 0)),
        policy="append",
    )

    shifted = sampleplan.dense_wave_remaps(plan, image, base=5)

    assert shifted.remaps == ((0, 6), (1, 5))


def test_dense_wave_remaps_refuses_a_target_over_63() -> None:
    image = wvall.parse(_image())
    plan = sampleplan.SamplePlan(remaps=((0, 0), (1, 0)), policy="append")

    with pytest.raises(sampleplan.SamplePlanError, match="TG500 user range"):
        sampleplan.dense_wave_remaps(plan, image, base=63)


def test_payload_needs_samples_marks_only_user_ram_voices() -> None:
    user = _voice_payload(bank=3, number=1)
    preset = _voice_payload(bank=0, number=1)

    assert sampleplan.payload_needs_samples(dumps.VOICE, user) is True
    assert sampleplan.payload_needs_samples(dumps.VOICE, preset) is False
    assert sampleplan.payload_needs_samples(dumps.PERFORMANCE, user) is False
    assert sampleplan.payload_needs_samples(dumps.VOICE, b"") is False


def test_remap_voice_wave_sets_the_user_bank_and_number() -> None:
    payload = bytearray(_voice_payload(bank=0, number=12))
    payload[0] = 0x5A
    payload[-1] = 0xA5

    remapped = sampleplan.remap_voice_wave(bytes(payload), 9)

    assert remapped[0] == 0x5A
    assert remapped[-1] == 0xA5
    wave = sampleplan.parse_voice_wave(remapped)
    assert wave.bank == sampleplan.VOICE_WAVE_USER_BANK
    assert wave.number == 9


def test_remap_voice_wave_refuses_a_target_over_63() -> None:
    with pytest.raises(sampleplan.SamplePlanError, match="TG500 user range"):
        sampleplan.remap_voice_wave(_voice_payload(), 64)


def test_remap_voice_wave_refuses_a_short_payload() -> None:
    with pytest.raises(sampleplan.SamplePlanError, match="at least"):
        sampleplan.remap_voice_wave(bytes(10), 0)


def test_plan_waveform_samples_selects_every_waveform_in_source_order() -> None:
    image = wvall.parse(_image())

    plan = sampleplan.plan_waveform_samples(image, occupied=(), policy="append")

    assert [entry.source_number for entry in plan.samples] == [0, 1, 2, 3]
    assert [entry.target_slot for entry in plan.samples] == [0, 1, 2, 3]
    assert [(entry.source_number, entry.target_slot) for entry in plan.keymaps] == [
        (0, 0),
        (1, 1),
        (2, 2),
        (3, 3),
    ]
    assert [voice.number for voice in plan.voices] == [0, 1]
    assert plan.remaps == ((0, 0), (1, 1))


def test_plan_waveform_samples_selects_one_waveform_and_free_slots() -> None:
    image = wvall.parse(_image())

    plan = sampleplan.plan_waveform_samples(
        image, waveforms=[1], occupied={0, 2}, policy="append"
    )

    assert [entry.source_number for entry in plan.samples] == [3]
    assert [entry.target_slot for entry in plan.samples] == [1]
    assert plan.remaps == ((1, 1),)


def test_plan_waveform_samples_follows_the_requested_waveform_order() -> None:
    image = wvall.parse(_image())

    plan = sampleplan.plan_waveform_samples(image, waveforms=[1, 0], policy="append")

    assert [entry.source_number for entry in plan.samples] == [3, 0, 1, 2]
    assert [entry.target_slot for entry in plan.samples] == [0, 1, 2, 3]


def test_plan_waveform_samples_dedupes_a_repeated_selection() -> None:
    image = wvall.parse(_image())

    plan = sampleplan.plan_waveform_samples(
        image, waveforms=[1, 1], occupied=(), policy="append"
    )

    assert [entry.source_number for entry in plan.samples] == [3]
    assert plan.remaps == ((1, 1),)


def test_plan_waveform_samples_reuses_a_target_waveform() -> None:
    image = wvall.parse(_image())
    target_manifest = sampleplan.Manifest(
        waveforms=(
            sampleplan.WaveformPlan(
                number=9, name="Test 2", samples=(3,), low_key=1, high_key=127
            ),
        )
    )

    plan = sampleplan.plan_waveform_samples(
        image,
        waveforms=[1],
        target_manifest=target_manifest,
        policy="strict",
    )

    assert plan.samples == ()
    assert plan.keymaps == ()
    assert plan.remaps == ((1, 9),)


def test_plan_waveform_samples_strict_refuses_without_reuse() -> None:
    image = wvall.parse(_image())

    with pytest.raises(sampleplan.SamplePlanError):
        sampleplan.plan_waveform_samples(image, waveforms=[1], policy="strict")


def test_plan_waveform_samples_refuses_a_missing_waveform() -> None:
    image = wvall.parse(_image())

    with pytest.raises(sampleplan.SamplePlanError, match="no waveform"):
        sampleplan.plan_waveform_samples(image, waveforms=[7])


def _perf_payload_voice_refs(*refs: tuple[int, int, int]) -> bytes:
    """Build a minimal SY85 performance payload with active voice layer refs.

    Each ref is (layer_position, voice_bank_index, voice_number) for internal
    memory (memory=0, bank becomes voice{index+1}).
    """
    payload = bytes(256)
    for position, bank_index, number in refs:
        b = model.PERF_BINDINGS[position]
        payload = b.set(payload, "layer_switch", 1)
        payload = b.set(payload, "layer_memory", 0)
        payload = b.set(payload, "layer_memory_bank", bank_index)
        payload = b.set(payload, "layer_voice_number", number)
    return payload


def test_plan_samples_for_records_performance_follows_voices() -> None:
    image = wvall.parse(_image())
    voice1 = types.SimpleNamespace(
        kind=dumps.VOICE,
        raw=_voice_payload(bank=3, number=1),
        source_bank="voice1",
        mn=1,
        index=0,
        source_profile="sy85",
    )
    voice2 = types.SimpleNamespace(
        kind=dumps.VOICE,
        raw=_voice_payload(bank=3, number=1),
        source_bank="voice1",
        mn=2,
        index=1,
        source_profile="sy85",
    )
    perf = types.SimpleNamespace(
        kind=dumps.PERFORMANCE,
        raw=_perf_payload_voice_refs((1, 0, 1), (2, 0, 2)),
        source_bank="perf1",
        mn=0,
        index=0,
        source_profile="sy85",
    )

    # Sanity: the performance references voice1 numbers 1 and 2.
    refs = bundle.performance_references(perf.raw, bundle.PROFILE_SY85)
    active = [(r.bank, r.number) for r in refs if r.active]
    assert ("voice1", 1) in active
    assert ("voice1", 2) in active

    plan = sampleplan.plan_samples_for_records(
        [perf, voice1, voice2],
        source_image=image,
        occupied=(),
        limit=64,
        policy="append",
    )

    # Both voices point to the same user-RAM waveform (1), so one sample set.
    assert len(plan.samples) == 1
    assert len(plan.keymaps) == 1
    assert [s.source_number for s in plan.samples] == [3]
    assert plan.remaps == ((1, 1),)


def test_plan_samples_for_records_dedupes_direct_and_dependency_voice() -> None:
    image = wvall.parse(_image())
    voice = types.SimpleNamespace(
        kind=dumps.VOICE,
        raw=_voice_payload(bank=3, number=1),
        source_bank="voice1",
        mn=1,
        index=0,
        source_profile="sy85",
    )
    perf = types.SimpleNamespace(
        kind=dumps.PERFORMANCE,
        raw=_perf_payload_voice_refs((1, 0, 1)),
        source_bank="perf1",
        mn=0,
        index=0,
        source_profile="sy85",
    )

    plan = sampleplan.plan_samples_for_records(
        [voice, perf],
        source_image=image,
        occupied=(),
        limit=64,
        policy="append",
    )

    assert len(plan.voices) == 1
    assert len(plan.samples) == 1
    assert [s.source_number for s in plan.samples] == [3]


def test_plan_samples_for_records_ignores_missing_voice_dependency() -> None:
    image = wvall.parse(_image())
    voice = types.SimpleNamespace(
        kind=dumps.VOICE,
        raw=_voice_payload(bank=3, number=1),
        source_bank="voice1",
        mn=1,
        index=0,
        source_profile="sy85",
    )
    perf = types.SimpleNamespace(
        kind=dumps.PERFORMANCE,
        raw=_perf_payload_voice_refs((1, 0, 1), (2, 0, 99)),
        source_bank="perf1",
        mn=0,
        index=0,
        source_profile="sy85",
    )

    plan = sampleplan.plan_samples_for_records(
        [perf, voice],
        source_image=image,
        occupied=(),
        limit=64,
        policy="append",
    )

    assert len(plan.voices) == 1
    assert len(plan.samples) == 1
    assert [s.source_number for s in plan.samples] == [3]
    assert plan.remaps == ((1, 1),)
