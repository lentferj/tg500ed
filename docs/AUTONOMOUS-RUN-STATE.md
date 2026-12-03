# Autonomous run state

Resumable checklist for `docs/AUTONOMOUS-RUN-PROMPT.md`.
Update after every atomic task.

## Current position

  - Phase: H04 blocked. The full sweep produced 91 type entries but **all 712 logical
  parameters have empty slot lists**, so the map is unusable. It was moved to
  `/tmp/opencode/effects-empty-20261203.json` and removed from `tg500/data/`; the app
  must keep refusing with "no measured map" rather than use it. H04 needs a bench
  investigation of the edit-buffer/parameter-change path.
- Next action: H05 first gated writes (use H02 backup; ignore the effect map).
- Last completed card: H03 (commit `e96a5d1`)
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
| H04 effect sweep | blocked | — | 91 types, 0/712 slots measured; bad map moved to /tmp |
| H05 first gated writes | todo | — | after H02 |
| H06 bulk protect round-trip | todo | — | |
| H07 PC table/switches/init | todo | — | confirms PC-table layout |
| H08 final regression | todo | — | |
| H09 SY85 | todo | — | offline |
| D01 documentation | todo | — | |
| D02 full QA | todo | — | |
| D03 final run log | todo | — | |
| Branch review | todo | — | emulate `/review branch` |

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

## Review ledger

| Finding | Severity | Status | Fix commit |
|---|---|---|---|
| — | — | — | — |
