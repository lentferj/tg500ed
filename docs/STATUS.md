<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# Project status

tg500ed is a command-line and Textual browser for Yamaha TG500/SY85
synthesizers. The TG500 is the verified target. The SY85 profile is best
effort, read-only and unverified.

## Where the project stands

- vinsynlib adoption (current dependency floor `vinsynlib[ui]>=0.8.0`): the
  0.7.1 extraction remains historical fact (archive/folder staging, library
  ingest, the hidden-row index, backup and clear backends, similar-sound
  ranking and the shared UI kit were moved then). The 0.8.0 adoption keeps that
  floor current and uses the shared library-screen features for browse/kind
  filtering, hidden view/hide/restore, detail, window-local help, backup and
  exact/similar dedupe in both windows (the library window and the dedupe
  window). TG500 interpretation, assets, MIDI and write safety remain local.
  The local `C` clear and `I` folder/archive import UI chains are intentionally
  retained as C01 and F01 follow-ups; shared clear/staging/ingest backends do
  not mean those UI chains were replaced, and this does not claim C01/F01
  completion, publication, fresh-environment resolution, hardware validation,
  or a new green full gate.
- Software cards T26b through T44 are complete, plus the autonomous TUI parity
  run (A1–A26c), the gated-editing wave and the convenience wave. Historical
  gate snapshot (not a current full-gate claim): `make check` was green at 1505
  passed, 1 skipped; coverage 83% overall.
- Hardware cards H01–H09 completed on the bench. H04 measured the full effect
  map: 91 types, 712 logical parameters, no empty slots. H07 exercised a
  PC-table write, one init record of each kind, and all 12 panel switches;
  everything was restored and stored memory still matches H02. H08's post-H07
  read comparison found all readable stored records match H02, with only the
  volatile edit buffers differing. H09 (SY85) is documented offline; no SY85
  hardware was used.
- The opt-in read-only hardware suite (`tests/test_hardware.py`, 6 tests) passes
  with `TG500ED_HARDWARE=1 make hardware-test`; normal `make check` skips it.
- Real-hardware write validation (2026-12-05): `tools/h05_gated_writes.py`
  renamed and restored voice/perf/multi/setup through the gated path, and
  `tools/h06_bulk_protect.py` round-tripped bulk protect; the TUI's own gate,
  store, edit and undo handlers were also driven against the unit. Every
  touched record read back byte-identical. A one-byte setup drift (voice
  receive channel 16 → 12) found by the read suite was restored from the H02
  reference before the final run.
- The measured effect map is committed at `tg500/data/effects.json` with
  provenance (`measured_utc`, port, profile, device number, tool). It is one
  TG500's measurement; re-run H04 if another unit or firmware differs.
- Autonomous TUI parity: all tasks A1–A26c complete (`RUN COMPLETE`); the
  browser reaches selection, editors, import, library, backup/restore, undo,
  init, remote, export/send/store and favourites/search. Follow-up waves made
  every stored-record editor gated-editable (`+`/`-`, enter save, revert,
  undo), added persisted UI state, printed-vs-live markers, opt-in auto-load,
  `db-fav`, off-thread port scan with a first-run offer, and cancellable
  imports with progress. See `docs/AUTONOMOUS-TUI-STATE.md` and
  `docs/SIBLING-PARITY-MATRIX.md`.
- Documentation card D01, full QA D02, the final run log D03 and the
  branch review are complete. Review fixes cover SY85 write refusal, the
  backup skipped-record manifest, the bridge real-time-byte frame split,
  voice-screen value decoding, missing db-record errors and broad CLI/TUI
  test coverage.
- Coverage: `tg500ed/cli.py` 93%, `tg500ed/app.py` 77%, overall 83%.
  Remaining uncovered lines are defensive/UI branches, not known defects.
## Confirmed vs inferred vs unknown

- Confirmed: TG500 bank model, parameter tables, bulk formats, checksum rule,
  port/device number 15, bulk protect on, 212 verified records in the run
  backup, H05/H06/H07 gated writes and restores, PC-table writes, init records
  and the 12-switch remote.
- Inferred: the 128x2 PC-table layout (confirmed read-only in H03), SY85
  voice/performance/multi/drum bulk layouts matching the TG500 (not verified).
- Unknown: all SY85 parameter values and record contents.

## How to resume

See `docs/AUTONOMOUS-RUN-STATE.md` for the checklist, commit hashes, hardware
backup paths and the exact next action. The state file is the source of truth
for resumption.

## Remaining risks

- H04 measured 139 two-slot effect parameters. `fx`/`set-fx` now read and write
  them as a 16-bit big-endian pair; `param_slot` still refuses them for callers
  that require exactly one slot, by design.
- The committed map is one unit's measurement, not a universal claim; the
  provenance note says so.
- Setup/init/restore writes require bulk protect to be off. The new
  `protect status|off|on` command can read/toggle it; `off` and `on` take the
  write tier (`--allow-write --yes`) because the bit lives in the stored setup
  record and gates every bulk dump. Restore it after the write window. The
  hardware tools already do this in a `finally`.
- SY85 writes stay disabled until a real SY85 is on the bench.
