# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Synthetic tests for the Performance, Multi and Drum record bindings."""

from __future__ import annotations

import pytest

from tg500 import model

_PERF_SIZE = 256
_MULTI_SIZE = 254
_DRUM_SIZE = 675


def _perf_binding(
    subgroup: int, name: str, *, shift: int | None = None
) -> model.Binding:
    bt = model.PERF_BINDINGS[subgroup]
    for binding in bt:
        if binding.param.name != name:
            continue
        if shift is not None and binding.shift != shift:
            continue
        return binding
    raise AssertionError(f"no perf binding named {name!r} in subgroup {subgroup}")


def _multi_binding(
    subgroup: int, name: str, *, shift: int | None = None
) -> model.Binding:
    bt = model.MULTI_BINDINGS[subgroup]
    for binding in bt:
        if binding.param.name != name:
            continue
        if shift is not None and binding.shift != shift:
            continue
        return binding
    raise AssertionError(f"no multi binding named {name!r} in subgroup {subgroup}")


def _drum_binding(
    subgroup: int, name: str, *, shift: int | None = None
) -> model.Binding:
    bt = model.DRUM_BINDINGS[subgroup]
    for binding in bt:
        if binding.param.name != name:
            continue
        if shift is not None and binding.shift != shift:
            continue
        return binding
    raise AssertionError(f"no drum binding named {name!r} in subgroup {subgroup}")


def _buf(size: int, value: int = 0) -> bytearray:
    return bytearray([value] * size)


class TestKeySets:
    def test_perf_keys(self) -> None:
        assert set(model.PERF_BINDINGS) == set(range(5))

    def test_multi_keys(self) -> None:
        assert set(model.MULTI_BINDINGS) == set(range(17))

    def test_drum_keys(self) -> None:
        assert set(model.DRUM_BINDINGS) == {0} | set(range(36, 85))

    def test_aliases_same(self) -> None:
        assert model.PERF_LAYER_BINDINGS is model.PERF_BINDINGS
        assert model.MULTI_PART_BINDINGS is model.MULTI_BINDINGS
        assert model.DRUM_KEY_BINDINGS is model.DRUM_BINDINGS

    def test_subgroup_uniqueness(self) -> None:
        for mapping in (model.PERF_BINDINGS, model.MULTI_BINDINGS, model.DRUM_BINDINGS):
            for bt in mapping.values():
                keys = bt.keys()
                assert len(keys) == len(set(keys))
                assert len(keys) == len(bt)


class TestPerfRepresentative:
    def test_memory_bank_packed(self) -> None:
        b = _perf_binding(1, "layer memory bank", shift=0)
        data = _buf(_PERF_SIZE)
        b.set(data, 3)
        assert b.get(data) == 3

    def test_voice_number(self) -> None:
        b = _perf_binding(1, "layer voice number")
        data = _buf(_PERF_SIZE)
        b.set(data, 42)
        assert b.get(data) == 42

    def test_detune_bits(self) -> None:
        b = _perf_binding(1, "layer detune")
        data = _buf(_PERF_SIZE)
        b.set(data, -5)
        assert b.get(data) == -5

    def test_pan(self) -> None:
        b = _perf_binding(1, "layer pan")
        data = _buf(_PERF_SIZE)
        b.set(data, 10)
        assert b.get(data) == 10

    def test_sends(self) -> None:
        b = _perf_binding(1, "layer effect send")
        data = _buf(_PERF_SIZE)
        b.set(data, 64)
        assert b.get(data) == 64

    def test_note_velocity_limits(self) -> None:
        for name in (
            "layer note limit low",
            "layer note limit high",
            "layer velocity limit low",
            "layer velocity limit high",
        ):
            b = _perf_binding(1, name)
            data = _buf(_PERF_SIZE)
            b.set(data, 60)
            assert b.get(data) == 60

    def test_aeg_pair(self) -> None:
        b = _perf_binding(1, "layer AEG R1")
        assert b.offset_hi is not None
        data = _buf(_PERF_SIZE)
        b.set(data, -10)
        assert b.get(data) == -10

    def test_filter_cutoff_pair(self) -> None:
        b = _perf_binding(1, "layer filter cutoff")
        assert b.offset_hi is not None
        data = _buf(_PERF_SIZE)
        b.set(data, 20)
        assert b.get(data) == 20

    def test_fixed_note_frequency_fix(self) -> None:
        # fixed mode note# is whole byte at shift 0
        b2 = _perf_binding(1, "fixed mode note#", shift=0)
        data = _buf(_PERF_SIZE)
        b2.set(data, 60)
        assert b2.get(data) == 60
        # frequency fix switch packed at shift 7
        f = _perf_binding(1, "frequency fix switch", shift=7)
        data2 = _buf(_PERF_SIZE)
        f.set(data2, 1)
        assert f.get(data2) == 1

    def test_memory_bank_by_key(self) -> None:
        bt = model.PERF_BINDINGS[1]
        data = _buf(_PERF_SIZE)
        out = bt.set(data, "layer_memory_bank", 2)
        assert bt.get(out, "layer_memory_bank") == 2
        assert data == _buf(_PERF_SIZE)

    def test_common_memory_total_level(self) -> None:
        bt = model.PERF_BINDINGS[0]
        # performance total level is single byte
        b = None
        for binding in bt:
            if binding.param.name == "performance total level":
                b = binding
        assert b is not None
        data = _buf(_PERF_SIZE)
        b.set(data, 100)
        assert b.get(data) == 100


class TestMultiRepresentative:
    def test_memory_bank_packed(self) -> None:
        b = _multi_binding(1, "inst memory bank", shift=0)
        data = _buf(_MULTI_SIZE)
        b.set(data, 2)
        assert b.get(data) == 2

    def test_voice_number_pfm_switch(self) -> None:
        b = _multi_binding(1, "inst voice number")
        data = _buf(_MULTI_SIZE)
        b.set(data, 30)
        assert b.get(data) == 30
        v = _multi_binding(1, "inst v,p select", shift=6)
        data2 = _buf(_MULTI_SIZE)
        v.set(data2, 1)
        assert v.get(data2) == 1
        s = _multi_binding(1, "inst switch", shift=7)
        data3 = _buf(_MULTI_SIZE)
        s.set(data3, 1)
        assert s.get(data3) == 1

    def test_volume_tune_note_shift_pan(self) -> None:
        for name, val in (
            ("inst volume", 90),
            ("inst tune", 5),
            ("inst note shift", 3),
            ("inst pan", 12),
        ):
            b = _multi_binding(1, name)
            data = _buf(_MULTI_SIZE)
            b.set(data, val)
            assert b.get(data) == val

    def test_sends(self) -> None:
        b = _multi_binding(1, "inst effect send")
        data = _buf(_MULTI_SIZE)
        b.set(data, 50)
        assert b.get(data) == 50

    def test_effect_send_by_key(self) -> None:
        bt = model.MULTI_BINDINGS[1]
        data = _buf(_MULTI_SIZE)
        out = bt.set(data, "inst_effect_send", 50)
        assert bt.get(out, "inst_effect_send") == 50

    def test_common_memory_bank(self) -> None:
        # multi common has no memory bank; check effect mode instead
        bt = model.MULTI_BINDINGS[0]
        b = None
        for binding in bt:
            if binding.param.name == "effect mode":
                b = binding
        assert b is not None
        data = _buf(_MULTI_SIZE)
        b.set(data, 1)
        assert b.get(data) == 1


class TestDrumRepresentative:
    def test_common_name_wave_card_awm_volume_low_total(self) -> None:
        # wave card bank
        b = _drum_binding(0, "wave card bank")
        data = _buf(_DRUM_SIZE)
        b.set(data, 1)
        assert b.get(data) == 1
        # AWM id pair
        a = _drum_binding(0, "AWM_CARD ID#")
        assert a.offset_hi is not None
        data2 = _buf(_DRUM_SIZE)
        a.set(data2, 1234)
        assert a.get(data2) == 1234
        # volume low limit
        v = _drum_binding(0, "volume low limit")
        data3 = _buf(_DRUM_SIZE)
        v.set(data3, 20)
        assert v.get(data3) == 20
        # total level
        t = _drum_binding(0, "drum voice total level")
        data4 = _buf(_DRUM_SIZE)
        t.set(data4, 100)
        assert t.get(data4) == 100

    def test_key_wave_bank_reverse_lnd(self) -> None:
        b = _drum_binding(36, "wave memory bank", shift=0)
        data = _buf(_DRUM_SIZE)
        b.set(data, 2)
        assert b.get(data) == 2
        r = _drum_binding(36, "reverse switch", shift=2)
        data2 = _buf(_DRUM_SIZE)
        r.set(data2, 1)
        assert r.get(data2) == 1
        sw = _drum_binding(36, "lnd 1-4 switch", shift=4)
        data3 = _buf(_DRUM_SIZE)
        sw.set(data3, 7)
        assert sw.get(data3) == 7

    def test_key_wave_number_pair(self) -> None:
        b = _drum_binding(36, "wave number")
        assert b.offset_hi is not None
        data = _buf(_DRUM_SIZE)
        b.set(data, 200)
        assert b.get(data) == 200

    def test_key_volume_pair(self) -> None:
        b = _drum_binding(36, "volume")
        assert b.offset_hi is not None
        data = _buf(_DRUM_SIZE)
        b.set(data, 90)
        assert b.get(data) == 90

    def test_key_fine_tune_note_shift_pan(self) -> None:
        for name, val in (("fine tune", 5), ("note shift", 3), ("pan", 12)):
            b = _drum_binding(36, name)
            data = _buf(_DRUM_SIZE)
            b.set(data, val)
            assert b.get(data) == val

    def test_key_sends_effect(self) -> None:
        b = _drum_binding(36, "effect send")
        data = _buf(_DRUM_SIZE)
        b.set(data, 40)
        assert b.get(data) == 40

    def test_key_alternate_gatetime(self) -> None:
        a = _drum_binding(36, "alternate group", shift=0)
        data = _buf(_DRUM_SIZE)
        a.set(data, 3)
        assert a.get(data) == 3
        g = _drum_binding(36, "gatetime group", shift=5)
        data2 = _buf(_DRUM_SIZE)
        g.set(data2, 2)
        assert g.get(data2) == 2

    def test_key_by_key(self) -> None:
        bt = model.DRUM_BINDINGS[36]
        data = _buf(_DRUM_SIZE)
        out = bt.set(data, "wave_number", 150)
        assert bt.get(out, "wave_number") == 150
        assert data == _buf(_DRUM_SIZE)


class TestBitPreservation:
    def test_perf_packed_preserves_neighbours(self) -> None:
        binding = _perf_binding(1, "layer memory bank", shift=0)
        data = _buf(_PERF_SIZE, 0b01010101)
        original = bytes(data)
        binding.set(data, 3)
        mask = ~(((1 << binding.width) - 1) << binding.shift) & 0xFF
        assert (data[binding.offset] & mask) == (original[binding.offset] & mask)

    def test_perf_two_byte_preserves_neighbours(self) -> None:
        data = bytearray(_PERF_SIZE)
        for i in range(_PERF_SIZE):
            data[i] = (i * 37) & 0x7F
        binding = _perf_binding(1, "layer AEG R1")
        original = bytes(data)
        binding.set(data, -5)
        for i in range(_PERF_SIZE):
            if i not in (binding.offset, binding.offset_hi):
                assert data[i] == original[i]

    def test_multi_packed_preserves_neighbours(self) -> None:
        binding = _multi_binding(1, "inst memory bank", shift=0)
        data = _buf(_MULTI_SIZE, 0b01010101)
        original = bytes(data)
        binding.set(data, 2)
        mask = ~(((1 << binding.width) - 1) << binding.shift) & 0xFF
        assert (data[binding.offset] & mask) == (original[binding.offset] & mask)

    def test_drum_packed_preserves_neighbours(self) -> None:
        binding = _drum_binding(36, "wave memory bank", shift=0)
        data = _buf(_DRUM_SIZE, 0b01010101)
        original = bytes(data)
        binding.set(data, 2)
        mask = ~(((1 << binding.width) - 1) << binding.shift) & 0xFF
        assert (data[binding.offset] & mask) == (original[binding.offset] & mask)

    def test_drum_two_byte_preserves_neighbours(self) -> None:
        data = bytearray(_DRUM_SIZE)
        for i in range(_DRUM_SIZE):
            data[i] = (i * 37) & 0x7F
        binding = _drum_binding(36, "wave number")
        original = bytes(data)
        binding.set(data, 200)
        for i in range(_DRUM_SIZE):
            if i not in (binding.offset, binding.offset_hi):
                assert data[i] == original[i]

    def test_set_nonmutating(self) -> None:
        for size, mapping, key in (
            (_PERF_SIZE, model.PERF_BINDINGS, "layer_volume"),
            (_MULTI_SIZE, model.MULTI_BINDINGS, "inst_volume"),
            (_DRUM_SIZE, model.DRUM_BINDINGS, "volume"),
        ):
            bt = mapping[1 if key != "volume" else 36]
            # volume for drum is in key subgroup; perf/multi use 1
            data = bytes([1] * size)
            out = bt.set(data, key, 2)
            assert data == bytes([1] * size)
            assert out is not data
            assert isinstance(out, bytes)

    def test_table_get_set(self) -> None:
        bt = model.PERF_BINDINGS[1]
        data = bytes([0] * _PERF_SIZE)
        out = bt.set(data, "layer_volume", 5)
        assert bt.get(out, "layer_volume") == 5


class TestRoundTrip:
    def test_perf_roundtrip(self) -> None:
        data = bytearray(
            b & 0x7F for b in (bytes([i % 256 for i in range(_PERF_SIZE)]))
        )
        specs = [
            ("layer memory bank", 1, 2),
            ("layer voice number", 1, 42),
            ("layer volume", 1, 80),
            ("layer detune", 1, -5),
            ("layer pan", 1, 10),
            ("layer effect send", 1, 64),
            ("layer note limit low", 1, 10),
            ("layer note limit high", 1, 120),
            ("layer AEG R1", 1, -10),
            ("layer filter cutoff", 1, 20),
            ("fixed mode note#", 1, 60),
            ("frequency fix switch", 1, 1),
        ]
        for name, sg, val in specs:
            b = _perf_binding(sg, name)
            # find shift for packed ones
            b.set(data, val)
        for name, sg, val in specs:
            b = _perf_binding(sg, name)
            assert b.get(data) == val
        assert len(data) == _PERF_SIZE

    def test_multi_roundtrip(self) -> None:
        data = bytearray(
            b & 0x7F for b in (bytes([i % 256 for i in range(_MULTI_SIZE)]))
        )
        specs = [
            ("inst memory bank", 1, 2),
            ("inst voice number", 1, 30),
            ("inst volume", 1, 90),
            ("inst tune", 1, 5),
            ("inst note shift", 1, 3),
            ("inst pan", 1, 12),
            ("inst effect send", 1, 50),
        ]
        for name, sg, val in specs:
            b = _multi_binding(sg, name)
            b.set(data, val)
        for name, sg, val in specs:
            b = _multi_binding(sg, name)
            assert b.get(data) == val
        assert len(data) == _MULTI_SIZE

    def test_drum_roundtrip(self) -> None:
        data = bytearray(
            b & 0x7F for b in (bytes([i % 256 for i in range(_DRUM_SIZE)]))
        )
        specs = [
            ("wave memory bank", 36, 2),
            ("wave number", 36, 200),
            ("volume", 36, 90),
            ("fine tune", 36, 5),
            ("note shift", 36, 3),
            ("pan", 36, 12),
            ("effect send", 36, 40),
            ("alternate group", 36, 3),
            ("gatetime group", 36, 2),
        ]
        for name, sg, val in specs:
            b = _drum_binding(sg, name)
            b.set(data, val)
        for name, sg, val in specs:
            b = _drum_binding(sg, name)
            assert b.get(data) == val
        assert len(data) == _DRUM_SIZE


class TestErrors:
    def test_out_of_range(self) -> None:
        b = _perf_binding(1, "layer volume")
        data = _buf(_PERF_SIZE)
        with pytest.raises(ValueError):
            b.set(data, 1000)

    def test_wrong_buffer_length(self) -> None:
        b = _perf_binding(1, "layer volume")
        with pytest.raises(ValueError):
            b.get(b"\x00" * 10)
        with pytest.raises(ValueError):
            b.set(bytearray(b"\x00" * 10), 0)

    def test_short_buffer_two_byte(self) -> None:
        b = _perf_binding(1, "layer AEG R1")
        with pytest.raises(ValueError):
            b.get(bytes([0] * 90))
        with pytest.raises(ValueError):
            b.set(bytearray([0] * 90), 1)

    def test_unknown_number(self) -> None:
        data = bytes([0] * _PERF_SIZE)
        with pytest.raises((KeyError, ValueError)):
            model.PERF_BINDINGS[1].get(data, 9999)
        with pytest.raises((KeyError, ValueError)):
            model.PERF_BINDINGS[1].set(data, 9999, 0)

    def test_unknown_key(self) -> None:
        data = bytes([0] * _PERF_SIZE)
        for bad in ("no_such_key", 99999):
            with pytest.raises((KeyError, ValueError)):
                model.PERF_BINDINGS[1].binding(bad)
            with pytest.raises((KeyError, ValueError)):
                model.PERF_BINDINGS[1].get(data, bad)
            with pytest.raises((KeyError, ValueError)):
                model.PERF_BINDINGS[1].set(data, bad, 0)

    def test_multi_unknown_key(self) -> None:
        data = bytes([0] * _MULTI_SIZE)
        with pytest.raises((KeyError, ValueError)):
            model.MULTI_BINDINGS[1].get(data, "nope")

    def test_drum_unknown_key(self) -> None:
        data = bytes([0] * _DRUM_SIZE)
        with pytest.raises((KeyError, ValueError)):
            model.DRUM_BINDINGS[36].get(data, "nope")

    def test_reserved_ascii_not_bound(self) -> None:
        # perf common: param numbers for name bytes 49..56 are ASCII skipped
        bt = model.PERF_BINDINGS[0]
        for n in range(49, 57):
            assert n not in bt.by_number

    def test_length_refusal_all_groups(self) -> None:
        for _size, mapping, sg in (
            (_PERF_SIZE, model.PERF_BINDINGS, 1),
            (_MULTI_SIZE, model.MULTI_BINDINGS, 1),
            (_DRUM_SIZE, model.DRUM_BINDINGS, 36),
        ):
            b = next(iter(mapping[sg]))
            with pytest.raises(ValueError):
                b.get(bytes([0] * 5))
            with pytest.raises(ValueError):
                b.set(bytearray([0] * 5), 0)

    def test_set_returns_new_bytes(self) -> None:
        cases = (
            (_PERF_SIZE, model.PERF_BINDINGS, 1, "layer_volume"),
            (_MULTI_SIZE, model.MULTI_BINDINGS, 1, "inst_volume"),
            (_DRUM_SIZE, model.DRUM_BINDINGS, 36, "volume"),
        )
        for size, mapping, sg, key in cases:
            bt = mapping[sg]
            data = bytes([1] * size)
            out = bt.set(data, key, 2)
            assert data == bytes([1] * size)
            assert out is not data

    def test_keys_unique(self) -> None:
        for mapping in (model.PERF_BINDINGS, model.MULTI_BINDINGS, model.DRUM_BINDINGS):
            for bt in mapping.values():
                keys = bt.keys()
                assert len(set(keys)) == len(keys)
                assert all(isinstance(k, str) and k for k in keys)
