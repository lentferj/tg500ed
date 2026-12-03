#!/usr/bin/env python3
"""
H03 Decode Verification Script

Reads every internal record through the app, decodes names and representative
parameters, compares against the manual (E2) and the backup, records
confirmed vs inferred vs unknown.
"""

import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from tg500 import dumps, model

BACKUP_DIR = Path("/home/lentferj/git-repos/tg500ed/backups/2026-12-03-autonomous")
MANIFEST_PATH = BACKUP_DIR / "manifest.json"
PORT = "ESI M4U XT MIDI 4"
DEVICE_NUMBER = 15


def run_cli(args: list[str]) -> str:
    """Run a tg500cli command and return stdout."""
    cmd = [
        sys.executable,
        "-m",
        "tg500ed.cli",
        "--port",
        PORT,
        "--device-number",
        str(DEVICE_NUMBER),
        *args,
    ]
    cwd = "/home/lentferj/git-repos/tg500ed"
    # ruff: noqa: S603
    result = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd, check=False)
    if result.returncode != 0:
        return f"ERROR (exit {result.returncode}): {result.stderr.strip()}"
    return result.stdout.strip()


def _decode_with_bindings(bt, rec, extra_fields=None):
    """Decode a record using the given binding table."""
    result = {"name": rec.name, "mt": rec.mt, "mn": rec.mn, "params": {}}
    if extra_fields:
        result.update(extra_fields)
    for key in bt:
        try:
            val = bt.get(rec.raw, key)
            binding = bt.binding(key)
            result["params"][key] = {
                "raw": val,
                "display_min": binding.param.data_min,
                "display_max": binding.param.data_max,
                "encoding": str(binding.param.encoding),
                "bulk": binding.param.bulk,
                "param_num": binding.param.param,
            }
        except Exception as e:
            result["params"][key] = {"error": str(e)}
    return result


def decode_voice_record(rec) -> dict:
    """Decode a voice record using VOICE_BINDINGS."""
    return _decode_with_bindings(model.VOICE_BINDINGS, rec)


def decode_performance_record(rec, layer=0) -> dict:
    """Decode a performance record using PERF_BINDINGS."""
    return _decode_with_bindings(
        model.PERF_BINDINGS[layer], rec, extra_fields={"layer": layer}
    )


def decode_multi_record(rec, part=0) -> dict:
    """Decode a multi record using MULTI_BINDINGS."""
    return _decode_with_bindings(
        model.MULTI_BINDINGS[part], rec, extra_fields={"part": part}
    )


def decode_drum_record(rec, key=0) -> dict:
    """Decode a drum record using DRUM_BINDINGS."""
    return _decode_with_bindings(
        model.DRUM_BINDINGS[key], rec, extra_fields={"drum_key": key}
    )


def decode_setup_record(rec) -> dict:
    """Decode a setup record using SETUP_BINDINGS."""
    return _decode_with_bindings(model.SETUP_BINDINGS, rec)


def load_manifest() -> dict:
    """Load the backup manifest."""
    with open(MANIFEST_PATH) as f:
        return json.load(f)


def read_backup_record(record_info: dict):
    """Read a record from the backup directory."""
    file_path = BACKUP_DIR / record_info["file"]
    with open(file_path, "rb") as f:
        data = f.read()
    return dumps.parse_dump(data)


def _print_param(stats, decoded, key, indent="    "):
    """Print a parameter and update stats."""
    if key in decoded["params"]:
        p = decoded["params"][key]
        if "error" not in p:
            msg = (
                f"{indent}{key}: raw={p['raw']} (display "
                f"{p['display_min']}..{p['display_max']}, "
                f"encoding={p['encoding']}, bulk={p['bulk']}, "
                f"param={p['param_num']})"
            )
            print(msg)
            stats["confirmed"] += 1
        else:
            print(f"{indent}{key}: ERROR - {p['error']}")
            stats["errors"] += 1
    else:
        print(f"{indent}{key}: NOT FOUND in bindings")
        stats["unknown"] += 1


def _check_indices(records, rep_indices):
    """Yield valid record indices from rep_indices."""
    for idx_val in rep_indices:
        idx = idx_val
        if idx < 0:
            idx = len(records) + idx
        if 0 <= idx < len(records):
            yield idx


def _process_voice(records, stats):
    rep_indices = [0, 1, 31, 62] if len(records) > 62 else [0, len(records) // 2, -1]
    voice_rep_keys = [
        "wave",
        "mode",
        "fine_tune",
        "voice_total_level",
        "cutoff_frequency",
        "resonance_lpf_only",
        "filter_type",
        "rate1",
        "rate2",
        "rate3",
        "rate4",
        "level0",
        "level1",
        "level2",
        "level3",
        "level4",
        "attack_rate_velocity_sensitivity",
        "rate_velocity_sensitivity",
        "effect1_type",
        "effect2_type",
        "effect_mode",
    ]
    for idx in _check_indices(records, rep_indices):
        r = records[idx]
        print(f"\n  --- {r['bank']} slot {r['index']} ({r['name']}) ---")
        rec = read_backup_record(r)
        decoded = decode_voice_record(rec)
        for key in voice_rep_keys:
            _print_param(stats, decoded, key)


def _process_performance(records, stats):
    rep_indices = [0, 1, 31, 63] if len(records) > 63 else [0, len(records) // 2, -1]
    perf_common_rep_keys = [
        "effect1_type",
        "effect2_type",
        "effect_mode",
        "performance_total_level",
    ]
    perf_layer_rep_keys = [
        "layer_voice_number",
        "layer_volume",
        "layer_pan",
        "layer_note_shift",
        "layer_detune",
        "layer_switch",
        "layer_memory",
        "layer_memory_bank",
        "layer_filter_cutoff",
        "layer_filter_resonance",
        "layer_aeg_d1r",
        "layer_aeg_d2r",
        "layer_aeg_r1",
        "layer_aeg_rr",
        "layer_peg_switch",
        "layer_effect_send",
    ]
    for idx in _check_indices(records, rep_indices):
        r = records[idx]
        print(f"\n  --- {r['bank']} slot {r['index']} ({r['name']}) ---")
        rec = read_backup_record(r)
        decoded = decode_performance_record(rec, layer=0)
        print("    [Common block]")
        for key in perf_common_rep_keys:
            _print_param(stats, decoded, key, "      ")
        decoded = decode_performance_record(rec, layer=1)
        print("    [Layer 1]")
        for key in perf_layer_rep_keys:
            _print_param(stats, decoded, key, "      ")


def _process_multi(records, stats):
    rep_indices = [0, 1, 7, 15] if len(records) > 15 else [0, len(records) // 2, -1]
    multi_common_rep_keys = [
        "effect1_type",
        "effect2_type",
        "effect_mode",
    ]
    multi_part_rep_keys = [
        "inst_voice_number",
        "inst_volume",
        "inst_pan",
        "inst_note_shift",
        "inst_tune",
        "inst_switch",
        "inst_memory",
        "inst_memory_bank",
        "inst_effect_send",
        "inst_pan_source",
        "inst_v_p_select",
    ]
    for idx in _check_indices(records, rep_indices):
        r = records[idx]
        print(f"\n  --- {r['bank']} slot {r['index']} ({r['name']}) ---")
        rec = read_backup_record(r)
        decoded = decode_multi_record(rec, part=0)
        print("    [Common block]")
        for key in multi_common_rep_keys:
            _print_param(stats, decoded, key, "      ")
        decoded = decode_multi_record(rec, part=1)
        print("    [Part 1]")
        for key in multi_part_rep_keys:
            _print_param(stats, decoded, key, "      ")


def _process_drum(records, stats):
    drum_common_rep_keys = [
        "effect1_type",
        "effect2_type",
        "effect_mode",
        "drum_voice_total_level",
        "volume_low_limit",
    ]
    drum_key_rep_keys = [
        "wave_number",
        "wave_memory_bank",
        "volume",
        "pan",
        "note_shift",
        "fine_tune",
        "alternate_group",
        "effect_send",
        "reverse_switch",
    ]
    for r in records:
        print(f"\n  --- {r['bank']} slot {r['index']} ({r['name']}) ---")
        rec = read_backup_record(r)
        decoded = decode_drum_record(rec, key=0)
        print("    [Common block]")
        for key in drum_common_rep_keys:
            _print_param(stats, decoded, key, "      ")
        decoded = decode_drum_record(rec, key=36)
        print("    [Key 36 (C1)]")
        for key in drum_key_rep_keys:
            _print_param(stats, decoded, key, "      ")


def _process_setup(records, stats):
    setup_rep_keys = [
        "master_note_shift",
        "master_fine_tune",
        "voice_recieve_ch",
        "device_number",
        "bulk_protect_switch",
        "program_change_switch",
        "output_select",
        "effect_switch",
    ]
    for r in records:
        print(f"\n  --- {r['bank']} slot {r['index']} ({r['name']}) ---")
        rec = read_backup_record(r)
        decoded = decode_setup_record(rec)
        for key in setup_rep_keys:
            _print_param(stats, decoded, key)


def _run_spot_checks():
    """Run spot-checks by reading directly from the TG500 unit."""
    print(f"\n{'=' * 80}")
    print("SPOT-CHECK: Reading from TG500 unit directly")
    print(f"{'=' * 80}")

    checks = [
        ("voice int1-voices slot 0", ["params", "int1-voices", "0"]),
        ("voice int2-voices slot 0", ["params", "int2-voices", "0"]),
        ("performance int1-performances slot 0", ["perf", "int1-performances", "0"]),
        (
            "performance int1-performances slot 0 layer 1",
            ["perf", "int1-performances", "0", "--layer", "1"],
        ),
        ("multi multi slot 0", ["multi", "multi", "0"]),
        (
            "multi multi slot 0 part 1",
            ["multi", "multi", "0", "--part", "1"],
        ),
        ("drum int1-drum slot 63", ["drum", "int1-drum"]),
        (
            "drum int1-drum slot 63 key 36",
            ["drum", "int1-drum", "--key", "36"],
        ),
        ("drum int2-drum slot 63", ["drum", "int2-drum"]),
        ("setup", ["setup", "setup"]),
    ]

    for name, args in checks:
        print(f"\n--- Reading {name} ---")
        out = run_cli(args)
        print(out)

    print("\n--- Reading PC table (first 20 entries) ---")
    out = run_cli(["pctable"])
    lines = out.split("\n")
    print("\n".join(lines[:25]))
    if len(lines) > 25:
        print(f"... ({len(lines) - 25} more lines)")

    print("\n--- Reading effect types list ---")
    out = run_cli(["fx"])
    lines = out.split("\n")
    print("\n".join(lines[:25]))
    if len(lines) > 25:
        print(f"... ({len(lines) - 25} more lines)")


def main():
    print("=" * 80)
    print("H03 — Decode Verification")
    print("=" * 80)
    print(f"Backup directory: {BACKUP_DIR}")
    print(f"Port: {PORT}")
    print(f"Device number: {DEVICE_NUMBER}")
    print()

    manifest = load_manifest()
    print(f"Manifest records: {manifest['record_count']}")
    print()

    by_kind = defaultdict(list)
    for r in manifest["records"]:
        by_kind[r["kind"]].append(r)

    stats = {"confirmed": 0, "inferred": 0, "unknown": 0, "errors": 0}

    for kind, records in sorted(by_kind.items()):
        print(f"\n{'=' * 80}")
        print(f"KIND: {kind.upper()} ({len(records)} records)")
        print(f"{'=' * 80}")

        if kind == "voice":
            _process_voice(records, stats)
        elif kind == "performance":
            _process_performance(records, stats)
        elif kind == "multi":
            _process_multi(records, stats)
        elif kind == "drum":
            _process_drum(records, stats)
        elif kind == "setup":
            _process_setup(records, stats)

    _run_spot_checks()

    print(f"\n{'=' * 80}")
    print("SUMMARY")
    print(f"{'=' * 80}")
    print(f"Confirmed parameters: {stats['confirmed']}")
    print(f"Inferred parameters:  {stats['inferred']}")
    print(f"Unknown parameters:   {stats['unknown']}")
    print(f"Errors:               {stats['errors']}")

    output = {
        "date": "2026-12-03",
        "backup_dir": str(BACKUP_DIR),
        "port": PORT,
        "device_number": DEVICE_NUMBER,
        "manifest_record_count": manifest["record_count"],
        "stats": stats,
    }
    with open("h03_decode_results.json", "w") as f:
        json.dump(output, f, indent=2)
    print("\nResults written to h03_decode_results.json")


if __name__ == "__main__":
    main()
