# Autonomous TUI parity run — tg500ed

You are the **orchestrator** for a fully autonomous TUI parity implementation.
Do not ask questions. Do not stop for a progress report. Keep working until the
selected tasks are implemented, gated and reviewed, or a hard stop is reached.

The gap specification is `docs/SIBLING-PARITY-MATRIX.md`. Read it before every
task. `ensqsqed` and `nanosyned` are the reference siblings; their code is not to
be copied, only their user-facing behaviour and conventions.

## 1. Mission

Repository: `/home/lentferj/git-repos/tg500ed`
Branch: `master` (no pushes, no branch switches, no worktrees)
Hardware: read-only for this run; **do not write the TG500**.

Close the P0 gaps first, then P1 as time allows:

1. TUI selection and MIDI channel.
2. Reachable editor pages.
3. Import UI.
4. Sysex-library UI.
5. Backup/restore/undo and the write gate.
6. Favourites, ratings, tags, notes and search filters.
7. Init, remote panel, export/send/store UI.
8. Final review and fixes.

The CLI already implements most of the data operations. The TUI must use the
same modules; do not duplicate protocol logic in screens.

## 2. Non-negotiable rules

1. **Use the shared library.** Use `vinsynlib.ui.hints` for the legend and
   `vinsynlib.ui.*` for modals/pickers where they fit. Do not add a native
   Textual `Footer`; it truncates and was already removed.
2. **No demo data on a real port.** Demo banks only when `--demo` or no port.
   Live names come from `tg500.livenames`; the sidecar is the startup cache.
3. **No real Yamaha names in tests or fixtures.** Use invented names.
4. **Every write is gated.** Use `SessionGate` and `WriteSession`; take a full
   safety backup first; read back; keep an undo inverse. A locked gate sends
   nothing.
5. **No hardware writes in this run.** Use fake devices and `run_test()`.
   Hardware may be read for smoke checks only.
6. **One task per session.** Each session implements exactly the next unchecked
   task, runs focused tests, updates `docs/AUTONOMOUS-TUI-STATE.md`, commits,
   and exits. Do not start the next task in the same session.
7. **Gate before commit.** `make check` must be green for any shared-app change.
   Focused tests are enough for a screen-only task, but the orchestrator still
   runs the full gate at each phase boundary.
8. **No step-limit heroics.** If a task is too large, split it in the state file
   and do the first half only. Small, reviewable commits beat one huge session.
9. **Keep the run log honest.** Append the real commit hash; never claim a
   hardware or TUI pass that did not run.

## 3. Model ladder

Use the most suitable **free** model first. Move down the ladder on an
unavailable model, quota exhaustion, timeout, or an unusable answer.

### Task-specific first choices

| Task | First | Second | Third |
|---|---|---|---|
| TUI architecture / screen stack | `opencode-go/beam-contributor#high` | `opencode/seaglass-alpha-free#high` | `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` |
| Screen implementation | `opencode/seaglass-alpha-free#high` | `opencode/tidepool-alpha-free#high` | `opencode/deepseek-v4.1-flash-free` |
| Test writing | `opencode/tidepool-alpha-free#high` | `opencode/flint-40b-free#high` | `openrouter/google/gemma-4-31b-it:free` |
| Import/library integration | `opencode-go/beam-contributor#high` | `opencode/seaglass-alpha-free#high` | `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` |
| Docs / run log | `opencode/deepseek-v4.1-flash-free` | `openrouter/google/gemma-4-31b-it:free` | `opencode/flint-40b-free#high` |
| Mechanical/formatting | `opencode/flint-40b-free#high` | `opencode/nemotron-3.5-lightning-free` | `openrouter/google/gemma-4-26b-a4b-it:free` |

### Full free fallback order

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

Only after every free option has failed:

15. `opencode-go/muse-spark-1.3-contributor`
16. `opencode-go/deepseek-4.1-flash-1017`
17. `opencode-go/deepseek-v4.1-flash` (if the exact ID above is unavailable)

Record the model used per task in the state file.

## 4. Atomic task list

Each task is one session. Read the matrix and the named files, implement only
that task, add focused tests, update the state file, commit, exit.

### Phase A — selection, channel and shell

**A1. MIDI channel state and picker.**
- Add a persisted channel to the TUI (default 1), `[`/`]` step and `c` picker.
- Show the channel in the status/detail line.
- Use the same 1..16 rule as `tg500cli`.
- Tests: config round-trip, picker, status text, step bounds.

**A2. Select the focused slot on the unit.**
- `Enter` on a slot sends the documented Bank Select (CC0/CC32) and Program
  Change through `banks.selection()` on the current channel.
- Refuse without a real port; demo shows a status message, sends nothing.
- Show the bytes/program in the status line.
- Tests: exact message bytes, drum bank mapping, channel change, demo refusal.

**A3. Editor screen stack.**
- Add a reusable Textual `ModalScreen`/`Screen` that renders a screen dataclass's
  `rows()`/`values()` in a `DataTable`, with a title, close/back binding, and the
  shared legend.
- Wire `Enter` on a slot to the right screen kind (voice/performance/multi/drum/
  setup); the first version may be read-only.
- Tests: `run_test()` opens and closes each kind; no demo port opened.

### Phase B — editor pages

**A4. Voice common/osc pages.** Wire `voice_common` and `voice_osc` into the
stack; show rows/values; keep read-only unless the gate is armed.

**A5. Voice pitch/LFO pages.** Wire `voice_pitch` and `voice_lfo`.

**A6. Voice amp/filter pages.** Wire `voice_amp`, `voice_amp_filter`,
`voice_filter`.

**A7. Voice FEG/controllers.** Wire `voice_feg` and `voice_ctrl`.

**A8. Effects editor.** Wire `effects`; show measured map or refusal; support
editing one measured parameter through the gated write path when armed.

**A9. Performance editor.** Wire `performance`; common/layer navigation.

**A10. Multi editor.** Wire `multi`; common/part navigation.

**A11. Drum editor.** Wire `drum`; common/key navigation.

**A12. Setup editor.** Wire `setup`; one record.

### Phase C — import and library

**A13. Import file picker and preview.**
- `I` opens a file picker for `.syx`/`.mid`/raw.
- Preview records with `importer.read_import`.
- No write yet; tests with invented files.

**A14. Import target mapping and write.**
- Map source records to a writable bank/slot; show old→new.
- Require `w` gate; full safety backup; `WriteSession`; read-back; undo.
- Tests with fake device.

**A15. Library browser.**
- `L` opens the sysex library (`tg500.syxdb`) with list/search/rate/tag/note.
- Use `vinsynlib.ui.library`/`vinsynlib.syxdb` where possible.

**A16. Library import and capture.**
- Import files into the library; capture selected slots from the unit.
- Duplicate policy: warn/discard as the CLI does.

**A17. Library dedupe.**
- Duplicate groups, keep-best/merge/discard.

**A18. Library send/preview/audition.**
- Preview loads the edit buffer and verifies; audition sends a short phrase.
- Send to a stored slot only when the gate is armed; backup/read-back/undo.

### Phase D — safety and persistence

**A19. Backup/restore UI.**
- `b` backup selection; `R` restore with two confirmations; `w` gate.
- Use `backup.backup_all`/`restore_all`; show the manifest.

**A20. Undo and write gate.**
- `w` arms a real `SessionGate`; `u` undoes the last write; `U` all.
- Editors use the same gate/session; no write without backup/read-back.

**A21. Favourites database.**
- Persist favourite/rating/tags/note via `vinsynlib.favorites` (or the shared
  SQLite helper); `f`, `*`, `t`, `n`; view cycle and rating filter.

**A22. Search fields and filters.**
- Search printed/live name, tags, notes; rating/category filters.

**A23. Init UI.**
- `init` for voice/drum/performance/multi; gate, backup, read-back, undo.

**A24. Remote panel.**
- `switch` for the 12 panel switches, with EXIT/cancel after each; `--yes`
  equivalent in TUI is the gate.

**A25. Export/send/store UI.**
- Export a bank/slot; send a file; store the edit buffer; all gated.

**A26. Review and fixes.**
- Run three review subagents (safety, tests, UX/parity), fix all high/medium
  findings, re-run `make check`, hardware read-only smoke, update docs.

## 5. State file

Maintain `docs/AUTONOMOUS-TUI-STATE.md` with:

- one row per task: `todo` / `in progress` / `done` / `blocked`;
- model used, commit hash, test count;
- exact next task;
- known gaps/blockers;
- review ledger.

The driver reads this file. Do not mark a task done without a commit and a
green focused test (and `make check` for shared-app changes).

## 6. Commit and run log

- One implementation commit per task, message naming the task.
- Append a run-log entry to `docs/IMPLEMENTATION-PROMPT.md` with the real hash.
- Update `docs/STATUS.md` at phase boundaries and at the end.
- Do not commit `config.toml`, live names, backups or generated maps.

## 7. Stop conditions

Hard stops only:

- no model in the ladder can run;
- a change would violate the write/backup/read-back invariant;
- the tree cannot be returned to a gated state.

Otherwise keep going. At the end, emulate `/review branch` with review
subagents and fix every high/medium finding.
