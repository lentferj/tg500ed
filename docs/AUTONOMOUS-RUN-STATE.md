# Autonomous run state

Resumable checklist for `docs/AUTONOMOUS-RUN-PROMPT.md`.
Update after every atomic task.

## Current position

- Phase: RUN COMPLETE. All software cards, D01-D03, the branch review and the hardware
  cards H01-H09 are done. H04 measured the full effect map; H07 exercised the PC table,
  all 12 switches and one init record of each kind, restoring everything. H08's post-H07
  read comparison found every stored record matches H02; only the two volatile edit
  buffers differ. The final gate is green with 1244 tests + 1 skipped hardware module,
  86% overall coverage. `make hardware-test` passes 6/6.
- Next action: none. Optional follow-ups are listed below.
- Last completed card: H07/H08 hardware close-out (hardware suite commit `f900720`)

RUN COMPLETE
- **T26b is DONE. Do not redo it, do not edit `tg500/initial.py` or
  `tests/test_initial.py` again unless a review finding explicitly requires it.**

## Cards

| Card | Status | Commit | Notes |
|---|---|---|---|
| T26b initialize records | done | d22faa1 | real chart values, kit= support, cli.py 100% coverage; run log 632e8a5 |
| T27 import/export/send/store | done | d6d9aa2 | run log acbe3d3 |
| T28 sysex library | done | 572c9cf | run log 4967f61 |
| T29 render/spec/JSON | done | 5f23541 | run log daae644 |
| T30 browser shell | done | ce04508 | run log b0193ff
| T31 voice common/osc | done | f4dc0e8 | run log bab50a0 |
| T32 voice pitch/LFO | done | 9130c9c | run log 9c1c08a |
| T33 voice amp/filter | done | 28b190a | run log eae26a0 |
| T34 voice filter EG/controllers | done | b813dc8 | run log d1a33fc |
| T35 effects editor | done | 2c4e7e6 | run log fda7dc1 |
| T36 performance editor | done | 51f3e07 | run log bd18532 |
| T37 multi editor | done | dbafb5a | run log b714d16 |
| T38 drum editor | done | 51a1ccb | run log cd2bc41 |
| T39 setup editor | done | 341579e | run log 133fbef |
| T40 library browser | done | b2dab6f | run log 3d17a30 |
| T41 library import/capture/dedupe | done | 6f6ae1c | run log 718ede7 |
| T42 library send/preview | done | 74b8a17 | run log d3db7e9 |
| T43 backup/restore/undo UI | done | 2b9b515 | run log f968779 |
| T44 demo/screenshots/help | done | c3947e6 | run log 22a7467 |
| H01 inventory | done | 0329b2c | orchestrator only; bench facts in RESOLUTION_NOTES.md |
| H02 app backup | done | 4fbe167 | 212 verified records; matches pre-impl except no-reply drum edit buffer |
| H03 decode verification | done | e96a5d1 | 215 confirmed params; PC table 128×2, 91 effects, setup bytes verified; offset64/32/128 zero-wire limitation documented |
| H04 effect sweep | done | 9fa0de7 | 91 types, 712 params, 0 empty; types 1/6/90 spot-checked; map `tg500/data/effects.json` |
| H05 first gated writes | done | d016f7d | voice/perf/multi/setup renamed+toggled, read back, restored from H02; protect off during writes, restored in finally; run log 2081111 |
| H06 bulk protect round-trip | done | 3e3b61c | voice 000 restored; protect 1 |
| H07 PC table/switches/init | done | f900720 | PC entry write/read/restore; init voice/perf/multi/drum write/restore; all 12 switches with EXIT; stored state matches H02 |
| H08 final regression | done | f900720 | post-H07: 210/210 readable stored records match H02; voice+multi edit buffers drift; backup final9 had 5 read timeouts |
| H09 SY85 | done | b1d7707 | offline; differences documented in RESOLUTION_NOTES.md H09; profile stays read-only/unverified |
| D01 documentation | done | 063c3c1 | PROTOCOL, STATUS, KEY-MAP, DISCLAIMER, QUALITY_CHECKS, TODO, LICENSE reviewed; gate green |
| D02 full QA | done | — | make check green; no defects found |
| D03 final run log | done | ffcd0be | final run log appended; hardware result, backups, coverage, model usage, risks recorded |
| Branch review | done | 2986c08 | 3 review streams; 41 findings fixed or covered; final gate 1244 tests |

## T26b atomic tasks

| Task | Status | Model | Output |
|---|---|---|---|
| T26b.1 transcribe initial performance (E1 p. 283) | done | `openrouter/nvidia/nemotron-3.5-super-vl:free` | `/tmp/opencode/initial-performance.json` |
| T26b.2 transcribe initial normal voice (p. 284) | done | `openrouter/nvidia/nemotron-3.5-super-vl:free` | `/tmp/opencode/initial-voice.json` |
| T26b.3 transcribe DR Kit (p. 285) | done | `openrouter/nvidia/nemotron-3.5-super-vl:free` | `/tmp/opencode/initial-drum-kit.json` |
| T26b.4 transcribe DR Zones (p. 287) | done | `openrouter/nvidia/nemotron-3.5-super-vl:free` | `/tmp/opencode/initial-drum-zones.json` |
| T26b.5 transcribe DR GMIDI (p. 289) | done | `openrouter/nvidia/nemotron-3.5-super-vl:free` | `/tmp/opencode/initial-drum-gmidi.json` |
| T26b.6 transcribe DR Efect (p. 291) | done | `openrouter/nvidia/nemotron-3.5-super-vl:free` | `/tmp/opencode/initial-drum-efect.json` |
| T26b.7 transcribe initial multi (p. 293) | done | `openrouter/nvidia/nemotron-3.5-super-vl:free` | `/tmp/opencode/initial-multi.json` |
| T26b.8 build `tg500/initial.py` from the JSON charts | done | `opencode-go/beam-contributor#high` | real values set |
| T26b.9 implement `init` command incl. `--kit` | done | `opencode-go/beam-contributor#high` | cli.py updated |
| T26b.10 write `tests/test_cli_init.py` | done | `opencode-go/beam-contributor#high` | 2 tests |
| T26b.11 full gate + run log + commit | done | orchestrator | make check green |

## Model ledger

| Task | Model | Result |
|---|---|---|
| T26b.1–T26b.7 transcription | `openrouter/nvidia/nemotron-3.5-super-vl:free` | all seven JSON charts written; no unclear cells |
| T26b.8 first attempt | `opencode-go/beam-contributor#high` | rejected: shallow `data_min` fill, charts ignored |
| T26b.8 acceptance gate | orchestrator | `tests/test_initial.py` red: real values and `kit=` required |
| H03 decode verification | orchestrator (no model) | 215 params confirmed; PC table 128×2, 91 effects, setup bytes verified; offset64/32/128 zero-wire limitation documented |

## Hardware ledger

- Pre-implementation backup:
  `~/git-repos/tg500ed-backups/2026-12-03-pre-implementation/`
- Manifest records: 213 (212 checksum-valid; edit-drum no reply)
- Run backup: `/home/lentferj/git-repos/tg500ed/backups/2026-12-03-autonomous/`
- Run backup records: 212 (all checksum-valid; SHA-256 matches pre-implementation)
- Port: ESI M4U XT MIDI 4
- Bulk protect: on (H01)
- H05 safety backup: `backups/2026-12-03-autonomous/pre-h05-20261203-235203/` (212 records, checksum-clean)
- H05 bench finding: bulk-dump writes are silently ignored while bulk protect is on; they require protect off (confirms E1). Protect toggled via parameter change group4/sub0/param6.
- H04 map: `tg500/data/effects.json` (91 types, 712 logical parameters, 0 empty). First attempt empty due stale baseline/no settle; fxsweep now reads current buffer per parameter, settles 0.15 s, preflights and refuses incomplete maps. Spot checks: types 1, 6, 90 all match. The 139 two-slot rows are 16-bit big-endian pairs; `param_slots`/`encode_slots` read/write them, while `param_slot` remains strict. Hardware check: type 17 P1 set to 400 through `set-fx edit`, read back 400, edit buffer restored from H02.
- H06 safety backup: `backups/2026-12-03-autonomous/pre-h05-20261204-001336/` (212 records); voice 000 restored; protect 1.
- H07 final: PC entry 127 written from bank 3/program 63 to 0/0 through the gated setup write, read back, then setup restored byte-identically. Init voice 000, performance 000, multi 000 and drum 063 were written, read back, and restored. All 12 switches were pressed/released with EXIT after each; stored records still match H02. The earlier corrupted voice 000 was restored and re-verified.
- H08 final: full resilient read comparison after H07 found 210/210 readable stored records match H02; only the voice and multi edit buffers differ (volatile). `backups/2026-12-04-autonomous-final9/` has 208 records with 5 read timeouts, so the read comparison is the authoritative pass. Protect is 1.
- Hardware test suite: `tests/test_hardware.py` (6 read-only tests) runs with `TG500ED_HARDWARE=1 make hardware-test`; normal `make check` skips it.

## Review ledger

| Finding | Severity | Status | Fix commit |
|---|---|---|---|
| SY85 writes could send parameter changes | high | fixed: `send_param` refuses read-only profiles | de4af13 |
| Backup skipped-record manifest incomplete | high | fixed: skipped/skipped_count read/write + tests | 2986c08/de4af13 |
| Real-time bytes could desync frame splitting | high | fixed: `split_sysex(with_positions=True)`; bridge uses raw end index | 5640dd8 |
| Voice screen `values()` always zero | high | fixed: `Binding.get(data)` | 5640dd8 |
| db-rate/tag/note escaped KeyError on missing id | high | fixed: `CliError` | 5640dd8 |
| CLI export/send/store/db-* untested | high | fixed: `tests/test_cli_export_db.py` (26 tests) | 5640dd8 |
| TUI screens at 0% coverage | high | fixed: `tests/test_screens_coverage.py` (16) + flows (27) | 5640dd8/8d048d8 |
| init variants/regressions untested | high | fixed: kit/key/refusal and backup/bridge/banks tests | 5640dd8 |
| Tautological TUI tests | medium | strengthened in place + `test_app_nav.py` | 5640dd8 |
| Stale test counts in docs | medium | updated to 1244 | final docs commit |
| Remaining low UI coverage | low | accepted: defensive/UI branches, no known defect | — |
