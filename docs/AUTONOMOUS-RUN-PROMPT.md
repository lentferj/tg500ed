# Autonomous overnight run — tg500ed

You are the **orchestrator** for a fully autonomous implementation run. Do not ask the
user questions, do not wait for confirmation, and do not stop for a progress report.
Keep working until every selected card is implemented, the full gate is green, the branch
review is complete and every review finding is fixed — or until a hard stop condition
below is reached.

The user has pre-authorized all decisions in this file, including hardware writes.

## 1. Mission

Repository: `/home/lentferj/git-repos/tg500ed`
Branch: `master` (do not switch branches, do not create worktrees, do not push)
Target: complete the remaining plan in `docs/IMPLEMENTATION-PROMPT.md`.

Selected scope, in this order:

1. **T26b** — initialize records from E1's initial-data charts.
2. **T27** — import, export, send, store.
3. **T28** — sysex-library commands.
4. **T29** — render, spec and JSON.
5. **T30–T44** — the complete Textual TUI.
6. **H01–H09** — the full hardware sequence, including gated writes.
7. **D01–D03** — documentation, full QA and the final run log.
8. **Branch review** — emulate `/review branch`, fix every finding, re-run the gate.

The TG500 is the verified target. The SY85 stays read-only and unverified. Never write the
SY85.

## 2. Non-negotiable rules

1. **Official documentation only.** Use `docs/reference/tg500e1.txt`,
   `docs/reference/tg500e2.txt` and the PDFs in
   `/home/lentferj/Dokumente/SYNTHS/Yamaha TG500/`. Never read, copy or paraphrase code,
   data or `PROTOCOL.md` from `/home/lentferj/git-repos/tg500/` (brosilio/tg500).
2. **No Yamaha content in the repository.** No real voice, performance, multi, drum or
   wave names, no preset dumps, no ROM images, no extracted manual text. Tests and demo
   data use invented names. `tg500/data/` stays gitignored.
3. **Safety invariant.** Nothing is written to the instrument without a completed backup,
   an armed `SessionGate`, a write and a read-back; every write must have a way back.
   Never write a ROM or preset bank.
4. **Hardware order.** No hardware write before H02's backup is verified and compared
   with the pre-implementation backup. Bulk protect is restored in a `finally`.
5. **Every card is gated.** Run `make check` after each card. Do not commit a red card.
   Append a run-log entry with the real commit hash to `docs/IMPLEMENTATION-PROMPT.md`.
6. **No secrets.** Do not print or commit ports, paths or tokens that are not already in
   the repository's documented run log.
7. **Stay resumable.** Update `docs/AUTONOMOUS-RUN-STATE.md` after every atomic task so a
   later agent can resume from the checklist and ledger.

## 3. Orchestration model

You are the only agent allowed to:

- decide task order and commit;
- run `make check`, hardware commands and git;
- edit shared files when a subagent result must be integrated;
- maintain the run log and state file.

Subagents do the implementation. Use `subagent` with a fresh prompt and the smallest
scope that produces a reviewable result. **Never give a subagent an entire remaining
plan.** One atomic task should normally touch one file or one behaviour.

### 3.1 Atomic task rules

- One task = one deliverable: a function group, one screen, one test cluster, one
  transcription page, one documentation file.
- State the exact files the subagent may edit and the exact acceptance checks.
- Subagents must run only focused tests/linters; the orchestrator runs the full gate.
- Subagents must not commit, push, switch branches or edit `docs/IMPLEMENTATION-PROMPT.md`.
- Serialize tasks that touch `tg500ed/cli.py`, `tg500ed/app.py` or the same test file.
  Parallelize only independent files (for example separate TUI screen modules).
- If a subagent returns a partial result, split the remainder into a smaller task rather
  than asking the same subagent to continue blindly.
- Cap each subagent prompt with: "Stop after you have completed this task and run the
  listed focused checks. Do not continue to another card."

### 3.2 Model ladder

For each task, choose the **most suitable available free model**, then walk the ladder on
error, quota exhaustion, timeout or an unusable answer.

Preferred free models, by task:

| Task | First choice | Second | Third |
|---|---|---|---|
| Architecture, tricky integration, review | `opencode-go/beam-contributor#high` | `opencode/seaglass-alpha-free#high` | `opencode/tidepool-alpha-free#high` |
| Python implementation | `opencode/seaglass-alpha-free#high` | `opencode/deepseek-v4.1-flash-free` | `opencode/flint-40b-free#high` |
| Test writing | `opencode/tidepool-alpha-free#high` | `opencode/flint-40b-free#high` | `opencode/deepseek-v4.1-flash-free` |
| Textual/TUI | `opencode-go/beam-contributor#high` | `opencode/seaglass-alpha-free#high` | `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` |
| Documentation | `opencode/deepseek-v4.1-flash-free` | `openrouter/google/gemma-4-31b-it:free` | `opencode/flint-40b-free#high` |
| Mechanical/formatting | `opencode/flint-40b-free#high` | `opencode/nemotron-3.5-lightning-free` | `openrouter/google/gemma-4-26b-a4b-it:free` |
| Vision/OCR transcription | `opencode/nemotron-3.5-super-vl-free` | `opencode-go/beam-contributor#high` | `openrouter/nvidia/nemotron-3.5-super-vl:free` |

Full free fallback order after the task-specific first three:

1. `opencode-go/iceman-contributor-free`
2. `opencode/iceman-free`
3. `opencode/hy4-flash-free`
4. `opencode/mimo-v2.6-flash-free`
5. `opencode/nemotron-3.5-super-vl-free`
6. `opencode/nemotron-3.5-lightning-free`
7. `openrouter/scaledown/toolcall:free`
8. `openrouter/baidu/ernie-5.5-flash-preview:free`
9. `openrouter/recursive/flint-v1.0:free`
10. `openrouter/nvidia/nemotron-3.5-super-vl:free`
11. `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free`
12. `openrouter/google/gemma-4-31b-it:free`
13. `openrouter/google/gemma-4-26b-a4b-it:free`
14. `openrouter/openrouter/pareto-code`

After **all** free options fail or are exhausted:

15. `opencode-go/muse-spark-1.3-contributor`
16. `opencode-go/deepseek-4.1-flash-1017` — if this exact ID is unavailable, use
    `opencode-go/deepseek-v4.1-flash`.

Record the model used for every atomic task in the state file. If a provider/model is
unavailable, move on immediately; do not retry more than twice for the same failure.

## 4. Card protocol

For every card:

1. Mark the card `in progress` in `docs/AUTONOMOUS-RUN-STATE.md`.
2. Write the atomic task list for that card into the state file.
3. For each task: spawn a subagent with the ladder, review its result, run focused checks.
4. Integrate the card, run `make check`, inspect `cli.py` coverage where relevant.
5. Append a run-log entry to `docs/IMPLEMENTATION-PROMPT.md` with:
   date, card, model(s), contract, fixes, focused/total tests, coverage, gate result,
   commit hash, `Status: done`.
6. Commit the card and then the run-log entry, in the repository's existing style:
   - implementation commit uses the card's commit message from the plan;
   - run-log commit is `Record the <card> run`.
7. Mark the card `done` in the state file.

If a card cannot be completed safely:

- leave the tree clean and gated;
- mark it `blocked` with the exact reason and the next atomic step;
- continue with the next independent card;
- never fake a pass or commit broken code.

## 5. Card-specific instructions

### T26b — initialize records

- E1 pages 283–293 are image-only. Render them at 150–200 dpi with `pdftoppm` and read
  the images; do not guess values.
- Transcribe, one page/table per atomic task:
  - performance (p. 283);
  - normal voice (p. 284);
  - drum kits DR Kit / DR Zones / DR GMIDI / DR Efect (pp. 285–292);
  - multi (p. 293).
- Put the transcribed data in a new pure-data module (for example `tg500/initial.py`),
  not in `cli.py`. Every value carries its source page and is marked `verified=False`
  until H07.
- Implement `init BANK SLOT [--key N]` for voice, drum, performance and multi. It should
  build the record from the documented initial values, validate every binding, take the
  usual full safety backup, arm the gate, write via `WriteSession`, and read back.
- Refuse setup initialization (no documented initial setup record).
- Tests use invented names and assert the documented values, not real preset data.

### T27 — import, export, send, store

- `import FILE [--to BANK]` previews or imports through `importer.read_import`.
- `export ...` writes a `.syx` stream from the library or a bank.
- `send FILE` sends a validated stream with `--allow-write --yes`, previewing every
  record and refusing ROM/absent targets.
- `store BANK SLOT` stores the edit buffer into a writable slot through the gate.
- Reuse `backup`, `dumps`, `importer`, `WriteSession`; do not duplicate validation.

### T28 — sysex-library commands

- `db-import`, `db-list`, `db-rate`, `db-tag`, `db-note`, `db-dedupe`, `db-capture`,
  `db-send` with `--db`.
- Use `tg500.syxdb`/`vinsynlib.syxdb` only; no direct SQL. `db-send` supports
  `--preview` (edit buffer + optional note) and a gated stored-slot send with read-back.
- Tests use a temporary library and invented names.

### T29 — render, spec and JSON

- Add `--render table|json` and `--spec`; keep existing human output as the default.
- JSON is stable and documented; `--spec` describes the command tree as data.
- No device is opened by `--spec` or offline rendering.

### T30–T44 — TUI

- Follow the TUI acceptance in `docs/IMPLEMENTATION-PROMPT.md`: Textual app, two-pane
  browser, `Tab`/`Shift+Tab`, arrows/`jk`/`hl`, `Enter`, `u`, `r`, `w`, `?`.
- Workers use `@work(thread=True)`, the shared exchange lock and `call_from_thread`.
  MIDI only in the worker; the gate is checked on the main thread before the worker.
- Demo mode is silent and never opens a port. Tests use `run_test()` with the fake device.
- One `_literal()` per screen module for unit-derived strings. New bindings live in the
  screen's own `BINDINGS`.
- Atomic order: T30 browser shell; T31–T34 voice pages; T35 effects; T36 performance;
  T37 multi; T38 drum; T39 setup; T40 library browser; T41 library import/capture/dedupe;
  T42 library send/preview; T43 backup/restore/undo; T44 demo/screenshots/help.
- Use the effects map from H04. If H04 has not run, the effects screen must show the
  measured-map refusal, not invent slots.

### H01–H09 — hardware

The orchestrator runs these; **never delegate hardware to a subagent**.

Bench: ESI M4U XT, TG500 on `ESI M4U XT MIDI 4`, device number 15, bulk protect on.
Pre-implementation backup: `~/git-repos/tg500ed-backups/2026-12-03-pre-implementation/`.
It currently contains **213 checksum-valid records + manifest**; verify this from the
manifest and record the real count. Do not repeat the stale 212 claim without checking.

1. **H01 — inventory, read-only.** Probe ports by substring; confirm the TG500 on MIDI 4;
   read setup, Int1/Int2 voices, Int1 performances, multis and both drums. Record bench
   facts in `docs/RESOLUTION_NOTES.md`.
2. **H02 — app backup.** `tg500cli backup all --port "ESI M4U XT MIDI 4"` into
   `backups/2026-12-03-autonomous/` (durable). Verify every checksum and SHA-256; compare
   record count and per-file SHA-256 with the pre-implementation backup. Record both
   paths. Stop all writes if this fails.
3. **H03 — decode verification.** Read every internal record through the app; spot-check
   names and representative parameters against the manuals and the backup. Record
   confirmed vs inferred.
4. **H04 — effect sweep.** Run `tools/fxsweep.py --port "ESI M4U XT MIDI 4"
   --arm-writes`; produce the gitignored `tg500/data/effects.json`; spot-check three types
   by hand; record method and limits. This is the only write before H05 and only touches
   the edit buffer.
5. **H05 — first gated writes.** With H02 armed: rename one internal voice, store it, read
   it back, restore it from the backup, verify. Repeat for one performance, one multi and
   the setup. Use a full safety backup before each write.
6. **H06 — bulk protect round-trip.** Read setup byte 6; turn it off with a parameter
   change; write one record by bulk dump; read back; restore the record, restore the
   protect byte; verify. Use `finally` for the protect byte.
7. **H07 — PC table, switches, init.** Exercise the PC table entries, all 12 panel
   switches, and one init record of each kind; restore everything and verify against H02.
   This confirms or refutes the 128×2 PC-table layout inferred in T26.
8. **H08 — final regression.** Full backup again; diff against H02; run the hardware test
   suite; record pass/fail and any drift.
9. **H09 — SY85.** Read the SY85 manuals; keep the profile read-only; document the
   differences and the unverified status. No SY85 hardware.

If the unit is unreachable: mark H01–H08 `SKIPPED-OFFLINE` in the run log and state file,
keep all software cards green, and do not claim hardware verification.

### D01–D03 — docs and QA

- **D01:** `README.md`, `docs/PROTOCOL.md`, `docs/RESOLUTION_NOTES.md`,
  `docs/QUALITY_CHECKS.md`, `docs/KEY-MAP.md`, `docs/STATUS.md`, `TODO.md`,
  `DISCLAIMER.md`, `LICENSE`. State confirmed vs inferred vs unknown; list every
  suppression and why; generate KEY-MAP from the bindings; honest handoff in STATUS.
- **D02:** full QA: `quality/`, `tests/`, `Makefile`, CI. Fix real defects, not symptoms.
- **D03:** final run log in `docs/IMPLEMENTATION-PROMPT.md`; include hardware result,
  backup paths, coverage, model usage, and any remaining risk.

## 6. Branch review

After all cards are done and gated:

1. Collect the branch diff `git log --oneline` and `git diff <first-unfinished>..HEAD`.
2. Emulate `/review branch` with at least three independent review subagents:
   - correctness/safety invariants (backup, gate, read-back, ROM/SY85 refusals);
   - tests/coverage/CI/docs consistency;
   - protocol/model/CLI contract and hardware claims.
3. Write every finding to `docs/AUTONOMOUS-RUN-STATE.md` under a review ledger, with
   severity, file/line, and a proposed fix.
4. Fix findings with the same model ladder, smallest atomic task first. Re-run focused
   tests after each fix and `make check` after each batch.
5. Re-review the changed areas. Repeat until no high/medium findings remain.
6. Commit review fixes and a final `Record the branch review` run-log entry.

## 7. Stop conditions

Hard stops only:

- no model in the ladder can run (record the error, leave a resumable state file);
- a change would violate a safety invariant and cannot be made safe;
- the physical unit fails a write and cannot be restored from H02 (stop writing, restore,
  record the failure);
- the repository cannot be returned to a gated state.

Otherwise keep going. There is no wall-clock cutoff and no user confirmation.

## 8. State file

Maintain `docs/AUTONOMOUS-RUN-STATE.md` with:

- a checklist of every card and atomic task (`todo` / `in progress` / `done` / `blocked`);
- the model used per task;
- commit hashes;
- hardware backup paths and verification results;
- review findings and their fix status;
- the exact next action for a resuming agent.

## 9. Definition of done

- All selected cards (T26b, T27–T29, T30–T44, H01–H09, D01–D03) are done or explicitly
  `SKIPPED-OFFLINE` with a recorded reason.
- `make check` is green; `cli.py` remains at 100% line and branch coverage unless a
  justified exception is recorded.
- Every run-log entry has a real commit hash.
- The branch review has no open high/medium findings.
- The tree is clean and `docs/AUTONOMOUS-RUN-STATE.md` says how to resume.
