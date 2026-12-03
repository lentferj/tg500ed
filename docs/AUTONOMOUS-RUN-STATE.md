# Autonomous run state

Resumable checklist for `docs/AUTONOMOUS-RUN-PROMPT.md`.
Update after every atomic task.

## Current position

- Phase: T26b — initial-data transcription and `init`
- Next action: transcribe E1 p. 283 (initial performance) into `tg500/initial.py`
- Last completed card: T26 (commit `1cd636a`)

## Cards

| Card | Status | Commit | Notes |
|---|---|---|---|
| T26b initialize records | in progress | — | E1 pp. 283–293 |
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
| T26b.1 transcribe initial performance (E1 p. 283) | todo | — | `tg500/initial.py` |
| T26b.2 transcribe initial normal voice (p. 284) | todo | — | `tg500/initial.py` |
| T26b.3 transcribe DR Kit (p. 285) | todo | — | `tg500/initial.py` |
| T26b.4 transcribe DR Zones (p. 287) | todo | — | `tg500/initial.py` |
| T26b.5 transcribe DR GMIDI (p. 289) | todo | — | `tg500/initial.py` |
| T26b.6 transcribe DR Efect (p. 291) | todo | — | `tg500/initial.py` |
| T26b.7 transcribe initial multi (p. 293) | todo | — | `tg500/initial.py` |
| T26b.8 implement `init` command | todo | — | `tg500ed/cli.py` |
| T26b.9 write `tests/test_cli_init.py` | todo | — | focused tests |
| T26b.10 full gate + run log + commit | todo | — | |

## Model ledger

| Task | Model | Result |
|---|---|---|
| — | — | — |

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
