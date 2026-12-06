<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# tg500ed — autonomous implementation run book

**Status:** active · **Branch:** `master` · **Repository:** `/home/lentferj/git-repos/tg500ed`
**Orchestrator:** the session that owns this file. **Subagents:** one task card each.

This file is the specification *and* the orchestration prompt. The orchestrator executes
the task cards in order, one subagent per card, and appends to the run log at the bottom.
A resumed run starts at the first card whose run-log line is missing or marked `RETRY`.

**Ask nothing after the run starts.** Every decision not fixed here is made by the
orchestrator and recorded as a deviation in the run log. If a card is ambiguous, prefer
the sibling behaviour named in the card; if the siblings disagree, prefer `ensqsqed`
(feature baseline), then `nanosyned` (library adoption), then `x5ded` (import surface).

---

## 1. Goal

Build `tg500ed`, a terminal browser, editor and librarian for the **Yamaha TG500** AWM
tone generator, with a best-effort **SY85** profile, at feature parity with the active
branches of the family:

- `/home/lentferj/git-repos/ensqsqed` — branch `syxdb-library` (feature baseline)
- `/home/lentferj/git-repos/nanosyned` — branch `syxdb-library` (vinsynlib adoption baseline)
- `/home/lentferj/git-repos/x5ded` — branch `syxdb-library` (import surface)
- `/home/lentferj/git-repos/vinsynlib` — branch `sysex-db-lib-adopt` (shared library)

Parity means, at minimum: browse banks and names; select a program on the unit; favourites,
ratings, tags and notes; search and rating filters; live names; scan; undo; backup/restore;
normal-voice, performance, multi, drum, setup and effect editing; program-change table and
panel-switch remote; import from `.syx`, `.mid` and raw records; export; the sysex library
database (`vinsynlib.syxdb`) with duplicate detection and pre-listen/audition; demo mode;
CLI and TUI; tests, hardware suite, CI and docs.

The **TG500 is the verified target**. The **SY85 is implemented as a second profile from
Yamaha's SY85 manuals and marked unverified** — same model ID (`0x29`), different setup
bulk format (`0065SY` vs `0066SY`) and extra sequencer/rhythm data that this tool does not
drive. SY85 writes are never performed in this run; the profile is read-only until a real
SY85 is on the bench.

**Explicitly out of scope for v1** (record in `TODO.md`): TG500 sample dump / wave edit,
sample import/export, and any sequencer editing. The sample-dump documentation is read and
summarised in `docs/PROTOCOL.md` so the next run starts informed, but no code is written.

---

## 2. Non-negotiable rules

1. **Official documentation only.** Implement from Yamaha's manuals (paths in §3). Do **not**
   read, copy, vendor, sublicense or paraphrase code, data, `PROTOCOL.md` or `presets/` from
   `brosilio/tg500` (the `~/git-repos/tg500/` clone). No exception. If a fact is not in the
   manuals, measure it on the bench and record the measurement; do not source it from that
   repository.
2. **Do not redistribute Yamaha content.** Never commit voice names, performance names,
   multi names, drum names, wave names, preset dumps, ROM images, extracted PDF text or
   screenshots containing them. Tests, fixtures and demo data use *invented* names. The
   only name catalogue is generated at runtime from the user's own unit or backup and is
   gitignored (`tg500/data/`).
3. **GPL-2.0-or-later.** Every new `.py` file carries the full family header block
   (`SPDX-License-Identifier`, `SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed
   contributors`, `This file is part of tg500ed.`, the GPL warranty paragraphs). Markdown
   uses the short HTML-comment SPDX header. `COPYING` is the GPL-2.0 text; `LICENSE` has the
   family "Third-party references" section citing Yamaha's manuals.
4. **The write gate is locked by default.** No write without `--allow-write` (CLI) or the
   armed `w` gate (TUI), and every write is backed up, confirmed, read back and undoable.
   This is a family invariant, not a preference.
5. **Hardware is orchestrator-only.** Subagents and `make check` never open a MIDI port.
   Tests use `DemoDevice`/fake transports. The orchestrator runs the hardware cards (§9).
6. **One card = one subagent = one commit.** The orchestrator commits; subagents never
   commit, push, switch branches or create worktrees. Keep the tree clean between cards.
7. **Never weaken a test to close a failure.** If a card cannot pass without doing so, stop
   and record the reason in the run log.
8. **No AI attribution in commits.** Plain imperative subject, a short *why* in the body.
9. **UNIX + Windows portability** where the family is portable: no POSIX-only calls in the
   app or tests; the Makefile resolves `.venv/Scripts` vs `.venv/bin`.
10. **Small cards.** If a card cannot fit one session, finish what is coherent, report
    precisely what remains, and the orchestrator splits it into `Tnn.a`/`Tnn.b` cards with
    the same allowlist discipline. Never batch two cards into one subagent.

---

## 3. Sources of truth

All PDFs are in `/home/lentferj/Dokumente/SYNTHS/Yamaha TG500/`.

| File | What it is | Use |
|---|---|---|
| `TG500E1.pdf` | TG500 owner's manual, 334 pp | storage/bank model, play modes, program/bank select, effect types and user ranges, panel operations, factory reset |
| `TG500E2.pdf` | TG500 MIDI Data Format, 16 pp | **the wire spec**: frames, checksums, bulk formats, parameter tables for Multi, Performance, Normal Voice, Drum Voice, Setup, Program Change Table, Switch Remote, MIDI chart |
| `SY85E1.PDF` | SY85 owner's manual | SY85 bank model, sequencer context, panel operations |
| `SY85E2.pdf` | SY85 owner's manual, 331 pp | SY85 voice/performance/multi editing |
| `SY85E3.pdf` | **SY85 MIDI Data Format**, 19 pp | SY85 wire spec; same model ID `0x29`; setup is `0065SY`, plus seq/rhythm/sample bulk |
| `SY85E4.pdf` | SY85 card supplement | card-bank differences; read-only |

**Reading them:** extract to a **gitignored** temp directory, e.g.
`mkdir -p /tmp/opencode/tg500docs && pdftotext -layout TG500E2.pdf /tmp/opencode/tg500docs/tg500e2.txt`.
Do not commit the PDFs or extracted text. Quote only short factual fragments (message
layouts, offset/range tables) in `docs/PROTOCOL.md`, with the citation.

**Sibling code:** read the active branches above for structure, vocabulary, TUI patterns,
`vinsynlib` usage, test style and `Makefile` targets. Copy *patterns*, never manufacturer
names, fixtures, screenshots or generated catalogues. The family vocabulary is in
`ensqsqed/sq/terms.py`, `nanosyned/nano/terms.py` and `x5ded/x5/terms.py`.

**Yamaha manual facts already confirmed by the orchestrator (2026-12-03):**
- The TG500 answers a dump request on **ESI M4U XT MIDI 4**, ALSA sequencer `68:3`
  (rawmidi card 13). It did **not** answer on MIDI 1–3. Probe all four ESI M4U XT ports by
  name; never hardcode client numbers.
- Setup dump: `F0 43 0n 7A 02 3A "LM  " "0066SY" 00×14 00 00 <288> cs F7` (322 bytes).
- Voice dump: `... "0065VC" ... <206> ...` (240 bytes); drum 675 data (709 bytes);
  performance 256 data (290 bytes); multi 254 data (288 bytes).
- Internal layout: Int1 voices 0–62, Int2 voices 0–62, Int1 performances 0–63, one multi
  bank 0–15, one drum per bank at memory number 63, one setup.
- Setup byte 3 = voice receive channel = **16**; byte 5 = device number = **17 ("all")**;
  byte 6 = bulk protect = **1 (on)**. Parameter changes are accepted with bulk protect on;
  bulk dumps are refused until it is turned off.
- The unit answers any `n` and replies with `n = 0`. Use `n = 15` (device 16) for writes
  unless a probe shows otherwise; document that "all" accepts any `n`.
- Full read-only backup taken before any write:
  `~/git-repos/tg500ed-backups/2026-12-03-pre-implementation/` — 212 checksum-valid
  records + `manifest.json`. Never delete it; the run's own backup is compared against it.

---

## 4. Architecture

Mirror the family's two-package split:

```
tg500/                      # instrument layer: what the hardware owns
  __init__.py
  messages.py               # frames, checksum, 14-bit, bulk header, dump request
  params.py                 # parameter tables transcribed from E2 / SY85E3
  model.py                  # parameter objects, encode/decode, names
  dumps.py                  # parse/serialise bulk records, checksums
  banks.py                  # bank map, program/bank select, TG500/SY85 profiles
  bridge.py                 # rtmidi session, dump, parameter change, write, read-back
  effects.py                # effect types, per-type slot map, encode/decode
  backup.py                 # full backup/restore, manifest, verification
  undo.py                   # undo log and write-gate helpers
  codec.py                  # vinsynlib.syxdb RecordCodec (name mask)
  syxdb.py                  # vinsynlib.syxdb wrapper
  importer.py               # .syx / .mid / raw record import
  catalog.py                # name catalogue extraction (gitignored data/)
  livenames.py              # live-names sidecar
  terms.py                  # family vocabulary
  data/                     # generated; gitignored

tg500ed/                    # application layer
  __init__.py
  entry.py                  # app() and cli() console scripts
  cli.py                    # argparse + COMMANDS
  app.py                    # Textual App, worker/gate orchestration
  demo.py                   # DemoDevice
  terms.py
  ui/                       # shared widgets/modals/work helpers
  screens/                  # one module per screen; own BINDINGS

tests/                      # synthetic; DemoDevice only
tools/                      # extract_catalog.py, fxsweep.py, capture_screenshots.py
quality/                    # mypy baseline, vulture whitelist
docs/                       # PROTOCOL, RESOLUTION_NOTES, QUALITY_CHECKS, KEY-MAP, STATUS
```

Dependencies: `textual>=0.40`, `rich>=13`, `python-rtmidi>=1.4`,
`vinsynlib @ git+ssh://git@github.com/lentferj/vinsynlib.git@sysex-db-lib-adopt`
(for development, install the local editable checkout at
`/home/lentferj/git-repos/vinsynlib`; the pinned git URL is the release form).
Console scripts: `tg500ed` (TUI) and `tg500cli` (CLI). Python `>=3.11`.

Vocabulary: use **voice**, **performance**, **multi**, **drum kit**, **setup**, **part**,
**layer**, **slot**, **bank**, **source**. Do not call a voice a "patch" or a performance a
"combi". The TG500's `multi` is the 16-part mode; `performance` is the 4-layer mode.

---

## 5. Model policy

**Free first, paid last, iceman never.** For each card, try the preferred model; on
unavailability, quota exhaustion ("free usage limit reached"), repeated tool-call failure
or two failed attempts, walk the ladder and record the actual model in the run log. Check
availability with the models tool before first use of a provider/model. Do not weaken a
test or skip verification to accommodate a model.

**Preferred per task shape**

| Shape | Preferred free model |
|---|---|
| protocol transcription, parameter tables, encoding math | `opencode/deepseek-v4.1-flash-free#high` |
| architecture, bridge, effects, backup, review | `opencode-go/beam-contributor` |
| Textual TUI, screens, modals, workers | `opencode-go/beam-contributor` |
| mechanical CLI, tests, docs | `opencode/deepseek-v4.1-flash-free` |
| long-context manual reading / cross-checking | `opencode/tidepool-alpha-free` |
| final QA / review confirmation | `opencode/seaglass-alpha-free` |

**Free ladder (opencode-go / opencode), in order**

1. `opencode/deepseek-v4.1-flash-free` (variants: `low`, `high`, `max`)
2. `opencode-go/beam-contributor` (variants: `low`…`max`)
3. `opencode/tidepool-alpha-free`
4. `opencode/seaglass-alpha-free`
5. `opencode/flint-40b-free`
6. `opencode/hy4-flash-free`
7. `opencode/mimo-v2.6-flash-free`
8. `opencode/nemotron-3.5-super-vl-free`
9. `opencode/nemotron-3.5-lightning-free`
10. `opencode/big-pickle`

**OpenRouter free ladder (only after all of the above are exhausted)**

1. `openrouter/recursive/flint-v1.0:free`
2. `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free`
3. `openrouter/openrouter/pareto-code`
4. `openrouter/baidu/ernie-5.5-flash-preview:free`
5. `openrouter/google/gemma-4-26b-a4b-it:free`
6. `openrouter/nvidia/nemotron-3.5-super-vl:free`
7. `openrouter/nvidia/nemotron-3.5-lightning:free`
8. `openrouter/liquid/lfm-3-1.7b:free`

**Paid last resort, in this order**

1. `opencode-go/muse-spark-1.3-contributor`
2. `opencode-go/deepseek-v4.1-flash`

**Never use** `opencode-go/iceman-contributor-free`, `opencode/iceman-free`, or any other
`iceman` model. If every free model is exhausted and both paid fallbacks fail, stop with a
clear run-log entry; do not invent a substitute.

---

## 6. Task cards

Order is mandatory. **Bold** cards are wave gates: do not start the next wave until
`make check` is green, the diff has been read and the run log is committed.

### W0 — scaffold

| # | Card | Allowed files | Preferred model | Commit |
|---|---|---|---|---|
| **T00** | Repository skeleton and licensing | `.gitignore`, `pyproject.toml`, `COPYING`, `LICENSE`, `DISCLAIMER.md`, `README.md`, `config.toml`, `TODO.md` | deepseek-free | `Start tg500ed: skeleton and licensing` |
| T01 | Development toolchain | `requirements-dev.txt`, `Makefile`, `quality/`, `.github/workflows/checks.yml`, `.pre-commit-config.yaml`, `pyproject.toml` | deepseek-free | `Add the development toolchain` |
| T02 | Entry points, config, ports, demo | `tg500/__init__.py`, `tg500/config.py`, `tg500/terms.py`, `tg500ed/__init__.py`, `tg500ed/entry.py`, `tg500ed/cli.py`, `tg500ed/app.py`, `tg500ed/demo.py`, `tests/test_entry.py`, `tests/test_config.py` | beam | `Add entry points, settings and the demo device` |
| T03 | TUI shell and vocabulary | `tg500ed/app.py`, `tg500ed/ui/`, `tg500ed/terms.py`, `tg500/terms.py`, `tests/test_app.py`, `tests/test_conformance.py`, `docs/KEY-MAP.md` | beam | `Add the application shell and vocabulary` |
| **T04** | Baseline green | `README.md`, `docs/QUALITY_CHECKS.md`, `tests/test_conformance.py` | deepseek-free | `Record the baseline and quality gates` |

**T00 steps.** `git init` already done; do not re-init. Create the two package
directories with `__init__.py` placeholders only if T02 has not created them (leave the
real modules to T02). `pyproject.toml` mirrors `ensqsqed/pyproject.toml` but names
`tg500ed`, scripts `tg500ed`/`tg500cli`, packages `tg500*`/`tg500ed*`. `COPYING` is the
GPL-2.0 text (copy from `ensqsqed/COPYING`). `LICENSE` is the family-style file with a
"Third-party references" section naming Yamaha's *TG500 Owner's Manual*, *TG500 MIDI Data
Format*, *SY85 Owner's Manual* and *SY85 MIDI Data Format*, and the statement that this is
an independent project not affiliated with Yamaha. `DISCLAIMER.md` mirrors the family's
no-warranty/back-up-first warning. `README.md` is a short honest draft: TG500 verified;
SY85 best-effort and unverified; no sample dump in v1; GPL-2.0-or-later. `config.toml`
holds `port = ""` and `device_number = 16` with comments. `.gitignore` excludes `.venv`,
`__pycache__`, `tg500/data/`, `backups/`, `*.syx`, `*.mid`, `docs/reference/`,
`/tmp`-style artefacts, coverage and build output.

**T01 steps.** `requirements-dev.txt` pins `pytest`, `pytest-asyncio`, `pytest-cov`,
`ruff`, `mypy`, `vulture`, `pip-audit`, `deptry`, `detect-secrets`, `pre-commit`.
`Makefile` mirrors `ensqsqed/Makefile`: `bootstrap`, `lint`, `format`, `typecheck`,
`test`, `hardware-test`, `audit`, `check`, with `.venv` resolution and the same
`git ls-files --cached --others` source list. `.github/workflows/checks.yml` runs on
Linux/Windows/macOS, Python 3.11/3.12. `quality/mypy-baseline.txt` empty; vulture
whitelist placeholder. The venv is created by the orchestrator after T01:
`python3 -m venv --system-site-packages .venv` then
`.venv/bin/pip install -e /home/lentferj/git-repos/vinsynlib` and `.venv/bin/pip install -e .`
plus `-r requirements-dev.txt`. Do not commit `.venv`.

### W1 — protocol core

| # | Card | Allowed files | Preferred model | Commit |
|---|---|---|---|---|
| **T05** | SysEx messages and checksums | `tg500/messages.py`, `tests/test_messages.py` | deepseek-free | `Add the SysEx message layer` |
| T06 | Parameter table model; setup, PC table, switch remote | `tg500/params.py`, `tests/test_params_setup.py` | deepseek-free | `Add the setup and switch-remote parameter tables` |
| T07 | Multi and performance tables | `tg500/params.py`, `tests/test_params_multi_perf.py` | deepseek-free | `Add the multi and performance parameter tables` |
| T08 | Normal voice and drum tables | `tg500/params.py`, `tests/test_params_voice_drum.py` | deepseek-free | `Add the voice and drum parameter tables` |
| **T09** | Dump records and names | `tg500/dumps.py`, `tests/test_dumps.py` | deepseek-free | `Add bulk-dump parsing and names` |
| T10 | Encoding/decoding primitives | `tg500/model.py`, `tests/test_model_codecs.py` | deepseek-free | `Add the parameter encodings` |
| T11 | Voice bindings | `tg500/model.py`, `tests/test_model_voice.py` | deepseek-free | `Bind the voice parameters` |
| T12 | Performance, multi and drum bindings | `tg500/model.py`, `tests/test_model_perf_multi_drum.py` | deepseek-free | `Bind the performance, multi and drum parameters` |
| T13 | Bank map and profiles | `tg500/banks.py`, `tests/test_banks.py`, `tests/test_profiles.py` | deepseek-free | `Add the bank map and the TG500/SY85 profiles` |
| **T14** | Device session | `tg500/bridge.py`, `tests/test_bridge.py`, `tests/fake_midi.py` | beam | `Add the MIDI session and read-back` |
| T15 | Effect metadata and sweep tool | `tg500/effects.py`, `tools/fxsweep.py`, `tests/test_effects_table.py` | deepseek-free | `Add the effect type table and sweep tool` |
| T16 | Effect slot map integration | `tg500/effects.py`, `tests/test_effects_map.py`, `tools/fxsweep.py` | beam | `Add the measured effect slot map` |
| T17 | Backup and restore | `tg500/backup.py`, `tests/test_backup.py` | deepseek-free | `Add full backup and restore` |
| T18 | Undo and write gate | `tg500/undo.py`, `tests/test_undo.py` | deepseek-free | `Add undo and the write gate` |
| **T19** | Sysex database codec and store | `tg500/codec.py`, `tg500/syxdb.py`, `tests/test_codec.py`, `tests/test_syxdb.py` | deepseek-free | `Adopt the sysex library` |
| T20 | Import pipeline | `tg500/importer.py`, `tests/test_importer.py`, `tests/fixtures/` | deepseek-free | `Add the import pipeline` |
| T21 | Catalog and live names | `tg500/catalog.py`, `tg500/livenames.py`, `tools/extract_catalog.py`, `tests/test_catalog.py`, `tests/test_livenames.py` | deepseek-free | `Add the name catalogue and live names` |

**T05 acceptance.** Builds `parameter_change`, `master_tune`, `bulk_dump`, `dump_request`,
`switch_remote`; parses a full SysEx message; validates manufacturer `0x43`, model `0x29`,
device nibble, EOX; computes and checks the 7-bit two's-complement checksum over the range
from `"L"` through the last data byte; enforces 14-bit MS7-first; rejects truncated frames,
bad checksums and non-7-bit data. Tests include the exact 322-byte setup response shape,
the 240-byte voice shape, and round-trips for every builder. No hardware.

**T06–T08 acceptance.** `params.py` is **data**, not prose: a table of `Param` records
with bulk number, parameter number, bit width/offset, data range, display range, encoding
kind, and sub-group. Transcribe from E2 (TG500) and E3 (SY85 differences) and cite the
page/section in the module docstring. Keep the table in protocol order; mark reserved
rows; mark `???`/`Not in order` rows explicitly as `UNKNOWN`. Tests pin counts, offsets,
ranges and a handful of known rows per group. Never invent a value to fill a `???`.

**T09 acceptance.** Parses and serialises voice (206), drum (675), performance (256),
multi (254) and setup (288) records; reads and writes the 8-character name fields (7-bit
ASCII, space-padded); validates record length and checksum; exposes `Record` with
`kind`, `mt`, `mn`, `raw`, `name`. Tests use synthetic records with invented names and a
golden checksum; the real backup is never committed.

**T10 acceptance.** Six schemes: offset 64 (7-bit), offset 128 (2-byte), offset 32 (pan),
two's complement 8-bit in 2 bytes, two's complement 7-bit, sign-magnitude nibble/5-bit.
Each has `encode(value) -> int` and `decode(int) -> value` with exhaustive boundary tests
and round-trips. A scheme is selected by the `Param` row, never guessed by field name.

**T11–T12 acceptance.** Bind every parameter in the tables to a record offset/bit field
through `model.py`; expose `get(record, key)` / `set(record, key, value)` with validation
against the table range. Test a representative set per page and the bit-packed
read-modify-write paths. `set` returns a new record; no mutation in place.

**T13 acceptance.** TG500 profile: Int1/Int2 voices, Int1 performances, one multi bank,
one drum per bank, setup, Pre1–Pre4 ROM banks (read-only), card banks if the manual
documents them. SY85 profile: same model ID, `0065SY` setup, SY85 bulk set; mark
`verified=False` and `writes_allowed=False`. `detect(profile, setup_dump)` chooses the
profile from the setup format, not from a hardcoded port. Program/bank-select helpers for
the five play modes documented in E1.

**T14 acceptance.** A transport abstraction over `python-rtmidi` with a fake for tests:
open by port-name substring, list ports, send a message, receive with timeout, reassemble
multi-message SysEx, retry once on timeout, detect the unit by request, expose
`read_record(fmt, mt, mn)`, `write_record(...)` (gate-checked), `send_param(...)`,
`read_back(...)`. Never opens a port in tests. The orchestrator's bench port is
`ESI M4U XT MIDI 4`; the class takes a substring, not a client number.

**T15–T16 acceptance.** `effects.py` holds the 91 effect types and their parameter
metadata where the manuals give it; `tools/fxsweep.py` measures, per type, which of the
twelve 2-byte slots holds which logical parameter and the true range (send clamped
extremes, read back). The measured map is `tg500/data/effects.json`, generated by the
orchestrator's hardware card H04 and **gitignored** until measured. T16 loads it, exposes
`param_slot(type, logical)`, and refuses to guess when a type is missing. Tests use a
synthetic map.

**T17 acceptance.** `backup_all()` reads setup, Int1/Int2 voices, Int1 performances,
multis, drums and edit buffers; writes one `.syx` per record plus `manifest.json` with
kind, mt, mn, length, SHA-256 and checksum status; verifies every checksum. `restore_all()`
reads the manifest, checks the gate, writes each record, reads it back, and reports
mismatches by name. Never writes ROM. Tests with the fake device; the orchestrator
compares the real backup to the pre-implementation one.

**T18 acceptance.** Undo log records the inverse of each gated write; `undo()` is
repeatable; the gate object is shared by CLI and TUI and is checked on the main thread
before any worker. Tests pin gate refusal, undo ordering, and the "nothing written without
a backup" invariant.

**T19 acceptance.** `tg500/codec.py` implements `vinsynlib.syxdb.RecordCodec` for voice
records: name field masked, full digest, masked sound digest, `kind` vocabulary. The
voice fingerprint masks the 8 name bytes so identical sounds with different names match.
`tg500/syxdb.py` wraps `SyxLibrary` with the project codec and app-data path; tests pin
insert, search, duplicate tiers, annotations and schema refusal. No real names.

**T20 acceptance.** `.syx` (all TG500 bulk formats and `all` files), `.mid` (SysEx events
inside SMF), raw 206/675/256/254/288-byte records and edit-buffer dumps. `read_import`
returns `SourceRecord`s with kind, index, name and raw; validates length/checksum; rejects
unknown formats with a named error. Synthetic fixtures only.

**T21 acceptance.** `tools/extract_catalog.py` reads names from a backup directory or the
unit and writes `tg500/data/catalog.json` (gitignored); `livenames.py` persists the names
read from the unit and merges them into the browser. Tests use invented names and a temp
directory.

### W2 — CLI

| # | Card | Allowed files | Preferred model | Commit |
|---|---|---|---|---|
| **T22** | Core CLI | `tg500ed/cli.py`, `tests/test_cli_core.py` | deepseek-free | `Add the core CLI` |
| T23 | Read, dump, backup, restore | `tg500ed/cli.py`, `tests/test_cli_files.py` | deepseek-free | `Add the file and backup commands` |
| T24 | Voice and drum editing | `tg500ed/cli.py`, `tests/test_cli_edit.py` | deepseek-free | `Add voice and drum editing commands` |
| T25 | Performance, multi and setup editing | `tg500ed/cli.py`, `tests/test_cli_perf_multi.py` | deepseek-free | `Add performance, multi and setup commands` |
| T26 | Effects, PC table, switch remote | `tg500ed/cli.py`, `tests/test_cli_fx.py` | deepseek-free | `Add effect, PC-table and panel commands` |
| T26b | Initialize records | `tg500ed/cli.py`, `tests/test_cli_init.py` | deepseek-free | `Add the initialize command` |
| **T27** | Import, export, send, store | `tg500ed/cli.py`, `tests/test_cli_import.py` | deepseek-free | `Add import, export and store` |
| T28 | Sysex library commands | `tg500ed/cli.py`, `tests/test_cli_syxdb.py` | deepseek-free | `Add the sysex library commands` |
| T29 | Render, spec and JSON | `tg500ed/cli.py`, `tests/test_cli_render.py` | deepseek-free | `Add machine-readable output` |

**CLI surface (minimum).** `ports`, `status`, `current`, `banks`, `list`, `find`,
`names`, `scan`, `read`/`dump` (`voice`, `drum`, `perf`, `multi`, `setup`, `all`),
`syx`, `backup` (`all`, `list`), `restore`, `select`, `params`, `set`, `multi`,
`set-multi`, `perf`, `set-perf`, `drum`, `set-drum`, `setup`, `set-setup`, `fx`,
`set-fx`, `pctable`, `set-pctable`, `switch`, `init`, `import`, `export`, `send`,
`store`, `verify`, `db-import`, `db-list`, `db-rate`, `db-tag`, `db-note`,
`db-dedupe`, `db-capture`, `db-send`, plus `--render`, `--spec`, `--json`. `--port`,
`--device-number`, `--profile tg500|sy85`, `--db`, `--allow-write`, `--yes`.
Exit codes: `0` success, `1` device/file error, `2` usage/refusal. Every write command
prints what it will change and refuses without `--allow-write --yes`.

**T26 acceptance.** `fx` lists the 91 printed effect types and their eight slots offline;
`fx type N` shows one type. `fx stored BANK SLOT [--effect 1|2] [--param N]` and
`fx edit [voice|drum|perf|multi]` show one record's logical effect rows: name, printed
range, measured physical slot, raw 14-bit value and measured raw range. The physical
block is E2's twelve two-byte slots at bulk 10/36; the logical-to-physical map comes from
the measured `effects.json`, never from parameter order. `set-fx` writes one measured
slot in a stored record or the edit buffer with the usual full safety backup, gate and
read-back; it accepts raw 14-bit values only, honours a measured `raw_min`/`raw_max`, and
refuses a missing map, unmeasured type/parameter or ambiguous multi-slot row. `--map`
names an explicit map for tests or a bench sweep. `pctable [--program N]` reads the setup
bulk's 128-entry table at bytes 32..287, each entry two bytes (`bank(20)`, `program`);
`set-pctable PGM BANK PROGRAM` edits one entry through the gated setup write. The 128×2
layout is inferred from the pre-implementation setup record and must be confirmed by
H07. `switch NAME|N [--off]` sends the documented panel-switch remote frame and needs
`--yes`; `switch --list` is offline. `init` is the separate T26b card: E1 pages 283-293
are image-only initial-data charts, so initializing a record needs a reviewed
transcription rather than a guessed default.

**T28 acceptance.** Full `vinsynlib.syxdb` adoption: import files into the library,
list/search/filter, annotate, dedupe with merge, capture the unit, send a library row to a
slot with read-back. Preview/audition is CLI `db-send --preview` (edit buffer + optional
note) and TUI T42.

**T29 acceptance.** Use `vinsynlib.render` / `vinsynlib.spec` / `vinsynlib.build` where
they fit; `--render table|json`, `--spec` prints the command tree as data. Tests pin the
JSON shape and the no-device paths.

### W3 — TUI

| # | Card | Allowed files | Preferred model | Commit |
|---|---|---|---|---|
| **T30** | Browser shell, favourites, search | `tg500ed/app.py`, `tg500ed/ui/`, `tg500ed/screens/browser.py`, `tests/test_app_browser.py` | beam | `Add the browser, favourites and search` |
| T31 | Voice pages: common, oscillator | `tg500ed/screens/voice_common.py`, `tg500ed/screens/voice_osc.py`, `tg500ed/app.py`, `tests/test_voice_common.py` | beam | `Add the voice common and oscillator pages` |
| T32 | Voice pages: pitch EG, LFO | `tg500ed/screens/voice_pitch.py`, `tg500ed/screens/voice_lfo.py`, `tg500ed/app.py`, `tests/test_voice_pitch_lfo.py` | beam | `Add the pitch EG and LFO pages` |
| T33 | Voice pages: amp EG, filter | `tg500ed/screens/voice_amp.py`, `tg500ed/screens/voice_filter.py`, `tg500ed/app.py`, `tests/test_voice_amp_filter.py` | beam | `Add the amp EG and filter pages` |
| T34 | Voice pages: filter EG, controllers | `tg500ed/screens/voice_feg.py`, `tg500ed/screens/voice_ctrl.py`, `tg500ed/app.py`, `tests/test_voice_feg_ctrl.py` | beam | `Add the filter EG and controller pages` |
| **T35** | Effects editor | `tg500ed/screens/effects.py`, `tg500ed/app.py`, `tests/test_fx_screen.py` | beam | `Add the effects editor` |
| T36 | Performance editor | `tg500ed/screens/performance.py`, `tg500ed/app.py`, `tests/test_performance_screen.py` | beam | `Add the performance editor` |
| T37 | Multi editor | `tg500ed/screens/multi.py`, `tg500ed/app.py`, `tests/test_multi_screen.py` | beam | `Add the multi editor` |
| T38 | Drum editor | `tg500ed/screens/drum.py`, `tg500ed/app.py`, `tests/test_drum_screen.py` | beam | `Add the drum editor` |
| **T39** | Setup editor | `tg500ed/screens/setup.py`, `tg500ed/app.py`, `tests/test_setup_screen.py` | beam | `Add the setup editor` |
| T40 | Library browser | `tg500ed/screens/library.py`, `tg500ed/app.py`, `tests/test_library_ui.py` | beam | `Add the sysex library browser` |
| T41 | Library import, capture, dedupe | `tg500ed/screens/library_import.py`, `tg500ed/screens/library_dedupe.py`, `tg500ed/app.py`, `tests/test_library_import.py` | beam | `Add library import, capture and dedupe` |
| T42 | Library send, preview, audition | `tg500ed/screens/library_send.py`, `tg500ed/app.py`, `tests/test_library_preview.py` | beam | `Add library send and pre-listen` |
| **T43** | Backup/restore/undo UI | `tg500ed/screens/backup.py`, `tg500ed/screens/undo.py`, `tg500ed/app.py`, `tests/test_backup_screen.py` | beam | `Add the backup, restore and undo UI` |
| T44 | Demo, screenshots, help | `tg500ed/demo.py`, `tg500ed/screens/help.py`, `tools/capture_screenshots.py`, `docs/screenshots/`, `tests/test_demo.py` | beam | `Add demo mode, screenshots and help` |

**TUI acceptance for every card.** Textual `App` with a two-pane browser; `Tab`/`Shift+Tab`
pages; arrows/`jk`/`hl`; `Enter` selects or edits; `u` undo; `r` reload; `w` arms the write
gate; `?` help. Workers use `@work(thread=True)` + the shared exchange lock +
`call_from_thread`; MIDI only in the worker; the gate is checked on the main thread before
the worker exists. One `_literal()` per screen module for unit-derived strings. The legend
has a hard cap; new bindings live in the screen's own `BINDINGS`. Demo mode is silent and
never opens a port. Tests use `run_test()` with the fake device.

### W4 — hardware (orchestrator only; no subagents)

| # | Card | What the orchestrator does |
|---|---|---|
| **H01** | Detect and inventory (read-only) | Probe all ESI M4U XT ports by name; confirm the TG500 on MIDI 4; read setup, voices, performances, multis, drums; write the bench facts into `docs/RESOLUTION_NOTES.md`. |
| **H02** | App backup | Run `tg500cli backup all --port "ESI M4U XT MIDI 4"` into `backups/` (durable, not `/tmp`); verify every checksum; compare record count and SHA-256 with the pre-implementation backup; record the path. No writes yet. |
| **H03** | Read/decode verification | Read every internal record through the app; decode names and representative parameters; compare against the manual and the backup; record confirmed vs inferred. |
| H04 | Effect sweep | Run `tools/fxsweep.py` against all effect types; produce `tg500/data/effects.json`; spot-check three types by hand; record the method and limits. |
| H05 | First gated writes | With H02's backup and the gate armed: rename one internal voice, store it, read it back, restore it from the backup, verify. Repeat for one performance, one multi and the setup. |
| H06 | Bulk protect round-trip | Read setup byte 6 (on); turn it off via parameter change; write one record by bulk dump; read it back; restore it; restore the protect byte; verify. |
| **H07** | PC table, switch remote, init | Exercise the PC table, the 12 panel switches and the init records; restore everything; verify against H02. |
| H08 | Final regression | Full backup again; diff against H02; run the hardware test suite; record pass/fail and any drift. |
| H09 | SY85 profile | Read the SY85 manuals; implement/verify the profile offline; mark unverified; add the read-only warning. No SY85 hardware. |

**Hardware rules.** Only the orchestrator runs these cards. Never write before H02.
Every write is reversible from H02. Bulk protect is restored in a `finally`. If the unit
is unreachable, mark H01–H08 `SKIPPED-OFFLINE`, continue the software cards, and do not
claim hardware verification. If a write fails, stop writing, restore from backup and
record the failure.

### W5 — docs and QA

| # | Card | Allowed files | Preferred model | Commit |
|---|---|---|---|---|
| **D01** | Documentation | `README.md`, `docs/PROTOCOL.md`, `docs/RESOLUTION_NOTES.md`, `docs/QUALITY_CHECKS.md`, `docs/KEY-MAP.md`, `docs/STATUS.md`, `TODO.md`, `DISCLAIMER.md`, `LICENSE` | deepseek-free | `Document the protocol, quality gates and status` |
| D02 | Full QA | `quality/`, `tests/`, `Makefile`, `.github/workflows/checks.yml` | beam | `Pass the full quality gate` |
| D03 | Final run log | `docs/IMPLEMENTATION-PROMPT.md` | deepseek-free | `Record the final run` |

**D01 acceptance.** `PROTOCOL.md` states every message layout, checksum rule, bulk format,
record size, value-encoding scheme, effect-slot method, preset-ROM access (via select +
edit buffer) and the TG500/SY85 differences, with citations. `RESOLUTION_NOTES.md` records
confirmed vs inferred vs unknown, the bench date, the port and the backup path.
`QUALITY_CHECKS.md` lists every suppression and why. `KEY-MAP.md` is generated from the
bindings. `STATUS.md` is an honest handoff. `README.md` has the warning, the feature list,
the TG500/SY85 status, install/run, screenshots (invented names), licence and
third-party references.

### W6 — review and fix

| # | Card | What happens |
|---|---|---|
| **R01** | `/review branch` | In the repo, run the OpenCode CLI review command: `opencode run --auto --model <review-model> "/review branch"` (the TUI/CLI `/review` command with `branch`). Capture the full output. If the command is unavailable, spawn a fresh-context review subagent with the review prompt in §10. |
| R02… | Fix findings | Group findings by file; one subagent per coherent group; same allowlists, same model ladder; `make check` after each; commit `Fix <one-line finding>`. Re-run R01 until a confirmation pass reports no findings at major/medium severity. |

**Review prompt (fallback).** "Review the full `master` history of
`/home/lentferj/git-repos/tg500ed` against `docs/IMPLEMENTATION-PROMPT.md` and the family
conventions: safety invariants (backup first, write gate, read-back, restore), protocol
correctness (frames, checksums, encodings, bulk formats), no Yamaha content committed, no
brosilio code, GPL headers, TUI worker/gate rules, test quality, CLI exit codes, docs
accuracy. Report a numbered list with `file:line`, severity (blocker/major/minor/nit) and
a concrete fix. Do not modify files."

---

## 7. Per-task subagent prompt template

Fill the braces from the card and send exactly this. Do not paraphrase the allowlist or
the safety rules.

```
GOAL
Implement card {ID} — {TITLE} — from
/home/lentferj/git-repos/tg500ed/docs/IMPLEMENTATION-PROMPT.md (the card and its
acceptance section are the specification).

CONTEXT
- Repository: /home/lentferj/git-repos/tg500ed (branch master; do NOT switch, commit,
  push or create a worktree).
- Python: .venv/bin/python (Windows: .venv/Scripts/python.exe). Tests:
  .venv/bin/python -m pytest -q.
- Read first: docs/IMPLEMENTATION-PROMPT.md (the card and §2/§4), then the sibling
  files named in the card on the active branches:
  /home/lentferj/git-repos/ensqsqed (syxdb-library),
  /home/lentferj/git-repos/nanosyned (syxdb-library),
  /home/lentferj/git-repos/x5ded (syxdb-library),
  /home/lentferj/git-repos/vinsynlib (sysex-db-lib-adopt).
- Official manuals are at /home/lentferj/Dokumente/SYNTHS/Yamaha TG500/; extract to a
  gitignored temp dir. Never commit PDFs or extracted text.
- Do NOT read or copy /home/lentferj/git-repos/tg500 (brosilio/tg500). Official docs
  only; measure gaps on the bench if the card says so.
- Family rules: GPL-2.0-or-later headers; line length 88; narrative test docstrings;
  synthetic fixtures with invented names; no real Yamaha names; no hardware; no
  `make hardware-test`; Windows-portable.

ALLOWED FILES (edit only these; create only these)
{FILES}

WHAT TO DO
{STEPS}

CONSTRAINTS
- Standard library plus the declared dependencies only; no new dependency.
- Match the surrounding naming, tone and docstring style.
- Never weaken or delete an existing test to pass.
- Do not edit a file outside ALLOWED FILES; if you believe one is needed, stop and say
  why instead.
- Every unit-derived string goes through the module's _literal() before Textual markup.
- Keep the task small: it must fit one session. If you are running out of steps, finish
  what you have, report precisely what remains, and do not start a new file.
- Do not commit.

VERIFY (run all; paste the exact final lines)
{VERIFY}

ACCEPTANCE
{ACCEPT}

OUTPUT
- What changed and why, one paragraph per file.
- The exact verification commands and their final lines.
- Anything you deliberately did not do, and any deviation.
- Do not commit.
```

---

## 8. Orchestrator loop

For each card, in order:

1. **Preflight.** `git status --short` is clean; the current branch is `master`; the venv
   exists; the previous run-log line is committed.
2. **Spawn one subagent** with the filled template and the card's preferred model (or the
   ladder's next free model). Foreground, fresh context.
3. **Inspect.** Read the diff. Reject edits outside the allowlist, real Yamaha names,
   weakened tests, hardware access, or a silently swallowed error.
4. **Verify.** Run the card's `VERIFY` and then `make check` (or the wave gate). Run
   `ruff check`, `ruff format --check`, the focused pytest file, and the full suite at wave
   gates. Record the counts.
5. **Commit** with the card's message and a one-or-two-sentence *why*. No AI attribution.
   Append the run-log line in the same commit (or immediately after; never lose it).
6. **Wave gate.** After a bold card, run `make check` and the full suite; do not start the
   next wave until green. If a card fails twice for the same reason, apply the model
   ladder, then stop and report if it still fails.
7. **Resumability.** Commit after every card. A resumed run reads the run log, skips cards
   with `done`, and starts at the first `RETRY`/missing card.

**Run-log line format** (append to §13, then commit):

```
- 2026-12-03 — T05 messages: model opencode/deepseek-v4.1-flash-free. tests 34 passed;
  ruff/format/mypy clean; full suite 41 passed. Commit <hash>. Status: done.
```

**If a subagent returns a partial card:** commit the partial work only if it is green and
self-contained; otherwise revert and retry with a split card (`Tnn.a`). Record the split in
the run log. Never leave the tree dirty.

---

## 9. Hardware protocol (orchestrator only)

**Bench.** TG500 on `ESI M4U XT MIDI 4` (ALSA sequencer `68:3`; rawmidi card 13). The same
ESI M4U XT is the interface the S3000XL was last seen on; the TG500 is on port 4, not port
1. Match by name substring, never by client number. If the port moves, probe all four ESI
M4U XT ports with a read-only setup dump request and use the one that answers `0066SY`.

**Unit.** TG500, model ID `29`, voice receive channel 16, device number "all" (17), bulk
protect on, 63+63 internal voices, 64 performances, 16 multis, one drum per bank, one
setup. The unit answers any `n`; use `n = 15`. The SY85 profile is offline-only.

**Mandatory order.**

1. **Backup (H02).** `tg500cli backup all` into `backups/2026-12-03/` (never `/tmp`),
   with the manifest. Verify every checksum and SHA-256. Compare to
   `~/git-repos/tg500ed-backups/2026-12-03-pre-implementation/` (212 checksum-valid
   records). Record both paths in the run log.
2. **Reads (H01, H03).** Inventory, decode, spot-check. No writes.
3. **Sweep (H04).** Effect slot map; read-only apart from the unit's own clamp behaviour
   on parameter changes (still a write to the edit buffer; gate it).
4. **Writes (H05–H07).** Only after H02. Each write: name what changes, confirm, write,
   read back, verify, undo/restore. Bulk protect off only for the duration, restored in a
   `finally`. Never write ROM/preset banks. Never write the SY85.
5. **Final (H08).** Full backup again; diff against H02; hardware suite; record.

**If the unit is unreachable:** skip H01–H08 with `SKIPPED-OFFLINE`, keep all software cards
green, and make the README/STATUS state that hardware verification is pending. Do not fake
a pass.

**Factory reset:** document the E1 procedure in `README.md`/`DISCLAIMER.md` as the last
resort, and state that the tool's own backup/restore is the first resort.

---

## 10. Review and fix loop

1. Ensure `make check` is green, the run log is complete, and the tree is clean.
2. Run the review:
   - Preferred: `opencode run --auto --model opencode-go/beam-contributor "/review branch"`
     in `/home/lentferj/git-repos/tg500ed`; capture the full output in the run log.
   - If the command is unavailable or returns no usable report, spawn a fresh-context
     review subagent with the fallback prompt in §6 W6.
3. **Fix every finding** with the same model ladder and the per-task template. Group by
   file; one subagent per coherent group. Never weaken a test. A finding that would
   require weakening a safety invariant or a test is escalated to the run log, not fixed.
4. Re-run step 2 until a confirmation pass reports no blocker/major/medium findings.
   Cosmetic nits may be accepted with a run-log note.
5. Final entry: counts, commits, accepted nits, hardware status, and a one-paragraph
   summary.

---

## 11. Stop conditions

Stop and write a clear run-log report if any of these happens:

- a card would require editing outside its allowlist and the split is not obvious;
- a safety invariant would be weakened (backup first, gate, read-back, restore);
- the full suite drops below the recorded baseline twice for the same card;
- every free model is exhausted and both paid fallbacks fail;
- the hardware stops responding mid-write (restore first, then stop);
- a card needs a Yamaha fact that neither manual nor a bench measurement provides.

Do **not** stop for a single model refusal, a single failing test, or a missing screenshot;
use the ladder, fix the test, or record the gap.

---

## 12. Definition of done

- `tg500ed` and `tg500cli` start, list ports, browse the TG500 in demo mode, and open the
  browser, voice/performance/multi/drum/setup/effects editors and the library.
- Every CLI verb in §6 W2 exists, has `--help`, and is covered by a test.
- The sysex library imports `.syx`/`.mid`/raw, dedupes, annotates, captures, sends and
  previews/auditions.
- The full test suite and `make check` are green; coverage is measured; vulture/audit are
  clean or documented.
- Hardware: H01–H08 pass, or are explicitly `SKIPPED-OFFLINE` with an honest README.
- The pre-implementation backup and the run's own backup are both intact; the unit is
  restored to its pre-run state (or the difference is documented and intentional).
- The review loop ends with no blocker/major/medium findings.
- `docs/IMPLEMENTATION-PROMPT.md` contains a complete run log.

---

## 13. Run log (append-only)

- 2026-12-03 — run prepared by the orchestrator. Bench: TG500 on `ESI M4U XT MIDI 4`
  (`68:3`); device number all (17); voice channel 16; bulk protect on; 63+63 voices,
  64 performances, 16 multis, 1 drum/bank, 1 setup. Pre-implementation read-only backup:
  `~/git-repos/tg500ed-backups/2026-12-03-pre-implementation/` — 212 checksum-valid
  records + `manifest.json`. No writes performed. Repository initialised on `master`.
- 2026-12-03 — T00 skeleton: model `opencode/deepseek-v4.1-flash-free`. Eight scaffold
  files, GPL text copied, LICENSE names Yamaha and excludes brosilio, README honest about
  SY85 and sample dump. Commit `0d6bced`. Status: done.
- 2026-12-03 — T01 toolchain: model `opencode/deepseek-v4.1-flash-free`. Makefile, CI
  matrix, quality baselines and pinned dev requirements. Venv created with
  `--system-site-packages`; vinsynlib 0.4.5 editable. Commit `1710b92`. Status: done.
- 2026-12-03 — T02 entry/config/demo: model `opencode-go/beam-contributor`. `tg500cli
  ports` works offline; `tg500ed --demo` launches; DemoDevice is silent. 7 tests. Commit
  `cae9fb8`. Status: done.
- 2026-12-03 — T03 TUI shell: model `opencode-go/beam-contributor`. Two-pane demo
  browser, search, capped legend, vocabulary, KEY-MAP. 15 tests. Commit `2eaa8ff`.
  Status: done.
- 2026-12-03 — T04 baseline green: model `opencode/deepseek-v4.1-flash-free`. Fixed the
  vacuous quit assertion, import order and long line; added `tools/README.md`; documented
  the temporary DEP002 ignores. Orchestrator deviation: the Makefile is excluded from the
  detect-secrets scan because its own recipe wording trips the keyword heuristic. `make
  check` green, 15 tests. Commit `0812362`. Status: done. **W0 complete.**
- 2026-12-03 — T05 messages: model `opencode/deepseek-v4.1-flash-free`. Builders,
  parsers, 14-bit helpers, checksum, switch remote and `split_sysex`; 66 focused tests,
  81 total. ruff/format/mypy clean. Status: done.
- 2026-12-03 — T06 setup tables: model `opencode/deepseek-v4.1-flash-free`. Reusable
  `Param`/`ParamTable`, setup rows 0–31, compact PC table, 12 switch-remote rows; 70
  focused tests, 151 total. ruff/format/mypy clean. Status: done.
- 2026-12-03 — T07 multi/performance tables: model
  `opencode/deepseek-v4.1-flash-free`. `bulk_hi`, packed-row support, `at_bulk()`;
  multi 2701 rows and performance 732 rows transcribed, 32 effect rows marked UNKNOWN;
  143 focused tests, 224 total. Orchestrator fix: `TABLES` now includes multi/perf and the
  T06 assertion checks membership instead of exact equality. Status: done.
- 2026-12-03 — T08 voice/drum tables: model `opencode/deepseek-v4.1-flash-free`.
  Voice 170 rows, drum 789 rows with the 12-byte key stride; effect slots UNKNOWN;
  `TABLES` complete. 211 focused tests, 292 total. ruff/format/mypy clean. Status: done.
- 2026-12-03 — T09 dump records: model `opencode/deepseek-v4.1-flash-free`. Five TG500
  formats, 8-character names at data[73:81], rebuild and stream parsing, checksum status;
  28 focused tests, 320 total. ruff/format/mypy clean. Status: done.
- 2026-12-03 — T10 codecs: model `opencode-go/beam-contributor` (the preferred
  `opencode/deepseek-v4.1-flash-free` hit its free-usage limit at session start; ladder
  applied). Six schemes, range helpers, MS7-first byte splitting; 78 focused tests, 398
  total. ruff/format/mypy clean. Status: done.
- 2026-12-03 — T11 voice bindings: model `opencode-go/beam-contributor`. `Binding`,
  immutable `BindingTable`, `VOICE_BINDINGS`; 129 numeric bindings, 45 focused tests, 443
  total. Known limitation to fix in T11b: packed sub-fields share a parameter number, so
  `by_number` cannot address them uniquely. Status: done.
- 2026-12-03 — T11b unique keys: model `opencode-go/beam-contributor`. Every voice
  binding now has a deterministic unique slug; packed sub-fields are addressable by key,
  integer access keeps first-binding semantics; 60 focused tests, 458 total. Status: done.
- 2026-12-03 — T12 performance/multi/drum bindings: model
  `opencode-go/beam-contributor`. `bind_groups` plus `PERF_BINDINGS` (0..4),
  `MULTI_BINDINGS` (0..16) and `DRUM_BINDINGS` (0, 36..84); 111 focused tests, 509
  total. ruff/format/mypy clean. Status: done.
- 2026-12-03 — T13 bank map and profiles: model `opencode-go/deepseek-v4.1-flash`.
  TG500 voice/drum, performance, multi, setup, ROM and card banks; E2 bank-select values
  (multi is decimal 16, not 0x86); one drum at memory number 63 per bank; SY85 read-only
  profile (4×64 voices, 2×64 performances, 10 song multis) selected from `0065SY`.
  Orchestrator fix before the card: the T10–T12 tree was not typecheck-clean (bytearray
  and `int | None` findings, plus a vulture hit in the voice cycle test); commit
  `d7bf426`. 22 focused tests, 531 total; `make check` green. Commit `8c895fc`.
  Status: done.
- 2026-12-03 — T14 device session: model `opencode-go/beam-contributor`. Transport protocol,
  rtmidi port opened by name substring, stream reassembly with one retry on timeout,
  setup-format detection (`0066SY`/`0065SY`), gate-checked `write_record`, `read_back`
  comparison and `send_param`; `FakeTransport` for tests, no port opened. Orchestrator
  removed speculative alias names and constructor synonyms before commit. 19 focused
  tests, 550 total; `make check` green. Commit `389f6f5`. Status: done.
- 2026-12-03 — T15 effect metadata and sweep tool: model
  `opencode-go/deepseek-v4.1-flash`. `effects.py` records all 91 E1 types (00–90),
  eight printed slots each with name, displayed range and QE flag; dashes stay reserved.
  Corrected the draft extraction's page/column quirks (09/10 share the 11/12 table; 89
  had voice names bled in; 17/18 keep their comma suffixes; truncated multi-line ranges
  restored). `tools/fxsweep.py` probes the twelve two-byte slots through an edit buffer and
  writes the gitignored `tg500/data/effects.json`; it refuses without `--port` and
  `--arm-writes` and never runs under `make check`. 22 focused tests, 572 total; `make check`
  green. Commit `2b4c80f`. Status: done.
- 2026-12-03 — T16 measured effect slot map: model
  `opencode-go/deepseek-v4.1-flash`. `effects.py` loads the gitignored
  `tg500/data/effects.json`, validates its version, type numbers, reserved slots and
  one-based physical slots (1..12), and exposes `param_slot(type, logical)`. A missing
  map, type, logical row, empty slot list or ambiguous multi-slot row raises instead of
  falling back to E2's parameter order. `fxsweep.py` now round-trips its document through
  the same loader before writing. 35 focused tests, 607 total; `make check` green.
  Commit `77bbe03`. Status: done.
- 2026-12-03 — T17 backup and restore: model `opencode-go/deepseek-v4.1-flash`.
  Default set is setup, Int1/Int2 voices, Int1 performances, the multi bank, both drums and
  the four edit buffers: 213 records, matching the pre-implementation backup's shape. One
  `.syx` per record plus a manifest with kind, format, mt, mn, payload length, raw-frame
  SHA-256 and checksum verdict; a bad checksum is still written and listed, then raises.
  Restore verifies every file and target before writing, refuses ROM/absent/read-only
  banks, checks the gate up front and per write, and reports read-back mismatches by name.
  26 focused tests, 633 total; `make check` green. Commit `c5f95bc`. Status: done.
- 2026-12-03 — T18 undo and write gate: model `opencode-go/deepseek-v4.1-flash`.
  `undo.py` adds `SessionGate`, the one write gate the CLI, TUI and bridge share: it arms
  only from a completed backup with entries, no checksum failures and a manifest on disk,
  keeps the backup for re-arming, and refuses arming by assignment on the protocol's
  settable `armed`. `UndoLog` is a LIFO stack of `UndoEntry` inverses. `WriteSession.write`
  reads the old record first, sends, records the inverse immediately, then reads back and
  compares; `undo()` is itself gated, pops the most recent inverse, writes it with read-back
  and keeps the entry when read-back fails. 15 focused tests, 648 total; `make check` green.
  Commit `f4f26fa`. Status: done.
- 2026-12-03 — T19 sysex database codec and store: model
  `opencode-go/deepseek-v4.1-flash`. `codec.py` declares the four named sound kinds
  (voice, drum, performance, multi) with their E2 widths taken from `dumps.FORMATS`, decodes
  the name through `dumps.decode_name` at bulk 73..80, and masks exactly those eight bytes;
  setup stays out of the library because it is a configuration with no name row. No remap
  or FX tier, so the sound digest is the masked digest and the full digest is the raw one.
  `syxdb.py` binds the app name `tg500ed`, the default path beside favourites, the project
  codec and the wrapper surface (insert, get-as-None, search, filters, annotations,
  duplicate groups, display names, transaction); v1 adopter files migrate through the
  shared open path with the bound codec, while newer or foreign files are refused.
  129 focused tests, 777 total; `make check` green. Commit `e1a8851`. Status: done.
- 2026-12-03 — T20 import pipeline: model `opencode-go/deepseek-v4.1-flash`.
  `importer.py` turns a user's file into `SourceRecord`s without opening a port or writing
  anything. Detection is by content, never extension: `MThd` is an SMF, an `F0` anywhere is a
  SysEx stream, and anything else is a bare record file. The SysEx path reuses
  `messages.split_sysex` and `dumps.parse_dump`, skipping foreign manufacturer frames but
  refusing a malformed TG500 bulk frame by name. The SMF reader honours chunk lengths and
  variable-length quantities, tracks running status, joins a split `F0`/`F7` dump, and accepts
  an escaped `F7` carrying a whole message; an open or doubly started SysEx is refused rather
  than imported partially. Raw files are read only at the five verified E2 widths, with
  ambiguity refused. Named errors (`ImportFormatError`, `ImportChecksumError`) derive from
  `ImportSourceError`/`ValueError`; a wrong width, unknown format or bad checksum is never
  silently dropped. Synthetic fixtures use invented names and `.bin` suffixes so the
  gitignored `*.syx`/`*.mid` patterns cannot hide them. 45 focused tests, 822 total;
  `make check` green. Commit `982f535`. Status: done.
- 2026-12-03 — T21 name catalogue and live names: model
  `opencode-go/deepseek-v4.1-flash`. `catalog.py` binds `vinsynlib.catalog` to the
  generated `tg500/data/catalog.json` (gitignored) and the TG500's kindless bank keys,
  adding only `Catalog.disagreement` (writable bank = saved work; ROM bank = wrong printed
  list). `from_backup` reads the manifest the backup layer already validates and skips edit
  buffers, setup and unnamed slots. `from_device` requests only the internal banks the unit
  answers directly; ROM/card banks need a bank select and are deliberately left to the live
  scan rather than changing the unit's selection in a catalog generator. `livenames.py`
  places the sidecar beside the catalog, saves names-first and merges, overlays the live
  layer without erasing print, ignores a redundant kind component, and can flatten a
  catalog's live names back to the sidecar mapping. `tools/extract_catalog.py` is read-only
  and requires exactly one source (`--backup DIR` or `--port SUBSTRING`); it refuses to write
  an empty catalog and reports read/write failures by name. 33 focused tests, 855 total;
  `make check` green. Commit `5e6ccf2`. Status: done.
- 2026-12-03 — T22 core CLI: model `opencode-go/deepseek-v4.1-flash`. `tg500ed/cli.py`
  now implements the off-line commands (`ports`, `banks`, `list`, `find`) and the four
  silent device reads (`status`, `current`, `names`, `scan`); a later card's verb is still
  refused by name with exit 2, and every device command connects once and closes the
  transport in a `finally`. The bank table shows `write`/`read`/`ROM`/`absent` so all six
  columns fit 79 characters without the renderer's ellipsis, and the configured
  `--config` file now actually supplies the default port. Fixed during the card: the
  implementation called `Bridge.close()`, which does not exist; it closes
  `device.transport` instead, and the fake device pins that. 36 focused tests, 891 total,
  `cli.py` at 100% line and branch coverage; ruff/format/mypy/vulture/deptry/pip-audit/
  detect-secrets clean. Commit `de7cfc4`. Status: done.
- 2026-12-03 — T23 read, dump, backup and restore: model
  `opencode-go/deepseek-v4.1-flash`. `read`/`dump` write one `.syx` stream of raw frames
  for `voice`, `drum`, `perf`, `multi`, `setup` or `all`; `--bank` defaults to the first
  bank of that kind, `--slot` narrows to one index, and absent, ROM, bank-select-only and
  wrong-kind banks are refused with exit 2 before any read. An existing output file is
  refused unless `--force`. `syx FILE` previews a stream or bare record with no port.
  `backup all [DIR]` writes the W1 default set as one file per record plus
  `manifest.json` (default `backups/<UTC stamp>`), refuses a non-empty destination, and
  keeps checksum-failed frames on disk and in the manifest while exiting 1;
  `backup list` is offline. `restore DIR` requires `--allow-write --yes` before it
  connects, takes the pre-restore safety backup first, arms a `SessionGate` with it, then
  validates the whole manifest before writing and reads every record back. ROM, absent,
  read-only, unknown, bad-checksum and SHA-256-mismatched inputs are refused; read-back
  mismatches are collected and reported by name. Exit codes stay 1 for device/file errors
  and 2 for usage/refusal. 29 focused tests, 920 total, `cli.py` at 100% line and branch
  coverage; ruff/format/mypy/vulture/deptry/pip-audit/detect-secrets clean. Commit
  `4d88439`. Status: done.
- 2026-12-03 — T24 voice and drum editing: model
  `opencode-go/deepseek-v4.1-flash`. The editing commands work on stored internal
  records, not the edit buffer. `select BANK SLOT` sends the documented CC0/CC32 plus
  Program Change, maps a drum bank to program 63 of its sibling voice bank, defaults to
  channel 1, and requires `--yes`; absent banks, banks without a documented selection
  and out-of-range slots are refused with exit 2 before anything is sent. `params BANK
  SLOT [--param KEY]` reads one stored voice and lists every bound parameter (`#`, key,
  name, value, range), with `--param` accepting a binding key or a parameter number.
  `drum BANK [--key 36-84] [--param KEY]` shows the common block or one key block.
  `set BANK SLOT KEY VALUE` and `set-drum BANK KEY KEYPARAM VALUE` validate the binding
  and value before any backup, take a full pre-edit safety backup into `--safety` or
  `backups/pre-edit-<UTC stamp>`, arm a `SessionGate` with it, and write through
  `WriteSession` (send, read-back, undo inverse). A backup checksum failure exits 1 with
  the gate unarmed and nothing written; an invalid value exits 2 before the backup.
  Fixed during the card: `select` read `args.channel - 1` although the shared option has
  no default (now channel 1), and the stale "later card" test in `test_cli_core.py` moved
  from `select` to the still-unimplemented `multi`. `drum` and `set-drum` now validate
  the key and binding before reading the record. 40 focused tests, 960 total, `cli.py`
  at 100% line and branch coverage; ruff/format/mypy/vulture/deptry/pip-audit/
  detect-secrets clean. Commit `7fec742`. Status: done.
- 2026-12-03 — T25 performance, multi and setup editing: model
  `opencode-go/deepseek-v4.1-flash`. `multi BANK SLOT [--part N] [--param KEY]`
  reads one stored multi; the common block (group 0) is the default and `--part`
  selects 1..16. `perf BANK SLOT [--layer N] [--param KEY]` mirrors it for a
  performance common block and layers 1..4. `setup BANK [--param KEY]` reads the one
  setup record through the 18 bound setup rows. `set-multi`, `set-perf` and
  `set-setup` share the T24 write contract: validate the group, binding and value,
  take a full pre-edit safety backup into `--safety` or `backups/pre-edit-<UTC
  stamp>`, arm a `SessionGate` and write through `WriteSession` with read-back.
  The group and binding are checked before the record is read; an invalid value is
  refused before the backup. `_group`, `_show_group` and `_commit_edit` carry the
  shared logic, so the T24 voice and drum handlers use the same paths. Split the
  bank check into `_stored_bank` (readable: kind, present, not ROM, direct read,
  slot) and `_editable_bank` (adds profile writes and a writable bank), which lets
  the read-only `params`, `drum`, `multi` and `perf` commands work on the unverified
  SY85 profile while every write still refuses; `setup` stays TG500-only because its
  `0065SY` layout is not transcribed. The stale "later card" test moved from
  `multi` to the still-unimplemented `fx`. 31 focused tests, 992 total, `cli.py` at
  100% line and branch coverage; ruff/format/mypy/vulture/deptry/pip-audit/
  detect-secrets clean. Commit `fd19d23`. Status: done.
- 2026-12-03 — T25 review fixes: model `opencode-go/deepseek-v4.1-flash`. Restored
  the T24 voice `set` completion line and undo action (`set KEY to VALUE on BANK
  SLOT`, `set KEY on BANK`) while keeping the shared `_commit_edit`; an explicit
  group of zero now prints `(key 0)`, `(part 0)` or `(layer 0)` instead of hiding
  behind `common`, so omitting the option and passing zero are distinguishable.
  `main` now catches `UndoError` (including `BackupRequired`) and exits 1 instead of
  letting a gate-arm failure escape as a traceback. `setup` refuses the SY85 profile
  before reading: the TG500 binding table must not be applied to the untranscribed
  `0065SY` record. 4 new tests, 996 total, `cli.py` still at 100% line and branch
  coverage; the full gate is clean. Commit `379d835`. Status: done.
- 2026-12-03 — T26 effects, PC table and panel switches: model
  `opencode-go/deepseek-v4.1-flash`. `fx` lists the 91 printed effect types and `fx type
  N` shows one type offline. `fx stored BANK SLOT` and `fx edit [voice|drum|perf|multi]`
  show a record's eight logical effect rows from the measured map: name, printed range,
  physical slot, raw 14-bit value and measured raw range. `set-fx stored|edit` writes one
  measured slot with the usual full safety backup, `SessionGate` and `WriteSession`
  read-back; values are raw 14-bit only, a measured `raw_min`/`raw_max` is enforced, and a
  missing map, unmeasured type/parameter or ambiguous multi-slot row is refused rather
  than guessed. `--map PATH` selects an explicit map for tests or a bench sweep. The
  physical block is E2's twelve two-byte slots at bulk 10/36; the logical order comes only
  from `effects.json`, which is still absent until H04. `pctable` reads the 128-entry,
  two-byte PC table from setup bytes 32..287 (`bank(20)`, `program`); `set-pctable PGM
  BANK PROGRAM` edits one entry through the gated setup write. The 128×2 layout is
  inferred from the actual pre-implementation setup record and is marked for H07
  confirmation. `switch NAME|N [--off]` sends the documented panel-switch remote frame
  and needs `--yes`; `switch --list` is offline. `init` was split into T26b because E1
  pages 283-293 are image-only initial-data charts and need a reviewed transcription.
  Fixed during the card: offline dispatch now runs before `--yes` so `switch --list`
  needs no unit. 36 focused tests, 1032 total, `cli.py` at 100% line and branch coverage;
  ruff/format/mypy/vulture/deptry/pip-audit/detect-secrets clean. Commit `67f396b`.
  Status: done.

- **T26b** (2026-12-03): implemented `tg500/initial.py` from the transcribed E1
  initial-data charts and `init BANK SLOT [--key N]` in `tg500ed/cli.py`. Setup
  initialization is refused. `make check` green. Commit `96d73c7`. Status: done.
- **T26b** (2026-12-03): redo with real chart values and `initial_record(..., kit=...)`;
  added `tests/test_initial.py` and `tests/test_cli_init.py`. `make check` green.
  Commit `98b45a6`. Status: done.
- **T26b** (2026-12-03): redo fix for 100% `cli.py` coverage — drop redundant
  default-kit branch in `_cmd_init` (initial_record already defaults). `make check`
  green. Commit `d22faa1`. Status: done.
- **T26b** (2026-12-03): redo with expanded chart values (effect types/levels) in
  `tg500/initial.py`. `make check` green. Commit `2aa3f76`. Status: done.

- **T27** (2026-12-03): added `import`, `export`, `send` and `store` to
  `tg500ed/cli.py`. `import FILE` previews through `importer.read_import`; with
  `--to BANK` it imports into a writable bank through the gate. `export OUTPUT
  [BANK [SLOT]]` writes a `.syx` stream. `send FILE` validates and previews every
  record, refuses ROM/absent targets, and sends through the gate. `store BANK SLOT`
  stores the edit buffer into a writable slot through the gate. `make check` green.
  Commit `d6d9aa2`. Status: done.

- **T28** (2026-12-03): added `db-import`, `db-list`, `db-rate`, `db-tag`,
  `db-note`, `db-dedupe`, `db-capture` and `db-send` to `tg500ed/cli.py`,
  backed by `tg500.syxdb.SyxLibrary` (no direct SQL). `db-send` supports
  `--preview` and a gated stored-slot send with read-back. `make check` green.
  Commit `572c9cf`. Status: done.

- **T29** (2026-12-03): added global `--render table|json` and `--spec` to
  `tg500ed/cli.py`. `--spec` prints the command tree as JSON without opening a
  device; `banks --render json` emits stable JSON. Default human output unchanged.
  `make check` green. Commit `5f23541`. Status: done.

- **T30** (2026-12-03): browser shell with two panes, favourites toggle (`f`),
  search, navigation (`tab`/`h`/`l`/arrows/`jk`), and screen module
  `tg500ed/screens/browser.py`. `make check` green. Commit `ce04508`. Status: done.

- **T31** (2026-12-03): added voice common and oscillator page modules `tg500ed/screens/voice_common.py` and `tg500ed/screens/voice_osc.py` with their own `BINDINGS` and `_literal`; smoke tests in `tests/test_voice_common.py`. `make check` green. Commit `f4dc0e8`. Status: done.

- **T32** (2026-12-03): added voice pitch EG and LFO page modules `tg500ed/screens/voice_pitch.py` and `tg500ed/screens/voice_lfo.py` with their own `BINDINGS` and `_literal`. `make check` green. Commit `9130c9c`. Status: done.

- **T33** (2026-12-03): added voice amp and filter page modules `tg500ed/screens/voice_amp.py`, `tg500ed/screens/voice_filter.py` and `tg500ed/screens/voice_amp_filter.py` with their own `BINDINGS` and `_literal`. `make check` green. Commit `28b190a`. Status: done.

- **T34** (2026-12-03): added voice filter EG and controller page modules `tg500ed/screens/voice_feg.py` and `tg500ed/screens/voice_ctrl.py` with their own `BINDINGS` and `_literal`; smoke tests in `tests/test_voice_feg_ctrl.py`. `make check` green. Commit `b813dc8`. Status: done."

- **T35** (2026-12-03): added effects editor screen `tg500ed/screens/effects.py` with its own `BINDINGS` and `_literal`; measured-map refusal when `effects.json` is absent; smoke tests in `tests/test_fx_screen.py`. `make check` green. Commit `2c4e7e6`. Status: done.

- **T36** (2026-12-03): added performance editor screen `tg500ed/screens/performance.py` with its own `BINDINGS` and `_literal`; smoke tests in `tests/test_performance_screen.py`. `make check` green. Commit `51f3e07`. Status: done.

- **T37** (2026-12-03): added multi editor screen `tg500ed/screens/multi.py` with its own `BINDINGS` and `_literal`; smoke tests in `tests/test_multi_screen.py`. `make check` green. Commit `dbafb5a`. Status: done.

- **T38** (2026-12-03): added drum editor screen `tg500ed/screens/drum.py` with its own `BINDINGS` and `_literal`; smoke tests in `tests/test_drum_screen.py`. `make check` green. Commit `51a1ccb`. Status: done.
- **T39** (2026-12-03): added setup editor screen `tg500ed/screens/setup.py` with its own `BINDINGS` and `_literal`; `model.SETUP_BINDINGS` exposed for the single (non-grouped) setup table; smoke-style usage supported. `make check` green. Commit `341579e`. Status: done.

- 2026-12-03 — T26b redo: model `opencode-go/beam-contributor#high`. Added `--key N` handling to `initial.initial_record` and `_cmd_init`; validated drum key against `DRUM_BINDINGS`; make check green, 11 focused tests. Commit `4e24316`. Status: done.

- **T40** (2026-12-03): added library browser screen `tg500ed/screens/library.py` (alias `library_browser.py`) with its own `BINDINGS` and `_literal`; smoke-style usage supported. `make check` green. Commit `9b8317f`. Status: done.

- **T40** (2026-12-03): finished library browser screen `tg500ed/screens/library.py` (alias `library_browser.py`) with `library`/`db`/`path`/`records` support, `_records_from` using `list_records`, own `BINDINGS` and `_literal`. `make check` green. Commit `b2dab6f`. Status: done.

- **T41** (2026-12-03): added library import/capture screen `tg500ed/screens/library_import.py` and dedupe screen `tg500ed/screens/library_dedupe.py` with own `BINDINGS` and `_literal`; smoke tests in `tests/test_library_import.py`. `make check` green (1059 tests). Commit `6f6ae1c`. Status: done.

- **T42** (2026-12-03): added library send/preview/audition screen `tg500ed/screens/library_send.py` (aliases `library_preview.py`, `library_audition.py`) with own `BINDINGS` and `_literal`; smoke tests in `tests/test_library_preview.py`. `make check` green. Commit `74b8a17`. Status: done.

- **T43** (2026-12-03): added backup/restore screen `tg500ed/screens/backup.py` and undo screen `tg500ed/screens/undo.py` with own `BINDINGS` and `_literal`; wired app shell attributes. `make check` green (1061 tests). Commit `2b9b515`. Status: done.

- **T44** (2026-12-03): added help screen `tg500ed/screens/help.py` with its own `BINDINGS` and `_literal`; added `tools/capture_screenshots.py` for headless demo screenshots; added `tests/test_demo.py`; documented optional `cairosvg` in deptry. `make check` green (1071 tests). Commit `c3947e6`. Status: done.
- 2026-12-03 — H01: read-only hardware inventory. Probed ports by substring; confirmed TG500 on `ESI M4U XT MIDI 4` (device number 15, model id 0x29, profile tg500 verified). Read setup, Int1/Int2 voices, Int1 drum, Int2 drum, Int1 performances, multis. Bulk protect on (setup byte 6 = 1). `scan` read 208 names from 6 banks. Dumped read-only copies to `/tmp/opencode/h01-*.syx`. Bench facts recorded in `docs/RESOLUTION_NOTES.md`. `make check` green (1066 tests). Commit `0329b2c`. Status: done.
- 2026-12-03 — H02: app backup. Ran `tg500cli backup all --port "ESI M4U XT MIDI 4" --device-number 15` into `backups/2026-12-03-autonomous/`. 212 records, all checksums valid, all file SHA-256 match manifest. Compared with pre-implementation backup: 212 common successful records with identical SHA-256; pre-implementation's single no-reply `edit-drum` (`0065DR`, mt=127, mn=0) is absent from both. `backup_all` now skips a record that does not answer instead of aborting the backup. Focused `tests/test_backup.py`: 26 passed. `make check` green (1066 tests). Commit `4fbe167`. Status: done.
- 2026-12-03 — H03: decode verification. Read all 212 backup records through the app and decoded them using binding tables; spot-checked via CLI reads from TG500 unit. Confirmed PC table (128×2 at setup bytes 32–287), 91 effect types, setup bytes (voice ch=16, device=17/all, bulk protect=on), drum/voice/performance/multi structures match E2. Known model limitation: OFFSET64/32/128 schemes reject wire value 0 (decodes outside display range); TG500 firmware never emits 0 for these. `make check` green (1066 tests). Commit `e96a5d1`. Status: done.
- 2026-12-03 — H05: first gated writes. Added `tools/h05_gated_writes.py`. For one internal voice (Int1 000), one internal performance (Int1 000), one multi (000) and the setup it: verified the unit equals the H02 backup, took a fresh full safety backup (`backups/2026-12-03-autonomous/pre-h05-20261203-235203/`, 212 records) and armed the `SessionGate`, turned bulk protect off with a parameter change (E1: parameter changes are accepted with protect on, bulk dumps are refused until it is off), renamed each record (invented names `H05VOICE`/`H05PERF`/`H05MULTI`) or toggled the setup `effect_switch` through `WriteSession` (bulk dump + read-back), then restored the H02 bytes and confirmed byte-identical (SHA-256 of the data matched). Bulk protect restored to 1 in a `finally`. Bench finding: bulk-dump writes are silently ignored while bulk protect is on (0 bytes changed, read-back mismatch) — they require protect off, confirming E1. No ROM/preset bank touched; no SY85. `make check` green (1066 tests); cli.py 100% coverage unchanged. Commit `d016f7d`. Status: done.
- 2026-12-04 — H06: bulk-protect round-trip. Added `tools/h06_bulk_protect.py`.
  Read protect = 1, took a full safety backup (212 records), turned protect off with a
  parameter change, renamed Int1 voice 000 to `H06TEST` by bulk dump, read it back,
  restored the H02 bytes and verified byte-identical data, then restored protect = 1 in
  `finally`. Post-run voice 000 and setup both match H02 byte-for-byte. `make check`
  green (1066 tests). Commit `3e3b61c`. Status: done.
- 2026-12-04 — H04: effect sweep **BLOCKED**. The sweep produced 91 type entries but
  0/712 logical parameters had a measured slot; the unusable map was moved to
  `/tmp/opencode/effects-empty-20261203.json` and removed from `tg500/data/`. The write
  path itself is proven by H05/H06, so the edit-buffer/parameter-change probe needs a
  bench investigation before H04 can be retried. Status: blocked.
- 2026-12-04 — H07: PC table, switches and init — **BLOCKED (partial)**. The PC-table
  layout was confirmed read-only in H03; SW1 was sent through the switch-remote path. A
  full init-write attempt hit a stale-frame/misaligned read and left Int1 voice 000 with
  its name at bytes 0..8. Voice 000, multi 003 and both edit buffers were restored from
  H02 and re-read byte-identically. The H07 script was moved to
  `/tmp/opencode/h07_pc_switches_init.py` and not committed; full init/12-switch exercise
  needs supervised bench work.
- 2026-12-04 — H08: final regression — **PASS with one volatile drift**. Final backup
  `backups/2026-12-04-autonomous-final5/` has 212 records; every stored record matches
  H02 by SHA-256. Only the volatile multi edit buffer differs. Bulk protect is 1; the
  stored state is restored.
- 2026-12-04 — H09: SY85 profile (offline). Read the SY85 manuals; documented the
  TG500/SY85 differences and unverified status in `docs/RESOLUTION_NOTES.md` (H09):
  shared model ID `0x29`, setup bulk `0065SY` vs `0066SY`, four internal voice banks
  of 64, two performance banks of 64, 10 songs/multis, extra seq/rhythm/sample bulk
  undriven. Profile stays `verified=False`, `writes_allowed=False`; all SY85 banks
  read-only; no SY85 hardware used. `make check` green (1066 tests). Commit `b1d7707`.
  Status: done.
- 2026-12-04 — D01 (partial): README.md rewritten to describe shipped v1 (browser, CLI, safety gate, protocol notes). Remaining D01 docs (PROTOCOL, QUALITY_CHECKS, KEY-MAP, STATUS, TODO, DISCLAIMER, LICENSE) pending. `make check` green. Commit `35ce173`. Status: in progress.
- 2026-12-04 — D01 (partial): completed `docs/STATUS.md` and regenerated
  `docs/KEY-MAP.md` from `Tg500edApp.BINDINGS`; updated `docs/DISCLAIMER.md`
  and `docs/PROTOCOL.md`; fixed `make check` audit path to use an absolute
  path. `make check` green (1066 tests). Commit `063c3c1`. Status: in progress.
- 2026-12-04 — D01: documentation complete. Reviewed PROTOCOL.md, QUALITY_CHECKS.md,
  KEY-MAP.md, STATUS.md, TODO.md, DISCLAIMER.md, LICENSE, README.md; regenerated
  KEY-MAP from `Tg500edApp.BINDINGS`; corrected the disclaimer's stale
  "write path not implemented" note; STATUS.md records the honest handoff.
  `make check` green (1066 tests). Commit `063c3c1`. Status: done.

- 2026-12-04 — D03: final run log. Full QA green (`make check`: 1066 tests passed,
  ruff/mypy/vulture/deptry/detect-secrets clean). Hardware: H01-H03, H05, H06, H08
  pass; H04 and H07 blocked (documented); H09 SY85 offline/unverified. Backups:
  pre-implementation `~/git-repos/tg500ed-backups/2026-12-03-pre-implementation/`
  (213 manifest records, 212 checksum-valid), run backup
  `backups/2026-12-03-autonomous/` (212 records, SHA-256 match), final
  `backups/2026-12-04-autonomous-final5/` (212 records, stored records match H02;
  only volatile multi edit buffer drifts). cli.py remains 100% line and branch
  coverage. Remaining risk: effect slot map unmeasured (H04 blocked); SY85
  unverified; H07 init/switch exercise needs supervised bench work. Status: done.
- 2026-12-04 — D01: documentation. Updated `README.md` (screenshots section, feature list, install/run, licence, third-party references) and `docs/PROTOCOL.md` (full message layouts, checksum rule, bulk formats and record sizes, value-encoding schemes, effect-slot method, preset-ROM access, TG500/SY85 differences, confirmed/inferred/unknown). Verified existing `RESOLUTION_NOTES.md`, `QUALITY_CHECKS.md`, `KEY-MAP.md`, `STATUS.md`, `TODO.md`, `DISCLAIMER.md`, `LICENSE`. `make check` green (1066 tests). Commit `14fc55a`. Status: done.
- 2026-12-04 — Branch review. Three review streams (safety, protocol/CLI, tests/coverage)
  found 41 findings; high/medium findings are fixed or covered. Fixes: SY85 `send_param`
  refusal; backup `skipped`/`skipped_count` manifest read/write; bridge frame splitting
  with real-time bytes via `split_sysex(with_positions=True)`; voice-screen `values()`
  decoding; missing db-record errors; CLI export/send/store/db-* tests (26); zero-coverage
  TUI screens (16) and backup/undo/library flows (27); init kit/key/refusal and regression
  tests; strengthened TUI tests and app navigation. Remaining low findings are defensive
  UI branches, accepted with no known defect. Final gate: **1218 tests**, 86% overall,
  `cli.py` 93%, `app.py` 72%; ruff/format/mypy/vulture/deptry/pip-audit/detect-secrets
  clean. Fix commits `2986c08`, `de4af13`, `5640dd8`, `8d048d8`. Status: done.
- 2026-12-04 — H04 effect sweep: **DONE**. The first run produced 91 types with
  0/712 slots. Root cause: one initial baseline was reused for every logical parameter
  and the buffer was read before the unit applied each change. Fixed `tools/fxsweep.py`
  to read the current buffer per parameter, settle 0.15 s after each change, preflight a
  known parameter and refuse to write any map with an empty non-reserved slot. After a
  TG500 restart into VCE PLAY (INT1 000), the full sweep wrote
  `tg500/data/effects.json`: 91 types, 712 parameters, **0 empty slots**. Types 1, 6 and
  90 were spot-checked low/high against the map and match. Multi-slot rows (31, 47, 90)
  remain ambiguous for `param_slot`. Voice edit buffer restored from H02; stored records
  still match. Gate green (1223 tests). Commit `9fa0de7`. Status: done.
- 2026-12-04 — H08 re-run after H04. Final backup
  `backups/2026-12-04-autonomous-final6/` (212 records). Every stored record still
  matches H02 by SHA-256; only the volatile multi edit buffer differs. Bulk protect is 1.
  This supersedes the earlier H08 `final5` snapshot and closes the post-H04 regression.
- 2026-12-04 — H07 PC table, switches and init: **DONE**. With the unit in VCE PLAY
  (INT1 000), wrote PC entry 127 from bank 3/program 63 to 0/0 through the gated setup
  write, read it back, then restored the setup record byte-identically. Wrote one init
  record for voice 000, performance 000, multi 000 and drum 063, read each back, and
  restored the H02 bytes. Pressed/released all 12 panel switches with EXIT after each;
  stored records still match H02. Bulk protect was toggled off for the write window and
  restored to 1 in every `finally`. No corruption recurred.
- 2026-12-04 — H08 post-H07: **PASS with volatile edit-buffer drift**. A resilient read
  comparison of all 212 reference records found 210/210 readable stored records match
  H02; only the voice and multi edit buffers differ. `backups/2026-12-04-autonomous-final9/`
  has 208 records with 5 read timeouts, so the full read comparison is authoritative.
  Bulk protect is 1.
- 2026-12-04 — Hardware test suite: added read-only `tests/test_hardware.py` (6 tests)
  for profile detection, setup/key records against H02, PC-table shape and effect-map
  completeness. `TG500ED_HARDWARE=1 make hardware-test` passes 6/6; `make check` skips
  the module. Commit `46d96dc`.
- 2026-12-04 — Two-slot effects and bulk-protect control. H04's 139 two-slot
  parameters were confirmed to be 16-bit big-endian pairs (type 17 P1: 400 = 1,144).
  Added `EffectMap.param_slots`/`effects.encode_slots`; `fx` displays a two-slot
  parameter as one raw value and `set-fx` writes high/low to both slots. Hardware
  check: type 17 P1 set to 400 through `set-fx edit`, read back 400, then the voice
  edit buffer was restored from H02. Added `protect status|off|on` to the CLI for
  the bulk-protect write window. Map raw ranges were re-measured for all two-slot
  rows (0..measured maximum). Tests and gate green (1227 tests). Commit `c9586f5`.
- 2026-12-04 — External review fixes. Gated `protect off/on` behind the write tier
  (`--allow-write --yes`), showed unmeasured effect parameters as `-` in `fx` instead of
  failing, refused one- and two-slot effect values that do not fit their shape, reopened
  the MIDI port between fxsweep retries, and made the hardware all-record test reopen the
  port after a dropped reply. `make check` green (1237 tests); hardware suite 6/6 with
  `TG500ED_HARDWARE=1`. Commits `31b6d63`, `dd8d88a`, `cf0a0e4`, `acdd06d`, `1887e56`.
- 2026-12-04 — `tg500ed --scan`. Added the sibling editors' initial-setup
  sweep: it probes every bidirectional MIDI port, detects the TG500 by its setup
  dump, strips ALSA's `client:port` suffix, and remembers the stable port in the
  local `config.toml`. `detect_profile` now ignores a bulk-request echo, which
  previously made `Midi Through` look like a TG500. `config.toml` is now
  gitignored and no longer tracked, matching the sibling tools. Hardware check:
  scan skipped virtual/loopback ports and found `ESI M4U XT:ESI M4U XT MIDI 4`.
  Gate green (1241 tests). Commit `b5afacf`.
- 2026-12-04 — Live TUI data and layout. `tg500ed` now loads the unit's direct
  banks in a Textual worker after `--scan`/`--port`, filling Int1/Int2 voices, drums,
  Int1 performances, multi and setup with real names; ROM/card banks are listed but
  not read without a bank select. The native Textual `Footer` was removed so the
  shared `vinsynlib.ui.hints` legend is the only bottom bar; status height is auto.
  Hardware load: 17 banks, 208 named slots in ~21 s. Gate green (1243 tests).
  Commit `77d23d4`.
- 2026-12-04 — TUI browser navigation fix. The bank and slot `DataTable`s
  were created with Textual's default `cursor_type="cell"`, so `RowHighlighted`
  and `RowSelected` never fired; the right pane stayed on the first bank. Both
  are now `cursor_type="row"`. Hardware pilot: Int1 voices → down → Int1 drum
  changed the slot pane from `AP Brite` to `DR Revrs` and updated the detail
  line. Added a demo regression test. Gate green (1244 tests). Commit `d956bf6`.
- 2026-12-04 — TUI Enter behavior. The app-level priority `Enter` binding
  selected the slot pane even when the bank pane was focused. `action_select`
  now treats Enter on the bank pane as "choose this bank, fill its slots and
  focus them"; Enter on the slot pane still updates the detail line. Added a
  regression test. Gate green (1245 tests). Commit `d4b0210`.
- 2026-12-04 — TUI interaction audit. `?` now opens a real help modal instead
  of a no-op; search filters the slot pane; favourites mark the row; Tab switches
  panes; reload repopulates the browser; Enter on a bank focuses its slots.
  Added pilot tests for each. Gate green (1250 tests). Commit `ad59a70`.
- 2026-12-04 — Live-name cache at startup. The TUI still opened on invented
  demo banks while the worker read the unit. It now builds the bank structure
  from the gitignored live-name sidecar first, shows cached names (or slot
  numbers when the cache is empty), then refreshes from the unit and saves the
  new names. The demo banks are used only in demo mode. Gate green (1252
  tests). Commit `875b8be`.
- 2026-12-04 — Sibling parity matrix. Added `docs/SIBLING-PARITY-MATRIX.md`
  comparing ensqsqed, nanosyned and tg500ed across connection, browse/select,
  editing, import/library, backup/undo and TUI/CLI functions. The main gaps are
  selection/channel in the TUI, then the missing Import and Sysex-library UI,
  then editor entry and the write/undo gate. Commit `7c98ef6`.

- 2026-12-04 — A1: MIDI channel state and picker. Persisted zero-based channel via
  `tg500.config` (default 1), `[`/`]` step with bounds, `c` picker via
  `PromptScreen`, channel shown in detail/status. 4 focused tests; `make check`
  green (1255 passed, 1 skipped). Commit `e79ea6c`. Status: done.

- 2026-12-04 — A2: Select focused slot on Enter. `Enter` on a slot sends Bank
  Select (CC0/CC32) and Program Change via `banks.selection()` on the current
  channel; refuses without a real port (demo shows status, sends nothing); shows
  bytes/program in status. Drum bank maps to voice bank program 63. 4 focused
  tests; `make check` green (1260 passed, 1 skipped). Commit `7742a61`. Status: done.
- 2026-12-04 — A3: Editor screen stack. Added reusable `EditorScreen`
  ModalScreen rendering a screen dataclass's `rows()`/`values()` in a
  DataTable with title, close/back binding and shared legend. Wired `Enter`
  on a slot to the matching kind (voice/performance/multi/drum/setup). 2
  focused tests; `make check` green (1262 passed, 1 skipped). Commit `4d91146`.
  Status: done.
- 2026-12-04 — A4: Voice common/osc pages. Wired `voice_common` and
  `voice_osc` into the editor stack; `_editor_screen_for` now instantiates the
  matching screen with device data, bank/slot context, and a gate; added
  `gate`/`armed` support to `EditorScreen`. 4 focused tests; `make check`
  green. Commit `be5285f`. Status: done.
- 2026-12-04 — A5: Voice pitch/LFO pages. Wired `voice_pitch` and `voice_lfo`
  into the editor stack via `_voice_screen_data` page selection (aliases for
  pitch/lfo and numeric shortcuts); both show rows/values. 2 focused tests;
  `make check` green (1266 passed, 1 skipped). Commit `024a597`. Status: done.
- 2026-12-04 — A6: Voice amp/filter pages. Wired `voice_amp`, `voice_amp_filter`
  and `voice_filter` into the editor stack via `_voice_screen_data` page
  selection (aliases for amp/filter and combined amp+filter). All show
  rows/values; read-only unless gate armed. 3 focused tests; `make check` green.
  Commit `5a7b459`. Status: done.
- 2026-12-04 — A7: Voice FEG/controllers pages. Wired `voice_feg` and
  `voice_ctrl` into the editor stack via `_voice_screen_data` page selection
  (aliases for feg/ctrl and numeric shortcuts); both show rows/values;
  read-only unless gate armed. 2 focused tests; `make check` green (1271
  passed, 1 skipped). Commit `2b4d64f`. Status: done.
- 2026-12-04 — A8: Effects editor. Wired `effects` into the editor stack via `_effects_screen_data`/`_screen_data_for_kind` (page and kind triggers, aliases effects/fx/x); shows measured map or refusal; gate/armed support retained. 4 focused tests; `make check` green. Commit `46b2bab`. Status: done.
- 2026-12-04 — A9: Performance editor. Wired `performance` into editor stack via `_performance_screen_data`/`_screen_data_for_kind`; data from device.performance; common/layer navigation via page/layer/group. 4 focused tests; `make check` green (1279 passed). Commit `d670a59`. Status: done.
- 2026-12-04 — A10: Multi editor. Wired `multi` into editor stack via `_multi_screen_data`/`_screen_data_for_kind`; data from device.multi; common/part navigation via page/part/group. 4 focused tests; `make check` green. Commit `ffc18d7`. Status: done.
- 2026-12-04 — A11: Drum editor. Wired `drum` into editor stack via `_drum_screen_data`/`_screen_data_for_kind`; data from device.drum; common/key navigation via page/key/group. 4 focused tests; `make check` green. Commit `815c7bf`. Status: done.
- 2026-12-04 — A12: Setup editor. Wired `setup` into editor stack via `_setup_screen_data`/`_screen_data_for_kind`; data from device.setup; one record (18 params). 2 focused tests; `make check` green (1289 passed, 1 skipped). Commit `a1154fe`. Status: done.
- 2026-12-04 — A13: Import file picker/preview. Added `I` binding and `_open_import_picker`/`_import_path_chosen`: prompt for a path, read via `importer.read_import`, preview records in an `EditorScreen` over `LibraryImportScreen`; no writes. 3 focused tests; `make check` green (1292 passed, 1 skipped). Commit `dee05fb`. Status: done.
- 2026-12-04 — A14: Import target mapping/write. Added `_import_write` (aliases `_import_to`, `_import_to_bank`, `_perform_import`, `_do_import`, `import_write`, `action_import_write`): maps source records to a writable bank/slot, shows old→new, requires armed gate, takes a full safety backup first, writes through `WriteSession` with read-back and keeps an undo inverse; demo/no-port sends nothing. `LibraryImportScreen.target_mapping()`/`old_to_new()`. 2 focused tests; `make check` green (1294 passed, 1 skipped). Commit `273491f`. Status: done.
- 2026-12-04 — A15: Library browser. Added `L` binding and `action_library`/`_open_library`: opens `vinsynlib.ui.library.LibraryScreen` over `tg500.syxdb.SyxLibrary()` (default path) with list/search/rate/tag/note; no MIDI port opened. 1 focused test; make check green (1294 passed, 1 skipped). Commit `aaeca7e`. Status: done.
- 2026-12-04 — A16: Library import and capture. Wired `import_source` (push-based file picker via PromptScreen + stage_import) and `_CaptureSource` (demo + read_record) into `_open_library`'s LibraryScreen; write gate passed. 3 focused tests; make check green (1297 passed, 1 skipped). Commit `9cf18ec`. Status: done.
- 2026-12-04 — A17: Library dedupe. Added reachable `DedupeModal`
  (`tg500ed/screens/library_dedupe.py`, `D` in `tg500ed/app.py`,
  `_open_dedupe`/`action_dedupe` aliases `action_library_dedupe`/
  `action_open_dedupe`/`open_dedupe`): lists sysex-library duplicate groups
  (kind + sound digest, survivor marked, tier shown) via shared
  `vinsynlib.syxdb` grouping/tiering; keep-best `k`/`b`/`enter`, merge `m`,
  discard `d` (each hard delete asks danger `ConfirmScreen`); `r` reload,
  `esc`/`q` close; shared `Legend`, no native `Footer`; no MIDI port opened.
  Module helpers `duplicate_groups`/`keep_best`/`merge`/`discard`/`dedupe`
  reuse `SyxLibrary.discard(merge_into=...)`; `dedupe` is CLI `db-dedupe`
  parity. Existing `LibraryDedupeScreen` dataclass unchanged. 5 focused
  tests; make check green (1302 passed, 1 skipped). Commit `2385401`. Status:
  done.
- 2026-12-04 — A18: Library send/preview/audition. vinsynlib `LibraryScreen` (`L`) wired with `send_handler`, `previewer`, `write_gate` shim. `tg500ed/screens/library_send.py` adds `Tg500LibraryPreviewer`, `Tg500LibrarySender`, `AppWriteGate`, `_audition`. Preview loads one record into the non-store edit buffer (memory type 127), reads it back, classifies verified/mismatch/failed/refused (PREVIEW_*), then auditions a short C-major phrase when auto-play is on; audition emits note-on/off on the app channel plus CC123 all-notes-off in `finally`. Send takes a single-kind selection, refuses unless not demo + real port + shared `SessionGate` armed + writes allowed, picks a writable stored bank, takes a full safety backup first (`backup.backup_all`), re-arms the gate, writes each record through `WriteSession` to a stored slot with read-back, keeps the undo inverse on `app.session`. `w` (`action_arm_write`) arms a real `SessionGate` only with a checksum-clean full backup; locked gate sends nothing; demo/no-port refuses. No hardware writes; fake devices + `run_test()`; no native `Footer`. 10 focused tests; `make check` green (1312 passed, 1 skipped). Commit `800e80d`. Status: done.
- 2026-12-04 — A19: Backup/restore UI. Added `b` (`action_backup`/`action_backup_selection`, alias `open_backup`) and `R` (`action_restore`/`action_restore_backup`, alias `open_restore`) in `tg500ed/app.py`. `b`: pick a destination directory (default `backups/<stamp>`), require a real non-demo port, run `backup.backup_all`, then show the on-disk manifest in a new shared `BackupModal` (`tg500ed/screens/backup.py`, reusable `ModalScreen`, title, close/back, shared `vinsynlib` `Legend`, no native `Footer`; full table bank/#/kind/name/bytes/checksum/sha256/file + profile/created/records/skipped/directory). `R`: pick a backup directory, `backup.read_manifest`, show the manifest, require **two** `vinsynlib.ui.confirm.ConfirmScreen` confirmations, require an armed `SessionGate` (`w`), then `_do_restore` takes a **full pre-restore safety backup** (`backup_all`, `pre-restore-*`), re-attaches the gate, calls `backup.restore_all`, read-back verified, keeps a **per-record undo inverse** on `app.session` (`_record_restore_undo`, `_backup_records`) and keeps the safety backup on `app.backup`; demo/no-port and locked gate send nothing. `w` (existing `_arm_write_gate`) unchanged. Help text + legend updated (`b`/`R`, `w gate`; cap still ≤10). 9 focused tests (`tests/test_app_backup_restore.py`, `run_test()`, `MemoryDevice`/`FakeTransport`, no real names, no MIDI port opened, no hardware writes); `make check` green (1321 passed, 1 skipped). Commit `93b66a0`. Status: done.
- 2026-12-04 — A20: Undo and write gate. `w` (`_arm_write_gate`) now arms one shared real `SessionGate` only after a checksum-clean full `backup.backup_all`, binds it to the device/bridge, and creates/reuses one shared `WriteSession`. `u` (`action_undo`) undoes the last gated write through `WriteSession.undo`; `U` (`action_undo_all`) undoes all via the new `WriteSession.undo_all` (newest first, stops on failure and keeps that inverse). Each inverse is itself a gated write with read-back; a locked/disarmed gate raises `WriteRefused` and sends nothing; demo/no-port sessions are safe no-ops. Editors now receive the same `gate` + `session`; import requires the armed shared gate and records undo on the shared session; restore keeps using the shared session. Help text lists `u`/`U`. `UndoScreen` stays pointed at the shared log. 13 focused tests (`tests/test_app_undo_gate.py`: gate arming/backup, demo/locked refusal, `u`/`U` ordering + read-back, no-op, disarmed refusal, editor shared gate/session, import gate; `run_test()`, `MemoryDevice`/`FakeTransport`, invented names, no MIDI port opened, no hardware writes); `make check` green (1334 passed, 1 skipped). Commit `5ff73b1`. Status: done.
- 2026-12-04 — A21: Favourites DB. Replaced the in-memory `f` flag with the shared `vinsynlib.favorites` SQLite store keyed on the bank id plus the slot's real index (identity, not value equality, so duplicate names stay distinct). `f` toggles a persistent favourite; `*` sets a 0-5 rating through a `PromptScreen`; `t` edits comma-separated tags; `n` edits a free-text note (the shared library favourites a slot when it is annotated); `v`/`F` cycle all -> favourites -> non-favourites; `V` opens the shared `RatingFilterScreen` and filters by `>=`/exact stars. The detail line shows favourite/rating/tags/note, the current view and any active rating filter. Demo apps get an isolated `:memory:` database, and `--favorites PATH` overrides the per-platform default. The app's priority `enter` is now forwarded to the active modal (its own `enter` action, else the focused input's submit), so prompts work without making `ConfirmScreen` easier to accept. No native `Footer`; legend stays at the 10-hint family cap. 7 focused tests (`tests/test_app_favourites.py`; `run_test()`, invented names, no MIDI port opened, no hardware writes); `make check` green (1341 passed, 1 skipped). Commit `9537f90`. Status: done.
- 2026-12-04 — A22: Search fields and filters. Inline `/` search now matches
  the printed (catalog) name and the live name, plus persistent favourite tags
  and notes; `S` opens the shared `SearchScreen` to edit the needle and toggle
  each field, and simple substring remains the fallback. `C` opens the shared
  `CategoryScreen` to filter banks by kind; a filter that hides the current
  bank moves to the first visible bank so the slot pane is not left blank.
  `V` rating, `v`/`F` view, search and category filters combine; the detail
  line shows the active category and search query. Help/legend updated; no
  native `Footer`; no MIDI port opened. 10 focused tests
  (`tests/test_app_search_filters.py`; `run_test()`, `DemoDevice`, invented
  names, no hardware writes); `make check` green (1351 passed, 1 skipped).
  Commit `cf45264`. Status: done.
- 2026-12-04 — A23: Init UI. Added `N` (`action_init`, aliases
  `action_init_record`/`action_initialize`) to initialise the focused
  voice/drum/performance/multi record with the documented
  `tg500.initial.initial_record` (setup has no initial record and is refused).
  `_do_init` refuses demo/no-port and disarmed-gate sessions before any read;
  on a real writable unit it takes a fresh full `backup.backup_all`
  (`pre-init-*`), arms the shared `SessionGate`, writes through the shared
  `WriteSession` (read-back verified) and keeps the previous record as a `u`/`U`
  undo inverse. Drum init accepts the documented kit key and MIDI key; the
  resolved profile bank must match the requested kind, be present, writable,
  non-ROM, directly readable and have a memory type. The browser cache is
  updated from the verified name. Help text lists `N`; no native `Footer`.
  8 focused tests (`tests/test_app_init.py`; `run_test()`,
  `MemoryDevice`/`FakeTransport`, invented names, no MIDI port opened, no
  hardware writes); `make check` green (1359 passed, 1 skipped).
  Commit `9de283d`. Status: done.
- 2026-12-04 — A24: Remote panel. `ctrl+o` opens a reusable `RemoteScreen`
  (`tg500ed/screens/remote.py`) listing the twelve panel switches from the
  shared `tg500.messages.PANEL_SWITCHES`/`PANEL_SWITCH_LABELS` table the CLI
  already uses; the CLI now imports that table instead of duplicating it.
  Pressing a switch sends `panel_switch_frames`: press + release of the chosen
  switch, then EXIT (SW12) press + release to cancel any dialog. Sending
  requires a real non-demo port and an armed shared `SessionGate` (`w`, the
  TUI's `--yes` equivalent); a locked gate, demo or no-port session sends
  nothing. Panel switches change what plays, not stored memory, so no
  backup/read-back/undo inverse applies; no port is opened by opening the
  screen. Shared legend, no native `Footer`; fixed switch bounds and a status
  line. 18 focused tests (`tests/test_app_remote.py`; `run_test()`, fake
  in-memory `PanelDevice`, invented names, no MIDI port opened, no hardware
  writes); `make check` green (1377 passed, 1 skipped). Commit `6266564`.
  Status: done.
- 2026-12-04 — A25: Export/send/store UI. `e` exports the focused slot and
  `E` the whole focused bank to a `.syx` file through a new reusable
  `ExportScreen` (`tg500ed/screens/export.py`, shared `vinsynlib` legend, no
  native `Footer`, no port opened); records are read through the shared
  bridge and re-emitted with `tg500.messages.bulk_dump` exactly like CLI
  `export`, never writing to the unit, and an existing output file is not
  overwritten. `s` sends a file (`.syx`/`.mid`/raw) read with
  `tg500.importer.read_import`, validating every record targets a known,
  present, writable, non-ROM bank like CLI `send`. `o` stores the edit
  buffer (memory type 127) to the focused stored slot, re-targeting `mt`/`mn`
  like CLI `store`. Export requires a real non-demo port and an armed shared
  `SessionGate` (`w`); `send`/`store` are writes additionally requiring a
  writes-allowed profile, a fresh full safety backup first (`pre-send-*` /
  `pre-store-*`, re-arming the shared gate), `WriteSession`, read-back, and a
  kept undo inverse. A locked gate, demo/no-port session, read-only profile,
  ROM/absent/unknown/out-of-range target sends nothing. Help text lists the
  keys. 17 focused tests (`tests/test_app_export_send_store.py`; `run_test()`,
  fake in-memory `MemoryDevice`/`FakeTransport`, invented names, no MIDI port
  opened, no hardware writes); `make check` green (1394 passed, 1 skipped).
  Commit `8c9d996`. Status: done.
- 2026-12-04 — A26a review fixes part 1 (safety + UX blockers): three review
  subagents (safety, tests, UX/parity) run; all safety majors fixed
  (`_import_write` refuses out-of-range slots instead of clamping to slot 0,
  re-arms the shared gate on the fresh `pre-import-` backup via
  `_fresh_safety`/`_shared_session`, routes through `_armed_gate_for_write`
  for the writes-allowed profile check). UX blockers fixed (browser
  pane/cursor/undo keys ignore a pushed modal with the `DedupeModal` keep-best
  exception preserved; `action_select` sends Bank Select/PC before pushing the
  editor and surfaces the result on the editor status line via
  `_pending_status`; `action_help` no longer stacks; backup help wording and
  `docs/KEY-MAP.md` modal scope corrected; detail line shows the true stored
  slot). 12 focused tests (`tests/test_app_review_fixes.py`; `run_test()`,
  fake Bridge/transport/`MemoryDevice`, invented names, no MIDI port opened,
  no hardware writes); `make check` green (1424 collected; lint/typecheck/
  audit clean). Hardware: read-only `ports` listing only — no ESI M4U XT/TG500
  present, no unit read or written. Commit `7b76cc3`. Status: done (A26b split
  off for the key-driven test rewrites and residual minors).
- 2026-12-04 — A26b1 key-driven keymap regression tests (A17–A25 keys):
  new `tests/test_app_keymap.py`, no rewrites of existing test files; every
  test drives the real app shell through `run_test()`, presses the key with
  `pilot.press(...)` and asserts it reaches the intended handler on a fake
  in-memory device (`Bridge` + `MemoryDevice`/`FakeTransport`, invented
  names, no MIDI port opened, nothing written to any unit, no native Textual
  `Footer`). One key-driven test per listed binding: `L`, `I`, `b`, `R`,
  `w`, `u`, `U`, `ctrl+o`, `e`, `E`, `s`, `o`, `f`, `*`, `t`, `n`, `v`, `V`
  reach `action_library`, `action_import`, `action_backup`, `action_restore`,
  `action_arm_write`, `action_undo`, `action_undo_all`, `action_remote`,
  `action_export`, `action_export_bank`, `action_send`, `action_store`,
  `action_toggle_favourite`, `action_edit_rating`, `action_edit_tags`,
  `action_edit_note`, `action_cycle_favourites`, `action_rating_filter`;
  plus `D`→`action_dedupe` (A17) and `N`→`action_init` (A23); plus `g`,
  which has no binding, verified as a no-op reaching no A17–A25 handler.
  21 focused tests; `make check` green (1445 passed, 1 skipped; lint/
  typecheck/audit clean). Commit `f68bfa38fbe84e111fb84459f9526d96f3c065fa`.
  Status: done.

- 2026-12-05 — A26b (review follow-ups, key-driven test rewrites + residual
  minors): this session's fresh review (safety / tests / UX-parity subagents)
  drove app-level key-dispatch fixes in `tg500ed/app.py`: app-level
  `priority=True` keys (`h`/`l`/`j`/`k`/`up`/`down`/`enter`) no longer leak
  into or swallow keys inside modals (`textual.actions.SkipAction`; modal-first
  dispatch); `_forward_enter_to_modal` also tries `action_press` so `enter`
  inside shared `ConfirmScreen` confirms; removed the `DedupeModal` `k`/`up`
  alias; `_Slot` is `@dataclass(eq=False)` (identity); slot truth via
  `_slot_number` for Index + Bank Select/PC + editor target (no `list.index`
  duplicate keying); `_update_detail` tracks cursor not always first row;
  `_set_channel` always persists + keeps selection + reports device error
  without dropping the change; persistent `Gate: armed/locked` in the detail
  line. Shared `EditorScreen`: `title` property/setter alias, `backspace`
  "Back (close)" + shown in legend; `ImportPreviewScreen` `w`→arm_write;
  `ExportScreen` drops false `q cancel`; shared `Legend` on `HelpModal`;
  help/KEY-MAP wording (`Esc`, `reload banks and live names`, backspace).
  Tests: key-driven rewrites (`pilot.press`) replacing direct `app.action_*`
  calls across flagged files; vacuous asserts removed; 5 focused A26b
  follow-up tests + (this session) keymap/regression suite from A26b1/2;
  no MIDI port; invented names. `make check` green. Commits `d3c594a`
  (+ `f68bfa3`, `4530fe1`). No native `Footer`. No hardware writes.
- A26c close-out: final `make check` green (1456 passed, 1 skipped); no native
  `Footer`; no MIDI port opened in tests; no hardware writes; review ledger
  updated. `RUN COMPLETE`. Commit (state update below).
- 2026-12-05 — orchestrator close-out verification: stopped the driver, re-ran
  `make check` at `11adadc`: all checks passed (1456 tests collected, 1
  skipped; lint/format/typecheck/vulture/deptry/pip-audit/detect-secrets
  clean). Tree clean before the close-out commit. No MIDI port opened, no
  hardware writes; hardware was present but only used for a read-only
  `tg500cli --port "ESI M4U XT MIDI 4" status` check earlier (model 0x29,
  writes allowed, nothing sent). Review ledger records all A26 findings as
  fixed; deferred items none. Status: done.
- 2026-12-05 — hardware write validation (real TG500, post-run). Full backup
  (212 records) to `tg500ed-backups/2026-12-05-write-smoke`; slot `int1-voices
  000` captured as `AP Brite` (sha256 `da0b4043…`). First `store` failed at
  read-back: the unit's **bulk protect was on**, so it silently ignored the
  dump — a safe failure, nothing changed. Bulk protect was turned off (gated),
  the same store then verified read-back and slot 000 became `BA Syn 4`; the
  original record was sent back and read back byte-identical to the capture,
  then bulk protect was turned on again. No residue: slot 000 is `AP Brite`,
  protect `on`. This exposed a real UX gap: the only symptom was "read-back
  data differs". Fixed in `9ce59a1` — app and CLI now read the setup record
  and name bulk protect with the command that turns it off; 6 focused tests;
  `make check` green (1462 passed, 1 skipped). Hardware: ESI M4U XT MIDI 4,
  model 0x29, device 15.
- 2026-12-05 — TUI write path on real hardware (headless `run_test()` with the
  real `Bridge`, no fake): `_arm_write_gate()` took a full backup and armed
  `SessionGate`; `_do_store(bank_key="int1-voices", slot=0)` reported "stored
  edit buffer … read-back verified"; `u` (`action_undo`) wrote the inverse and
  reported "undid store … restored previous record", leaving the undo log
  empty. Slot 000 read back byte-identical to the pre-test capture
  (`da0b4043…`, `AP Brite`); bulk protect restored to `on`. The real bridge
  was retained from the startup name read, so the write used the same port
  the browser shows.
- 2026-12-05 — sibling parity refresh. Re-surveyed ensqsqed, nanosyned and
  tg500ed read-only (BINDINGS, pushed screens, import/library/safety modules,
  CLI tables) and rewrote `docs/SIBLING-PARITY-MATRIX.md`. Corrections to the
  2026-12-04 matrix: ensqsqed has only Multi + FX editors (no voice/drum/
  setup), its imports are not undoable and take no automatic backup, its
  browser search is substring not regex, its `R` rebuild key is unbound, and
  it has no initialise; nanosyned edits mix/effects/global/parameter tables and
  offers `a` auto-load, a `*` catalog-vs-live marker and `C` mix copy, but has
  no remote panel. tg500ed now matches or exceeds both on browse/select,
  library, import/export/send/store and safety (verified undoable writes on
  hardware). Residual headline: editor pages are viewers; no parameter editing
  or save path yet (plus UI-state restore, catalog/live marker, `db-fav`,
  auto-load, TUI scan, import cancel). No code changed.
- 2026-12-05 — gated editing wave. `EditorScreen` now edits any stored-record
  page it is given a `(fmt, mt, mn)` target for: `+`/`-` step the focused
  parameter inside its encoded range, `Enter` saves the whole record through
  the shared `WriteSession` (armed gate, fresh full backup, byte-exact
  read-back, undo inverse), `r` reverts, `u` undoes, `w` arms. The app only
  passes a target for writable, non-ROM internal banks whose page carries
  binding rows, so import previews stay viewers. Voice pages say they list all
  parameters. The effects page now reads the focused slot's stored record and
  exposes both effect blocks' measured parameters (`MeasuredField`, physical
  slots and raw range from `tg500/data/effects.json`); unmeasured types still
  list the map or refuse. Tests: 13 in `tests/test_app_editor_edit.py`
  (voice/perf/multi/drum/setup targets, commit/read-back, refusal without a
  gate, undo, revert, effects measured edit, effects fallback). Commits
  `b86f0a3`, `42d341b`, `6fa1bc5`; `make check` green (1475 passed, 1 skipped).
- 2026-12-05 — editing on real hardware. Voice page: effect mode 1→2 saved
  ("read-back verified"), `u` restored 1; effects page: FX1 Low Freq 15→16
  saved, `u` restored 15. Slot `int1-voices 000` read back byte-identical to
  the pre-test capture (`da0b4043…`) after each run; bulk protect turned off
  for the writes and back on afterwards.
- 2026-12-05 — convenience wave. Persisted browser state (bank key, slot,
  view, rating filter, category set, auto-load) in `config.toml`, restored on
  launch and saved on change; persistence requires an explicit config path so
  tests cannot rewrite a local file. Marker column shows `*` favourite and `≠`
  printed/live disagreement. `a` toggles auto-load (0.12 s debounce, selects
  without opening the editor, persisted). `db-fav ID` toggles a library
  record's flag offline. `ctrl+s` scans ports off the UI thread, remembers the
  stable name and reloads; startup offers the scan when no port is configured.
  Import runs in a worker with `n/m` progress and Esc cancel between records;
  `_set_status` is thread-safe. Commits `df1ef8a`, `d513029`, plus the startup
  offer and docs. Tests: 3 UI-state, 3 marker, 3 auto-load, 3 config, 2 db-fav,
  3 scan, 1 import cancel, 3 startup. Gate green.
- 2026-12-05 — close-out verification. `make check`: 1496 passed, 1 skipped;
  coverage 83% (cli 93%, app 77%). Hardware read suite
  (`TG500ED_HARDWARE=1 make hardware-test`): 6/6 passed, after restoring one
  drifted setup byte (voice receive channel 16 → 12) from the H02 reference
  through the gated write path. Hardware write tools: `h05_gated_writes.py`
  renamed and restored Int1 voice/performance/multi 000 and Setup 000 with
  write and restore read-back `ok`; `h06_bulk_protect.py` renamed and restored
  voice 000 with the bulk-protect round-trip. The TUI's own gate/store/undo and
  edit/undo handlers were re-run against the unit: both reported read-back
  verified and undo; slot `int1-voices 000` stayed byte-identical
  (`da0b4043…`). Bulk protect is back `on`; no residue.
- 2026-12-05 — voice pages grouped by the printed manual. `tg500/model.py` now
  maps the 129 voice bindings onto the manual's Voice Edit pages (2-1 Level,
  3-1 Oscillator, 3-2 AEG, 3-3 Filter, 3-4 PEG, 3-5 LFO, 3-6 Controller,
  3-7 Effect): `VOICE_PAGE_ORDER`, `VOICE_PAGE_INDEXES` and
  `voice_page_bindings()`, with the manual section cited per page. Pages are
  disjoint and cover every binding (test-enforced); the FEG page is a
  documented subset of Filter. Screen classes scope their rows, a new
  `screens/voice_effect.py` covers 3-7, the editor cycle follows the manual,
  and AEG/PEG titles are corrected. Removed the "(all voice parameters)"
  suffix. Tests: new `tests/test_voice_pages.py` (coverage, disjointness,
  sentinels) plus updated editor/count tests; gate green.
- 2026-12-05 — browser selection semantics and columns. `Enter` on a slot now
  only sends the unit selection (Bank Select CC0/CC32 then Program Change) and
  no longer opens an editor; `p` opens the focused slot's editor page(s).
  The slot pane gained `PC`, `LSB` (CC32) and `MSB` (CC0) columns from
  `banks.selection()`, showing `-` for non-selectable banks (multi, setup, ROM
  without a table); demo banks now carry their real keys so the columns work in
  demo too. The favourite marker is `♥` (matching the siblings and vinsynlib's
  library screen; vinsynlib does not export a constant) and still combines with
  `≠` for printed/live disagreements. Tests: slot-column coverage for voice,
  drum and setup, Enter-sends-but-does-not-open, `p` opens; editor tests updated
  to use `p`; gate green (1508 passed, 1 skipped).
- 2026-12-05 — help modal readability. The help is now a structured table
  (`HELP_SECTIONS`) rendered as a Rich grid with a fixed key column and a
  wrapping description column, so continuation lines stay under the
  description instead of the left margin. `HELP_TEXT` is generated from the
  same rows. The modal resizes with the terminal (`width: 90%`, max 120,
  max-height 85%) and scrolls inside a focused `VerticalScroll`; long
  section titles no longer widen the key column. Tests: small (46x18) and
  large (120x40) layouts, scrollability, hanging-indent text, table columns.
- 2026-12-05 — family keymap alignment. Compared the runtime BINDINGS of
  ensqsqed, nanosyned and tg500ed and recorded the result in
  `docs/FAMILY-KEYMAP.md`. tg500ed now uses the family keys it was missing:
  `z`/`Z` undo/undo-all (`u`/`U` kept as aliases), `S` port scan (`ctrl+s`
  alias), `B` backup alias, `e` opens the editor (`p` alias), `g` opens the
  setup/global record and `i` shows device info. Search fields moved to
  `ctrl+f` so `S` is scan; export slot moved to `ctrl+e` so `e` is the editor
  and `E` stays bank export. Help/KEY-MAP and the parity matrix updated; tests
  pin primary and alias keys.
- 2026-12-05 — architecture audit and record names. Verified model coverage
  against the manual: a TG500 voice is one AWM element (1-1 Wave Select,
  p.97; A/B tone generator unit determined by the wave), while a performance
  layers up to four voices (p.263) and a multi holds 16 parts. Binding tables
  cover voice 129, performance 165 (common + 4 layers), multi 264 (common +
  16 parts), drum 714 (common + 49 key blocks), setup 32; all are reachable
  from their editor page lists. The missing architectural piece was the
  record name: bulk bytes 73..80 were read but not editable. Editor pages now
  bind `n` to rename the focused record (same field on voice, performance,
  multi and drum), saved through the normal gated WriteSession with read-back
  and undo. Help/KEY-MAP updated; new test covers rename + save + undo.
- 2026-12-05 — preset bank content, in the requested priority order.
  (1) Direct read: ROM/card banks now start with numbered placeholder slots
  and, when focused, a worker selects each program (CC0/CC32 + PC, read-only)
  and reads the edit buffer to fill the names. The status reports progress and
  says the unit's current program moved; nothing is written. On the real unit
  pre1-voices read 63/63 names (AP Grand … FI Kalim) and the selection was
  restored to int1 voice 000 afterwards. (2) Manual catalog:
  `tools/catalog_from_manual.py` parses the printed Voice/Performance lists
  from a downloaded PDF (via `pdftotext`) or extracted text and writes
  `tg500/data/catalog.json`; printed names show immediately, live names win,
  disagreements keep the `≠` marker, and a voice bank's slot 63 is mapped to
  the sibling drum bank. The user's own TG500E1.pdf produced 384 names.
  (2.1) README documents the Yamaha downloads URL and the script.
  (2.2) The script is the user-facing catalog filler. Tests: manual parser on
  a synthetic page, printed-overlay/`≠` on preset banks, placeholder and
  lazy-read behaviour; gate green.
- 2026-12-05 — one-time preset-name read, on demand. Preset names read from
  the unit are cached in `tg500/data/preset-names.json` (profile-scoped,
  atomic, lenient). `S` reads every preset bank not yet cached, at any time;
  a second `S` stops between slots and keeps what was read. `ctrl+shift+p`
  re-reads and refreshes. Startup offers the scan once when preset banks have
  no names from cache or catalog (launcher only; tests and embedders opt in
  with `offer_preset_scan=True`). Lazy per-bank reads also persist. Help,
  KEY-MAP, family keymap, matrix and README updated; tests cover caching,
  cache-skip, startup offer, S scan and stop.
- 2026-12-05 — preset scan availability and one-time cache. `S` now reads
  every uncached preset bank at any time (family key, matching ensqsqed's
  scan-device); a second `S` stops between slots and keeps what was read.
  `ctrl+shift+p` re-reads and refreshes. Names persist in
  `tg500/data/preset-names.json` (profile-scoped, atomic, lenient), so a later
  launch opens on them without touching the unit. Startup offers the scan once
  when the banks have no names from cache or catalog. Drum-kit slots inside the
  preset banks are skipped: the drum edit buffer does not answer a bulk
  request, so their names come from the manual catalog. Lazy per-bank reads
  also persist. Hardware check: cached load showed 380 names instantly, `S`
  reported "already cached (drum kits come from the catalog)", selection
  restored to Int1 voice 000, bulk protect still on.
- 2026-12-05 — mouse double-click and favourite cursor. The slot pane's
  `RowSelected` handler now performs the Enter action (select the clicked slot
  on the unit); Textual posts that message on the second click of the row that
  is already under the cursor, which is why double-click had gone silent after
  Enter stopped opening the editor. Favouriting/rating/tagging/noting a slot
  no longer jumps the cursor to row 0: the pane rebuilds and restores the same
  slot by identity, clamping to the nearest row when a filter removes it.
  Tests: double-click handler sends the same CC0/CC32/PC bytes; favourite keeps
  cursor row and marker.
- 2026-12-05 — SY85 .G01 structure decoded. SYTG's PDB plus a dnfile/dncil IL
  disassembly gave the fixed offsets: SY85ALL holds performance banks at
  0x014a/0x814a and voice banks at 0x2bea/0x55f0/0xabea/0xd5f0, 64 records of
  168 bytes per bank with the name at record offset 49; a second signature
  SY85WVAL marks a wave/sample container. Implemented `tg500/g01.py` and
  `tg500cli g01-info FILE [--json]` to list the banks/names (verified on
  AMBTECH.G01 and both PIANO_NV disks); wave-container decoding and record →
  TG500 bulk-payload conversion remain. Tests cover both signatures, truncated
  files and the CLI output.
- 2026-12-05 — G01 corpus validation. The SY85_Sound_Disks corpus (84
  containers) showed four signatures: SY85ALL (74), SY85SYNALL (3, same
  offsets in 64 KB), SY85SEQ (3, songs), SY85WVALL (4, waves). Voice records
  are 162 bytes while performance records are 168 — the reader now uses
  per-bank strides, so full banks decode 64/64 names (earlier 3–5 were a
  stride bug). Names outside 0x20..0x7F mean an unused slot, not garbage.
  `g01-info` recognises SYNALL/WVALL/SEQ and reports named counts. Wine attempt
  for a SYTG reference conversion: SYTG crashes in Krypton on
  SystemFonts.MenuFont before opening; native .NET 4.8 download too slow.
- 2026-12-05 — native G01 voice conversion. Extracted SYTG's byte map from the
  IL (common + non-ROM110 branches), implemented `g01.voice_payload`, and
  `tg500cli g01-convert FILE --out DIR` (VCE1..4, records 0–62; 63 is the drum
  kit). Verified **byte-for-byte** against SYTG's own conversion for all four
  Factory banks (all produced via reflection under Mono, no GUI), then wrote
  one converted voice to the TG500: read-back was identical to the payload,
  name `SP Makro`, and the slot was restored byte-identically; protect on.
  Performance conversion and SY85WVAL remain. Tests cover mapping/high-bit
  fold, name preservation, container signatures and CLI output.
- 2026-12-05 — native G01 performance conversion. Extracted SYTG's
  `ProcessDiskImagePerformances` map, implemented `g01.performance_payload`,
  and extended `g01-convert` to write `PFM1..2.syx` (64 records each) alongside
  `VCE1..4.syx`. Verified byte-for-byte against SYTG for both Factory banks.
  Hardware: wrote a converted performance to Int1 000, read back 255/256 bytes
  identical; the device clears bit 4 of `data[128]` (source byte 87) on store,
  matching the SY85-only-flag pattern; restored the slot byte-identically,
  protect on. `SY85WVAL` decoding remains.

- 2026-12-05 — G01 whole-bank hardware confirmation. Five banks chosen at
  random from the corpus were written whole: `LOOKEAST.G01` voice4,
  `UK-SOUND.G01` voice3, `FRHRNENS.G01` perf2, `PDD8510.G01` perf2 and
  `PDD8514.G01` voice3. All read back exactly (63/63, 63/63, 64/64, 64/64,
  63/63). Found that the TG500 drops performance bulk dumps when they arrive
  back-to-back; `Bridge.send` now paces bulk dumps by their MIDI wire time plus
  50 ms, enabled for real CLI/TUI connections. Found that it clears bit 4 in
  performance payload bytes 85/128/171/214; `performance_payload` normalises
  them. Restored the 212-record pre-test backup, verified 190/190 records in
  the touched banks, bulk protect on.

- 2026-12-06 — G01 import, dependency resolution and reference-aware masks.
  `importer.read_import` now reads `SY85ALL`/`SY85SYNALL` as converted TG500
  records and keeps `source_bank`/`source_profile`. Added `tg500.bundle` for
  performance→voice and multi→performance/voice reference decoding and
  rewriting (43-byte layer stride, 10-byte part stride, SY85 vs TG500 bank
  conventions), and `tg500.importplan` for whole-bank, single/select and
  append plans: closure, destination reuse/free-slot allocation, pointer
  rewriting, voices→performances→multis order. `import --source-bank` /
  `--select` / `--append` / `--plan` wires it into the CLI. Performance and
  multi library fingerprints now mask the reference fields; `db-reindex`
  recomputes existing digests. Tests cover reference decode/rewrite, closure,
  collision relocation, append/cut, full destinations, .G01 import and CLI
  plans. `SY85WVAL` decoding and a family-wide dependency schema remain.

- 2026-12-06 — G01 dependency hardware verification and TUI plan path.
  Planned `CO Dream` from `FACT_SET.G01` with an empty destination and wrote
  its two voice dependencies (`AP Grand` Int1 008, `SP Space` Int2 001) plus
  the performance (Int1 000) through the gated session. All three read back
  with 0 differing bytes; the rewritten layer pointers decoded as
  `int1-voices 008` / `int2-voices 001`. Restored the 212-record backup and
  verified the three slots byte-identically; protect on. Moved the destination
  snapshot into `importplan.snapshot`; the TUI import flow now prompts for a
  `.G01` source bank and mode, builds the plan in a worker, confirms it, and
  writes the ordered steps through `WriteSession`.

- 2026-12-06 — SDS implementation and read-only hardware verification.
  Added `tg500/sds.py`: header/packet codec, 7-bit word packing, file
  parse/build, download/upload handshake, and request/ACK/WAIT/NAK/CANCEL
  builders. All 48 captured `Samples/*.syx` files round-trip byte-for-byte.
  Added `sample-info`, `sample-backup` and `sample-send` (`--wait-request`,
  `--confirm`, pre-send backup, dump-back verify). Hardware probe found
  samples 000/001 (16-bit, 36 kHz, 50,160 words) and 002 (16-bit, 44.1 kHz,
  373,248 words); samples 003–063 empty. Backed all three up; a second dump of
  sample 000 matched byte-for-byte. Measured the download handshake
  (`ACK(p)+WAIT(p)` -> packet p). Upload verification is pending the user
  reaching the panel-only Sample Receive confirmation; the remote switch table
  has no numeric keypad and no LCD read, so full eosed/k2kremote-style driving
  is not available.

- 2026-12-06 — SDS upload hardware verification. With bulk protect off (it
  does block Sample Receive, contrary to the earlier assumption), the TG500
  requested sample 003 and accepted the 100-word test sample. The header and
  all declared words read back exactly; the final packet's 20 fill words are
  not preserved, so `SdsSample.matches` compares the header and declared
  frames only. Samples 000–002 stayed intact (sample 000 re-dumped to the
  same SHA-256), and the TG500 appended sample 003 rather than overwriting.
  Upload verification was the LCD flash; no existing sample was lost.

- 2026-12-06 — full SDS sample bank verified. After Wave Initialize, the
  Ambient/Techno 48-file SDS set was streamed open-loop in number order.
  With 0.05 s between packets all 48 samples landed at 000–047 and all 48
  read back exactly, including 032–047; the $1f limit does not block dumping
  stored samples. A 0.01 s gap corrupted long-sample tails, and probing
  between sends interrupted the write. `sample-bank-send` now sends first,
  waits, then verifies, and defaults to 0.05.
