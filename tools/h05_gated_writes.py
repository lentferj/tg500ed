#!/usr/bin/env python3
"""
H05 First Gated Writes

Proves the gated write path is reversible.  For one internal voice, one internal
performance, one multi and the setup this script:

  1. reads the record off the unit and checks it equals the H02 backup (precondition);
  2. takes a fresh full safety backup and arms the shared :class:`SessionGate` with it;
  3. turns bulk protect OFF with a parameter change -- the one write the unit accepts
     while protect is on (E1: parameter changes are accepted, bulk dumps are refused);
  4. renames the record (an invented 8-character name) or, for the setup, toggles one
     benign parameter, through :class:`WriteSession` (bulk dump + read-back);
  5. reads the record back and confirms the new value;
  6. restores the original bytes from the H02 backup through :class:`WriteSession`;
  7. reads the record back and confirms it is byte-identical to H02.

The setup is handled last so that restoring its H02 bytes (which carry bulk protect =
on) closes the protect window.  Bulk protect is restored to its original value in a
``finally`` no matter what happens.  No ROM or preset bank is touched.

The invented names live only in this script and in the gitignored backups; no real
preset name is committed.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path

from tg500 import backup, banks, dumps, model
from tg500.bridge import Bridge, RtMidiTransport
from tg500.undo import SessionGate, WriteSession

REPO = Path("/home/lentferj/git-repos/tg500ed")
PORT = "ESI M4U XT MIDI 4"
DEVICE_NUMBER = 15
H02_DIR = REPO / "backups" / "2026-12-03-autonomous"
SAFETY_ROOT = REPO / "backups" / "2026-12-03-autonomous"

# group, subgroup, param of the setup bulk-protect switch (E2 setup table).
PROTECT_GROUP = 4
PROTECT_SUBGROUP = 0
PROTECT_PARAM = 6
PROTECT_BYTE = 6  # byte offset of bulk protect inside the setup record


@dataclass(frozen=True)
class Target:
    label: str
    fmt: str
    mt: int
    mn: int
    kind: str
    rename: str | None = None
    param: str | None = None


# One internal voice, one internal performance, one multi and the setup.
# Slot 0 of each internal bank; all are writable RAM, never ROM.  The setup is
# last so restoring it re-arms bulk protect.
TARGETS: tuple[Target, ...] = (
    Target("Int1 voice 000", dumps.FMT_VOICE, 0, 0, "voice", rename="H05VOICE"),
    Target(
        "Int1 performance 000",
        dumps.FMT_PERF,
        0,
        0,
        "performance",
        rename="H05PERF",
    ),
    Target("Multi 000", dumps.FMT_MULTI, 0, 0, "multi", rename="H05MULTI"),
    Target("Setup 000", dumps.FMT_SETUP, 0, 0, "setup", param="effect_switch"),
)


def _load_h02() -> backup.Manifest:
    return backup.read_manifest(H02_DIR)


def _by_addr(
    manifest: backup.Manifest,
) -> dict[tuple[str, int, int], backup.ManifestEntry]:
    return {(e.kind, e.mt, e.mn): e for e in manifest.records}


def _protect_byte(device: Bridge) -> int:
    record = device.read_record(dumps.FMT_SETUP, 0, 0)
    return model.SETUP_BINDINGS.binding("bulk_protect_switch").get(record.data)


def _set_protect(device: Bridge, value: int) -> None:
    """Change the bulk-protect byte (accepted while protect is on)."""
    device.send_param(PROTECT_GROUP, PROTECT_SUBGROUP, PROTECT_PARAM, value)
    time.sleep(0.2)


def _modified(record: dumps.Record, target: Target) -> dumps.Record:
    """Build the changed record: an invented name, or a toggled setup parameter."""
    if target.rename is not None:
        data = bytearray(record.data)
        data[dumps.NAME_SLICE] = dumps.encode_name(target.rename)
        return replace(record, data=bytes(data))
    if target.param is None:
        raise SystemExit(f"{target.label}: neither rename nor param set")
    table = model.SETUP_BINDINGS
    binding = table.binding(target.param)
    current = binding.get(record.data)
    new_value = 1 - current if binding.param.data_max == 1 else current + 1
    if new_value > binding.param.data_max:
        new_value = binding.param.data_min
    return replace(record, data=table.set(record.data, target.param, new_value))


def _verify_new(record: dumps.Record, target: Target, modified: dumps.Record) -> str:
    if target.rename is not None:
        if record.name != target.rename:
            raise SystemExit(
                f"FAIL {target.label}: name is {record.name!r}, not {target.rename!r}"
            )
        return f"name={record.name!r}"
    if record.data != modified.data:
        raise SystemExit(f"FAIL {target.label}: setup parameter did not change")
    return f"{target.param} toggled"


def _matches_h02(before: dumps.Record, original: dumps.Record, target: Target) -> bool:
    """The unit must equal H02, ignoring only the setup protect byte (now off)."""
    if target.kind != "setup":
        return before.data == original.data
    patched = bytearray(before.data)
    patched[PROTECT_BYTE] = original.data[PROTECT_BYTE]
    return bytes(patched) == original.data


def _arm_safety(device: Bridge) -> SessionGate:
    """Take a full safety backup, then arm the shared gate with it."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    safety_dir = SAFETY_ROOT / f"pre-h05-{stamp}"
    safety = backup.backup_all(device, safety_dir)
    if safety.checksum_failures:
        raise SystemExit(
            f"FAIL: safety backup has checksum failures: {safety.checksum_failures}"
        )
    print(f"safety backup: {safety.directory} ({len(safety.entries)} records)")
    gate = SessionGate()
    gate.arm(safety)
    device.gate = gate
    return gate


def _run_target(
    device: Bridge,
    session: WriteSession,
    target: Target,
    entry: backup.ManifestEntry,
) -> dict[str, object]:
    """Rename/toggle one record, read it back, then restore it from H02."""
    original = backup._load_record(H02_DIR, entry)
    before = device.read_record(target.fmt, target.mt, target.mn)
    if not _matches_h02(before, original, target):
        raise SystemExit(f"FAIL {target.label}: unit differs from H02 before any write")
    digest = hashlib.sha256(original.data).hexdigest()
    print(f"\n{target.label}: sha256(data)={digest[:16]}... name={original.name!r}")

    modified = _modified(before, target)
    session.write(modified, action=f"H05 rename {target.label}")
    written = device.read_record(target.fmt, target.mt, target.mn)
    shown = _verify_new(written, target, modified)
    print(f"  wrote + read back: {shown}")

    session.write(original, action=f"H05 restore {target.label}")
    restored = device.read_record(target.fmt, target.mt, target.mn)
    if restored.data != original.data:
        raise SystemExit(f"FAIL {target.label}: restore did not match H02")
    print(f"  restored from H02: byte-identical (sha256 {digest[:16]}...)")
    return {
        "label": target.label,
        "kind": target.kind,
        "mt": target.mt,
        "mn": target.mn,
        "sha256_data": digest,
        "write_readback": "ok",
        "restore_readback": "ok",
    }


def _emergency_restore(device: Bridge, by_addr: dict) -> None:
    """Put every target back from H02 after a failure (protect off first)."""
    if _protect_byte(device) != 0:
        _set_protect(device, 0)
    for target in TARGETS:
        entry = by_addr.get((target.kind, target.mt, target.mn))
        if entry is None:
            continue
        try:
            original = backup._load_record(H02_DIR, entry)
            WriteSession(device).write(original, action=f"H05 emergency {target.label}")
            print(f"  emergency-restored {target.label} from H02")
        except Exception as exc:
            print(f"  RESTORE FAILED for {target.label}: {exc}", file=sys.stderr)


def main() -> int:
    manifest = _load_h02()
    by_addr = _by_addr(manifest)
    print(f"H02 backup: {len(manifest.records)} records at {H02_DIR}")

    transport = RtMidiTransport(PORT)
    device = Bridge(banks.TG500, transport, device_number=DEVICE_NUMBER)
    results: list[dict[str, object]] = []
    gate: SessionGate | None = None
    protect_before = -1
    try:
        protect_before = _protect_byte(device)
        print(f"bulk protect before: {protect_before} (expected 1 = on)")
        gate = _arm_safety(device)
        session = WriteSession(device)

        gate.check("H05 disable bulk protect")
        _set_protect(device, 0)
        if _protect_byte(device) != 0:
            raise SystemExit("FAIL: could not turn bulk protect off")
        print("bulk protect off for the write window")

        for target in TARGETS:
            entry = by_addr.get((target.kind, target.mt, target.mn))
            if entry is None:
                raise SystemExit(
                    f"FAIL: H02 has no {target.kind} mt={target.mt} mn={target.mn}"
                )
            results.append(_run_target(device, session, target, entry))
    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        if gate is not None and gate.armed:
            _emergency_restore(device, by_addr)
        raise
    finally:
        if protect_before >= 0 and _protect_byte(device) != protect_before:
            _set_protect(device, protect_before)
        actual = _protect_byte(device)
        print(f"bulk protect after: {actual} (expected {protect_before})")
        if actual != protect_before:
            print("WARNING: bulk protect byte not restored", file=sys.stderr)
        if gate is not None:
            gate.disarm()
        transport.close()

    print("\nH05 SUMMARY")
    print(json.dumps({"targets": results}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
