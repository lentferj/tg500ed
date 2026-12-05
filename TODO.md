<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# TODO

What is open. *How* anything was established goes in `docs/`, not here.
The full plan is `docs/IMPLEMENTATION-PROMPT.md`.

## Out of scope for v1

- **Sample RAM, wave memory and SY85 `.G01` images — parked, see
  [docs/SAMPLE-RAM-TODO.md](docs/SAMPLE-RAM-TODO.md).** The TG500 side is
  understood (SDS dump request/transmit, 1 MB battery-backed SYEMB06 wave RAM,
  Wave Edit data not dumpable). The blocker is reading the SY85 `.G01`
  floppy-disk images that carry the user’s sound sets, so the phases
  (disk-image reader → SDS core → sample-info → backup → send → annotations)
  wait for that. No sample code is in v1.
- **Sequencer editing.** The SY85 profile carries sequencer and rhythm
  data; the TG500 does not have a sequencer in the sense the SY85 does.
  Neither is decoded or driven by v1. The SY85 manuals are read for the
  bank and setup differences only.

## Open before SY85 writes

- **SY85 writes are disabled until a real SY85 is on the bench.** The
  profile is read-only (`writes_allowed=False`). The same model ID (`0x29`)
  is not enough: the setup bulk format differs (`0065SY` on the SY85,
  `0066SY` on the TG500) and the SY85 bulk set includes data this tool
  does not drive. Remove the restriction only after a full backup, a
  read-back-verified write and a restore have all been done on hardware,
  and record the date and the port in `docs/RESOLUTION_NOTES.md`.

## Open, general

- **Effect map provenance.** `tg500/data/effects.json` is committed as one
  TG500's measurement with its date, port, profile and device number. Re-run
  H04 if another unit or firmware differs; do not present it as universal.
- **Hardware verification.** The TG500 bench work is orchestrator-only and
  is tracked in the run log; the software cards must stay green when the
  unit is unreachable. Do not claim a hardware pass that did not happen.
- **Factory reset.** Documented as the last resort in
  [DISCLAIMER.md](DISCLAIMER.md). The procedure itself is in Yamaha's
  TG500 Owner's Manual; this program does not send it.
