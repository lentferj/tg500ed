<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# TODO

What is open. *How* anything was established goes in `docs/`, not here.
The full plan is `docs/IMPLEMENTATION-PROMPT.md`.

## Out of scope for v1

- **Sample RAM, wave memory and SY85 `.G01` images, see
  [docs/SAMPLE-RAM-TODO.md](docs/SAMPLE-RAM-TODO.md).** The SY85 `.G01`
  reader, WVALL PCM/keymap decode, SDS core, sample planning, the
  `sample-import` executor and the combined record+sample transaction are
  merged into `master` (5cb7b18). Waveform Enable/From/To is driven by
  `panel-assign`; only waveform names remain manual. Library sample assets
  (sidecar store, capture/link, missing-only send, CLI and TUI) live on the
  `sample-library` branch; see
  [docs/SAMPLE-LIBRARY-PLAN.md](docs/SAMPLE-LIBRARY-PLAN.md).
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

## Library sample assets (`sample-library` branch)

Implemented on `sample-library`; not yet merged:

- sidecar `wave_assets.sqlite` beside sysexdb, content-addressed samples,
  keymaps and wave sets (`tg500/waveassets.py`);
- library import capture/link and the `(s)` row marker
  (`tg500ed/libraryassets.py`, `tg500ed/syxdbui.py`);
- missing-only device sends with a full PCM hash check, dense waveform
  blocks, record remap and device manifest
  (`tg500/wavedevice.py`, `tg500ed/librarywavesend.py`);
- TUI background send with progress, panel-assignment prompt and the `A`
  asset-detail modal;
- WVALL base decode fixed to the 256-word address (`raw[6:8] << 8`), so
  every sample number converts; Mega-DX7's 64 samples capture from the
  non-volatile Disk1/Disk2 pair;
- CLI `library-assets capture|link|stats|sets|backup` and `db-import`
  sample capture (`--no-samples` to skip).

Still open:

- **Base+pitch hardware check.** Embedded PCM is stored at the 44.1 kHz
  base with the record's pitch offset, so no rate prompt is needed. One A/B
  check against an SDS-at-source-rate send is still owed; see
  [docs/SAMPLE-LIBRARY-PLAN.md](docs/SAMPLE-LIBRARY-PLAN.md).
- **Library backup/restore.** `B` in the library and
  `library-assets backup DIR` copy the library, sidecar and device manifest;
  there is no restore command yet.
- **`db-send --with-samples`.** The TUI sends missing samples; the single
  `db-send` CLI path still writes records only.
- **SIMM/volatile last-sample truncation.** The ProPiano SIMM Disk2 ends 246
  words before its last sample's declared frames; capture refuses it rather
  than padding. The non-volatile variants fit.
