<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# TODO

What is open. *How* anything was established goes in `docs/`, not here.
The full plan is `docs/IMPLEMENTATION-PROMPT.md`.

## Out of scope for v1

- **Sample dump and wave editing.** The TG500 can send and receive sample
  data in bulk. v1 reads enough of the documentation to write the protocol
  notes, and implements none of it: no sample dump, no wave view, no wave
  edit. Doing it properly needs its own record codec, a memory budget and a
  hardware card that is not in this run.
- **Sample import and export.** No `.wav`/`.syx` sample conversion, no
  sample bank import, no export. Same reason as above.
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
