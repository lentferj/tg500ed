#!/usr/bin/env python3
"""H06: bulk-protect round-trip on one internal record.

Bulk protect is turned off with a parameter change, one voice is renamed by a
bulk dump, read back, restored from H02, and bulk protect is restored in a
``finally``.  The setup record is compared with H02 afterwards.
"""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tg500 import backup, banks, dumps  # noqa: E402
from tg500.bridge import Bridge, RtMidiTransport  # noqa: E402
from tg500.undo import SessionGate, WriteSession  # noqa: E402
from tools.h05_gated_writes import (  # noqa: E402
    DEVICE_NUMBER,
    H02_DIR,
    PORT,
    _arm_safety,
    _by_addr,
    _load_h02,
    _protect_byte,
    _set_protect,
)


def main() -> int:  # noqa: C901, PLR0912, PLR0915 - one linear hardware recipe
    manifest = _load_h02()
    by_addr = _by_addr(manifest)
    entry = by_addr.get(("voice", 0, 0))
    if entry is None:
        raise SystemExit("H02 has no Int1 voice 000")
    original = backup._load_record(H02_DIR, entry)
    digest = hashlib.sha256(original.data).hexdigest()

    transport = RtMidiTransport(PORT)
    device = Bridge(banks.TG500, transport, device_number=DEVICE_NUMBER)
    gate: SessionGate | None = None
    protect_before = -1
    summary: dict[str, object] = {}
    try:
        protect_before = _protect_byte(device)
        print(f"bulk protect before: {protect_before} (expected 1)")
        if protect_before != 1:
            raise SystemExit("FAIL: bulk protect is not on before H06")

        before = device.read_record(dumps.FMT_VOICE, 0, 0)
        if before.data != original.data:
            raise SystemExit("FAIL: Int1 voice 000 differs from H02 before writing")

        gate = _arm_safety(device)
        session = WriteSession(device)

        gate.check("H06 disable bulk protect")
        _set_protect(device, 0)
        if _protect_byte(device) != 0:
            raise SystemExit("FAIL: bulk protect did not turn off")
        print("bulk protect off for the write window")

        modified = replace(
            before,
            data=bytes(before.data[: dumps.NAME_SLICE.start])
            + dumps.encode_name("H06TEST")
            + bytes(before.data[dumps.NAME_SLICE.stop :]),
        )
        session.write(modified, action="H06 rename Int1 voice 000")
        written = device.read_record(dumps.FMT_VOICE, 0, 0)
        if written.name != "H06TEST":
            raise SystemExit(f"FAIL: read back name is {written.name!r}")
        print(f"  wrote + read back: name={written.name!r}")

        session.write(original, action="H06 restore Int1 voice 000")
        restored = device.read_record(dumps.FMT_VOICE, 0, 0)
        if restored.data != original.data:
            raise SystemExit("FAIL: restore did not match H02")
        print(f"  restored from H02: byte-identical (sha256 {digest[:16]}...)")
        summary = {
            "target": "Int1 voice 000",
            "sha256_data": digest,
            "protect_before": protect_before,
            "write_readback": "ok",
            "restore_readback": "ok",
        }
    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        if gate is not None and gate.armed:
            try:
                WriteSession(device).write(original, action="H06 emergency restore")
                print("  emergency-restored Int1 voice 000 from H02")
            except Exception as restore_exc:
                print(f"  RESTORE FAILED: {restore_exc}", file=sys.stderr)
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

    print("\nH06 SUMMARY")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
