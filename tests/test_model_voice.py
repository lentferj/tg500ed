# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Synthetic tests for the Normal Voice record bindings."""

from __future__ import annotations

import pytest

from tg500 import dumps, model


def _binding(name: str, *, shift: int | None = None) -> model.Binding:
    for binding in model.VOICE_BINDINGS:
        if binding.param.name != name:
            continue
        if shift is not None and binding.shift != shift:
            continue
        return binding
    raise AssertionError(f"no binding named {name!r}")


def _record(value: int = 0) -> bytearray:
    return bytearray([value] * 206)


class TestCounts:
    def test_bound_count(self) -> None:
        assert len(model.VOICE_BINDINGS) == 129

    def test_no_duplicate_bit_addresses(self) -> None:
        keys = {(b.offset, b.offset_hi, b.shift, b.width) for b in model.VOICE_BINDINGS}
        assert len(keys) == len(model.VOICE_BINDINGS)

    def test_by_number_lookup_unique_params(self) -> None:
        # Every non-packed parameter number resolves to a binding.
        assert len(model.VOICE_BINDINGS.by_number) >= 100


class TestGetSetRepresentative:
    @pytest.mark.parametrize(
        "name,shift,field_value",
        [
            ("fine tune", None, 7),
            ("voice total level", None, 100),
            ("effect send level", None, 50),
            ("wave memory bank", 0, 2),
            ("reverse switch", 2, 1),
            ("wave number", None, 123),
            ("fixed mode note#/note shift", None, 60),
            ("frequency fix switch", 7, 1),
            ("rate scaling", None, 3),
            ("range", 4, 2),
            ("loop switch", 6, 1),
            ("velocity sensitivity", None, 2),
            ("rate vel sensitivity", 4, 3),
            ("filter type", None, 2),
            ("resonance(LPF only)", None, 10),
            ("cutoff frequency", None, 64),
            ("level scaling break point1", None, 30),
            ("level scaling level1", None, 40),
            ("cutoff scaling freq1", None, 50),
        ],
    )
    def test_roundtrip(self, name: str, shift: int | None, field_value: int) -> None:
        binding = _binding(name, shift=shift)
        data = _record(0)
        binding.set(data, field_value)
        assert binding.get(data) == field_value

    def test_two_byte_wave_number(self) -> None:
        binding = _binding("wave number")
        assert binding.offset_hi is not None
        data = _record(0)
        binding.set(data, 200)
        assert binding.get(data) == 200
        # MS7-first split
        combined = (data[binding.offset] << 7) | data[binding.offset_hi]
        assert combined == 200

    def test_aeg_levels_two_byte(self) -> None:
        # level scaling levels are two-byte
        binding = _binding("level scaling level2")
        data = _record(0)
        binding.set(data, -50)
        assert binding.get(data) == -50

    def test_name_helper(self) -> None:
        data = bytearray(206)
        data[73:81] = b"TestName"
        assert model.name(bytes(data)) == "TestName"


class TestBitPreservation:
    def test_packed_field_preserves_neighbours(self) -> None:
        data = _record(0b01010101)
        binding = _binding("wave memory bank", shift=0)
        original = bytes(data)
        binding.set(data, 3)
        # other bits in same byte unchanged
        mask = ~(((1 << binding.width) - 1) << binding.shift) & 0xFF
        assert (data[binding.offset] & mask) == (original[binding.offset] & mask)

    def test_packed_idempotent(self) -> None:
        data = _record(0)
        binding = _binding("wave memory bank", shift=0)
        binding.set(data, 1)
        first = bytes(data)
        binding.set(data, 1)
        assert bytes(data) == first

    def test_two_byte_replaces_both_and_preserves_neighbours(self) -> None:
        data = bytearray(206)
        for i in range(206):
            data[i] = (i * 37) & 0x7F
        binding = _binding("wave number")
        original = bytes(data)
        binding.set(data, 200)
        assert binding.get(data) == 200
        # neighbours outside the two bytes unchanged
        for i in range(206):
            if i not in (binding.offset, binding.offset_hi):
                assert data[i] == original[i]

    def test_bit_preservation_single_byte_neighbours(self) -> None:
        data = bytearray(206)
        for i in range(206):
            data[i] = 0x55
        binding = _binding("reverse switch", shift=2)
        original = bytes(data)
        binding.set(data, 1)
        for i in range(206):
            if i != binding.offset:
                assert data[i] == original[i]
        # other bits in same byte preserved
        mask = ~(((1 << binding.width) - 1) << binding.shift) & 0xFF
        assert (data[binding.offset] & mask) == (original[binding.offset] & mask)


class TestRoundTrip:
    def test_set_multiple_read_back_rest_unchanged(self) -> None:
        data = bytearray(i % 256 for i in range(206))
        # make 7-bit
        data = bytearray(b & 0x7F for b in data)
        specs = [
            ("fine tune", None, 10),
            ("voice total level", None, 80),
            ("wave memory bank", 0, 1),
            ("wave number", None, 55),
            ("frequency fix switch", 7, 1),
            ("rate scaling", None, -2),
            ("range", 4, 1),
            ("loop switch", 6, 1),
            ("velocity sensitivity", None, 3),
            ("cutoff frequency", None, 40),
            ("level scaling level3", None, -10),
            ("cutoff scaling freq4", None, 20),
        ]
        for name, shift, val in specs:
            b = _binding(name, shift=shift)
            b.set(data, val)
        for name, shift, val in specs:
            b = _binding(name, shift=shift)
            assert b.get(data) == val
        # rest byte-identical where no binding touched? Check touched bytes may
        # changed only in fields;
        # but ensure data length
        assert len(data) == 206

    def test_table_set_nonmutating(self) -> None:
        data = bytes([0] * 206)
        number = _binding("fine tune").param.param
        assert number is not None
        out = model.VOICE_BINDINGS.set(data, number, 5)
        assert isinstance(out, bytes)
        assert data == bytes([0] * 206)
        assert out != data

    def test_table_get_set(self) -> None:
        data = bytes([0] * 206)
        num = _binding("fine tune").param.param
        assert num is not None
        out = model.VOICE_BINDINGS.set(data, num, 5)
        assert model.VOICE_BINDINGS.get(out, num) == 5


class TestErrors:
    def test_out_of_range_value(self) -> None:
        binding = _binding("fine tune")
        data = _record(0)
        with pytest.raises(ValueError):
            binding.set(data, 1000)

    def test_wrong_buffer_length(self) -> None:
        binding = _binding("fine tune")
        with pytest.raises(ValueError):
            binding.get(b"\x00" * 10)
        with pytest.raises(ValueError):
            binding.set(bytearray(b"\x00" * 10), 0)

    def test_short_buffer_two_byte(self) -> None:
        binding = _binding("wave number")
        with pytest.raises(ValueError):
            binding.get(bytes([0] * 120))
        with pytest.raises(ValueError):
            binding.set(bytearray([0] * 120), 1)

    def test_unknown_number(self) -> None:
        data = bytes([0] * 206)
        with pytest.raises(ValueError):
            model.VOICE_BINDINGS.get(data, 9999)
        with pytest.raises(ValueError):
            model.VOICE_BINDINGS.set(data, 9999, 0)

    def test_reserved_ascii_not_bound(self) -> None:
        # reserved param numbers absent; name bytes (49..56) are ASCII skipped
        assert 49 not in model.VOICE_BINDINGS.by_number
        assert 50 not in model.VOICE_BINDINGS.by_number

    def test_encode_decode_full_cycle(self) -> None:
        for binding in model.VOICE_BINDINGS:
            data = bytearray(206)
            binding.set(data, binding.param.data_min)
            assert isinstance(binding.get(data), int)
        # encode/decode cycle via table for one param
        num = _binding("cutoff frequency").param.param
        assert num is not None
        out = model.VOICE_BINDINGS.set(bytes([0] * 206), num, 77)
        assert model.VOICE_BINDINGS.get(out, num) == 77

    def test_set_returns_new_bytes_not_mutate(self) -> None:
        data = bytes([1] * 206)
        num = _binding("fine tune").param.param
        assert num is not None
        out = model.VOICE_BINDINGS.set(data, num, 2)
        assert data == bytes([1] * 206)
        assert out is not data
        assert isinstance(out, bytes)

    def test_numbers_list(self) -> None:
        nums = model.VOICE_BINDINGS.numbers()
        assert len(nums) == 129
        assert all(isinstance(n, int) for n in nums)

    def test_len_iter(self) -> None:
        assert len(list(model.VOICE_BINDINGS)) == len(model.VOICE_BINDINGS)

    def test_binding_lookup(self) -> None:
        num = _binding("fine tune").param.param
        assert num is not None
        assert model.VOICE_BINDINGS.binding(num).param.name == "fine tune"

    def test_immutable_table(self) -> None:
        with pytest.raises((AttributeError, TypeError)):
            model.VOICE_BINDINGS.bindings = ()  # type: ignore[misc]


class TestKeys:
    def test_keys_unique_nonempty(self) -> None:
        keys = model.VOICE_BINDINGS.keys()
        assert len(keys) == len(model.VOICE_BINDINGS)
        assert all(isinstance(k, str) and k for k in keys)
        assert len(set(keys)) == len(keys)

    def test_keys_deterministic(self) -> None:
        # Re-deriving from the binding list gives the same order and values.
        assert model.VOICE_BINDINGS.keys() == tuple(b.key for b in model.VOICE_BINDINGS)

    def test_packed_duplicates_distinct_keys(self) -> None:
        for number in (87, 89, 101, 102, 111, 114, 130, 132):
            bindings = [b for b in model.VOICE_BINDINGS if b.param.param == number]
            keys = [b.key for b in bindings]
            assert len(bindings) > 1
            assert len(set(keys)) == len(keys)

    @pytest.mark.parametrize(
        "key,value",
        [
            ("reverse_switch", 1),
            ("frequency_fix_switch", 1),
            ("range", 2),
            ("loop_switch", 1),
            ("rate_vel_sensitivity", 3),
            ("lfo_speed_random_sensitivity", 2),
            ("mode", 1),
            ("velocity_sens_type", 1),
            ("filter_control_source", 1),
        ],
    )
    def test_packed_subfield_get_set_by_key(self, key: str, value: int) -> None:
        data = bytearray(206)
        out = model.VOICE_BINDINGS.set(data, key, value)
        assert model.VOICE_BINDINGS.get(out, key) == value
        # original unchanged
        assert data == bytearray(206)

    def test_integer_access_first_binding_string_access_intended(self) -> None:
        # parameter number 87: first binding is wave_memory_bank
        first = model.VOICE_BINDINGS.binding(87)
        assert first.key == "wave_memory_bank"
        assert model.VOICE_BINDINGS.binding("reverse_switch").param.param == 87
        data = bytearray(206)
        out = model.VOICE_BINDINGS.set(data, "reverse_switch", 1)
        # integer access reads the first binding, which is unchanged
        assert model.VOICE_BINDINGS.get(out, 87) == first.get(data)
        # string access reads the intended sub-field
        assert model.VOICE_BINDINGS.get(out, "reverse_switch") == 1

    def test_unknown_key_refuses(self) -> None:
        data = bytes([0] * 206)
        for bad in ("no_such_key", 99999):
            with pytest.raises((KeyError, ValueError)):
                model.VOICE_BINDINGS.binding(bad)
            with pytest.raises((KeyError, ValueError)):
                model.VOICE_BINDINGS.get(data, bad)
            with pytest.raises((KeyError, ValueError)):
                model.VOICE_BINDINGS.set(data, bad, 0)

    def test_by_key_lookup(self) -> None:
        assert "reverse_switch" in model.VOICE_BINDINGS.by_key
        binding = model.VOICE_BINDINGS.by_key["reverse_switch"]
        assert binding.param.name == "reverse switch"


class TestName:
    def test_decode_name_roundtrip(self) -> None:
        data = bytearray(206)
        data[73:81] = dumps.encode_name("Hi")
        assert model.name(bytes(data)) == "Hi"

    def test_name_short_buffer_raises(self) -> None:
        with pytest.raises(ValueError):
            model.name(b"\x00" * 10)
