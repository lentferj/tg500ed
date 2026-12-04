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
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""Opt-in read-only checks against a real TG500.

Run with:

    TG500ED_HARDWARE=1 make hardware-test

The module is skipped unless ``TG500ED_HARDWARE=1``; `make check` never opens
a port.  Override the port or the reference backup with ``TG500ED_PORT`` and
``TG500ED_BACKUP``.  No test here writes to the unit.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.hardware

if os.environ.get("TG500ED_HARDWARE") != "1":
    pytest.skip("set TG500ED_HARDWARE=1 to run hardware tests", allow_module_level=True)

from tg500 import backup, banks, dumps, effects  # noqa: E402
from tg500.bridge import Bridge, RtMidiTransport  # noqa: E402

PORT = os.environ.get("TG500ED_PORT", "ESI M4U XT MIDI 4")
DEVICE_NUMBER = int(os.environ.get("TG500ED_DEVICE_NUMBER", "15"))
BACKUP_DIR = Path(
    os.environ.get(
        "TG500ED_BACKUP",
        "backups/2026-12-03-autonomous",
    )
)
MAP_PATH = Path(
    os.environ.get(
        "TG500ED_FX_MAP",
        "tg500/data/effects.json",
    )
)


def _bridge() -> Bridge:
    return Bridge(
        banks.TG500,
        RtMidiTransport(PORT, timeout=10.0),
        timeout=10.0,
        device_number=DEVICE_NUMBER,
    )


def _manifest() -> backup.Manifest:
    if not (BACKUP_DIR / "manifest.json").is_file():
        pytest.skip(f"no reference backup at {BACKUP_DIR}")
    return backup.read_manifest(BACKUP_DIR)


def _read_record_or_none(device: Bridge, fmt: str, mt: int, mn: int) -> bytes | None:
    """Read one record's data, reopening a dropped port; ``None`` on no reply.

    A dropped reply can leave the bridge's stream out of phase, so each
    retry goes through a fresh port.  A port that will not reopen ends the
    record's retries as an ordinary failure instead of an error, so one
    record is reported rather than the whole run aborting.
    """
    for attempt in range(4):
        try:
            return device.read_record(fmt, mt, mn).data
        except Exception:
            if attempt + 1 < 4:
                try:
                    device.transport.reopen(settle=0.2)
                except Exception:
                    return None
    return None


def test_detect_identifies_the_tg500() -> None:
    device = _bridge()
    try:
        found = device.detect()
    finally:
        device.transport.close()

    assert found is not None
    assert found.name == "tg500"
    assert found.verified is True


def test_setup_matches_the_reference_backup() -> None:
    manifest = _manifest()
    entry = next(
        record
        for record in manifest.records
        if record.kind == "setup" and record.mt == 0 and record.mn == 0
    )
    original = backup._load_record(BACKUP_DIR, entry)
    device = _bridge()
    try:
        current = device.read_record(dumps.FMT_SETUP, 0, 0)
    finally:
        device.transport.close()

    assert current.data == original.data


def test_key_records_match_the_reference_backup() -> None:
    manifest = _manifest()
    by_addr = {(entry.kind, entry.mt, entry.mn): entry for entry in manifest.records}
    targets = (
        ("voice", dumps.FMT_VOICE, 0, 0),
        ("performance", dumps.FMT_PERF, 0, 0),
        ("multi", dumps.FMT_MULTI, 0, 0),
        ("drum", dumps.FMT_DRUM, 0, 63),
    )
    device = _bridge()
    try:
        for kind, fmt, mt, mn in targets:
            entry = by_addr.get((kind, mt, mn))
            if entry is None:
                continue
            original = backup._load_record(BACKUP_DIR, entry)
            current = device.read_record(fmt, mt, mn)
            assert current.data == original.data, f"{kind} mt={mt} mn={mn} drifted"
    finally:
        device.transport.close()


def test_all_stored_records_match_the_reference_backup() -> None:
    manifest = _manifest()
    device = _bridge()
    failures: list[str] = []
    try:
        for entry in manifest.records:
            if entry.mt == 127:
                # Edit buffers are volatile and are not part of the stored state.
                continue
            original = backup._load_record(BACKUP_DIR, entry)
            current = _read_record_or_none(device, entry.fmt, entry.mt, entry.mn)
            if current is None:
                failures.append(f"{entry.kind} mt={entry.mt} mn={entry.mn}: no reply")
            elif current != original.data:
                failures.append(f"{entry.kind} mt={entry.mt} mn={entry.mn}: drift")
    finally:
        device.transport.close()

    assert failures == []


def test_pc_table_has_the_documented_shape() -> None:
    device = _bridge()
    try:
        setup = device.read_record(dumps.FMT_SETUP, 0, 0)
    finally:
        device.transport.close()

    assert len(setup.data) == 288
    entries = [setup.data[32 + 2 * index : 34 + 2 * index] for index in range(128)]
    assert len(entries) == 128
    assert all(len(entry) == 2 for entry in entries)


def test_effect_map_is_complete() -> None:
    if not MAP_PATH.is_file():
        pytest.skip(f"no measured effect map at {MAP_PATH}")
    mapping = effects.load_map(MAP_PATH)
    empty = [
        (type_number, logical)
        for type_number, measured in mapping.types.items()
        for parameter in measured.parameters
        if not parameter.slots
        for logical in (parameter.logical,)
    ]

    assert len(mapping.types) == 91
    assert empty == []
