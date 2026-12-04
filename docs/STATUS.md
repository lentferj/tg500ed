<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# Project status

tg500ed is a command-line and Textual browser for Yamaha TG500/SY85
synthesizers. The TG500 is the verified target. The SY85 profile is best
effort, read-only and unverified.

## Where the project stands

- Software cards T26b through T44 are complete and gated (`make check`
  green, 1218 tests; 84% overall coverage).
- Hardware cards H01, H02, H03, H05, H06 and H08 completed on the bench.
  H04 (effect sweep) is blocked with an empty effect map. H07 (PC table,
  switches, init) is blocked (partial) after a transient misaligned read;
  the unit was restored from H02 and verified. H09 (SY85) is documented
  offline; no SY85 hardware was used.
- Documentation card D01, full QA D02, the final run log D03 and the
  branch review are complete. Review fixes cover SY85 write refusal, the
  backup skipped-record manifest, the bridge real-time-byte frame split,
  voice-screen value decoding, missing db-record errors and broad CLI/TUI
  test coverage.
- Final coverage: `tg500ed/cli.py` 93%, `tg500ed/app.py` 72%, overall 84%.
  Remaining uncovered lines are defensive/UI branches, not known defects.
## Confirmed vs inferred vs unknown

- Confirmed: TG500 bank model, parameter tables, bulk formats, checksum rule,
  port/device number 15, bulk protect on, 212 verified records in the run
  backup, H05/H06 gated writes and restores.
- Inferred: the 128x2 PC-table layout (confirmed read-only in H03), the
  effect slot map (not measured; H04 blocked), SY85 voice/performance/multi/
  drum bulk layouts matching the TG500 (not verified).
- Unknown: all SY85 parameter values and record contents; effect slot map;
  the full 12-switch and init-record exercise (H07).

## How to resume

See `docs/AUTONOMOUS-RUN-STATE.md` for the checklist, commit hashes, hardware
backup paths and the exact next action. The state file is the source of truth
for resumption.

## Remaining risks

- H04 effect map is empty; the effects screen shows the measured-map
  refusal rather than inventing slots.
- H07 init/switch exercise needs supervised bench work before it is safe
  unattended.
- SY85 writes stay disabled until a real SY85 is on the bench.
