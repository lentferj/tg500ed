# Autonomous run state

Resumable checklist for `docs/AUTONOMOUS-RUN-PROMPT.md`.
Update after every atomic task.

## Current position

- Phase: T26b redo — the committed `tg500/initial.py` is shallow (it sets only a few
  top-level values and ignores the chart values and the four drum kits).
- Acceptance gate: **untracked `tests/test_initial.py` is red (8 failing tests)**. It
  requires the real E1 values and an `initial_record(..., kit=...)` argument. Do not
  delete or weaken it; make it pass, then add it to the card commit.
- Next action: fix `tg500/initial.py` against `/tmp/opencode/initial-*.json`, then add
  `tests/test_cli_init.py` and finish T26b.
- Last completed card: T26 (commit `1cd636a`)

## Cards

| Card | Status | Commit | Notes |
|---|---|---|---|
| T26b initialize records | done | 98b45a6 | real chart values, kit= support; run log e96e705 |
| T27 import/export/send/store | todo | — | |
| T28 sysex library | todo | — | |
| T29 render/spec/JSON | todo | — | |
| T30 browser shell | todo | — | |
| T31 voice common/osc | todo | — | |
| T32 voice pitch/LFO | todo | — | |
| T33 voice amp/filter | todo | — | |
| T34 voice filter EG/controllers | todo | — | |
| T35 effects editor | todo | — | needs H04 map |
| T36 performance editor | todo | — | |
| T37 multi editor | todo | — | |
| T38 drum editor | todo | — | |
| T39 setup editor | todo | — | |
| T40 library browser | todo | — | |
| T41 library import/capture/dedupe | todo | — | |
| T42 library send/preview | todo | — | |
| T43 backup/restore/undo UI | todo | — | |
| T44 demo/screenshots/help | todo | — | |
| H01 inventory | todo | — | orchestrator only |
| H02 app backup | todo | — | verify against 213-record manifest |
| H03 decode verification | todo | — | |
| H04 effect sweep | todo | — | writes edit buffer |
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

## Hardware ledger

- Pre-implementation backup:
  `~/git-repos/tg500ed-backups/2026-12-03-pre-implementation/`
- Manifest records: 213 (verify again in H02)
- Run backup: not taken
- Port: not probed
- Bulk protect: unknown

## Review ledger

| Finding | Severity | Status | Fix commit |
|---|---|---|---|
| — | — | — | — |
