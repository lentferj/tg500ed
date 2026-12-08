# Sample-import autonomous waves

Status: **historical run plan** for branch `sample-import` (2026-12-07),
completed on 2026-12-08. The real executor and `sample-import` CLI now exist
and have run on the unit; the analysis and current status are in
`docs/SAMPLE-IMPORT-PLAN.md`. This file is kept as the small-task breakdown
the wave orchestrator executed.

## Run rules

- Branch: `sample-import`. Never commit to `master`; never merge or push.
- Commit after each green wave; the shell runner, not the agent, commits.
- No hardware/MIDI/panel writes unless a wave says so and
  `SAMPLE_IMPORT_HARDWARE=1`. W7 is the only hardware wave and is off by
  default.
- Each wave is a fresh `opencode run` primary session. It delegates every
  atomic task to `atomic-worker`; it does not implement tasks itself.
- Max 3 attempts per atomic task, then the next free model. The shell also
  retries the whole wave 3 times per model and falls through the ladder.
- Small tasks only. If a task needs more than one focused edit/test cycle,
  split it before delegating.

## Free-model ladder

1. `opencode/deepseek-v4.1-flash-free`
2. `opencode/flint-40b-free`
3. `opencode-go/iceman-contributor-free`
4. `opencode-go/subq-savant-1.4-free`
5. `opencode-go/muse-spark-1.3-contributor`
6. `opencode-go/beam-contributor`
7. `opencode-go/deepseek-v4.1-flash` (final fallback)

## W0 — scaffold (done before the run)

- Branch, project orchestration config, wave/orchestrator agents, runner,
  this document.
- Baseline: `make check` on the branch.

Acceptance: `make check` green; no feature code.

## W1 — WVALL PCM and SDS conversion

Goal: turn one decoded WVALL sample into an SDS sample that the existing
`sds` builder can send, without hardware.

- **W1.1** Add a function in `tg500/wvall.py` that extracts one sample's
  PCM words from the image: 16-bit signed big-endian at `+0x2000`, `frames`
  words starting at the sample's `base`. Refuse out-of-range base/frames.
  Tests: synthetic image with known words, first/last word, short image,
  zero frames.
- **W1.2** Add a rate/metadata helper. The 30-byte sample record's bytes 1–2
  are the only rate identity; if the mapping is not known, expose an explicit
  `rate_hz`/`period_ns` input and a clear `None`/refusal rather than a guess.
  Tests for the chosen contract.
- **W1.3** Add a function in a new `tg500/sampleconvert.py` (or a documented
  `wvall`/`sds` seam) that builds an `sds.SdsSample` from a WVALL image +
  sample number + explicit metadata. Use `sds.SampleHeader`/`SdsSample`
  directly; do not duplicate checksum/packing code. Tests: header fields,
  word count, loop fields, `sds.build_file` round-trip through
  `sds.parse_file`.
- **W1.4** If a local known SDS file is available (read-only), add an opt-in
  test or a script that compares extracted PCM/header against it. Never
  commit the sample data.

Acceptance: focused tests; `make check` green; no hardware.

## W2 — Sample inventory and manifest

Goal: a read-only model of source and target wave memory.

- **W2.1** Add `tg500/sampleplan.py` dataclasses for one sample slot
  (number, occupied, name/rate/frames/loop/keymap), one waveform (number,
  name, sample numbers, low/high), and a manifest (waveforms, samples,
  provenance, panel-assignment flag). JSON read/write with schema version.
- **W2.2** Add a read-only inventory function over a device-like object:
  SDS header probes + `0040SA` keymap reads, tolerant of timeouts/empty
  slots. Tests with a fake device.
- **W2.3** Add a WVALL→manifest builder: waveforms/names/sample groups/key
  ranges, and mark the panel-assignment state unknown. Tests on a synthetic
  WVALL.
- **W2.4** Add free-sample-slot selection and a report; samples append, so
  this is a planning fact, not a write. Tests.

Acceptance: focused tests; `make check` green; no hardware.

## W3 — Sample dependency planner

Goal: given selected voices/performances, compute the sample and keymap
steps and the voice wave-number remaps.

- **W3.1** Parse a voice's wave bank/number from the `0065VC` payload
  (offsets 119, 120–121). Tests for preset, card, user RAM and malformed
  records.
- **W3.2** Map a user-RAM wave number to the source WVALL waveform and its
  sample group; preset/card waves need no internal samples. Tests.
- **W3.3** Build a `SamplePlan` for a set of voices: dedupe samples/keymaps,
  reuse target samples/waveforms when the manifest says they match, otherwise
  assign free slots in append order and record the voice wave-number remap.
- **W3.4** Recurse from performances through the existing record plan to the
  voices, then to samples. Deduplicate across all layers. Tests for one
  performance with two voices sharing a sample.
- **W3.5** Strict vs append policy: strict refuses when there is no
  reuse/free slot; append plans free slots only. No overwrite/wave-RAM
  deletion.

Acceptance: focused tests; `make check` green; no hardware.

## W4 — Two-phase executor (fake devices)

Goal: execute a `SamplePlan` + record plan without touching hardware.

- **W4.1** Define the phase result/status model: sample backup, sample send,
  keymap send, record write, verification, partial failure. Keep the record
  `WriteSession` and the SDS transfer separate.
- **W4.2** Add a fake-device executor: sample backup API call, SDS send,
  `0040SA` keymap send, verify-after-batch, then record plan write; restore
  or report on failure. No `Wave Initialize`.
- **W4.3** Tests: success ordering, sample failure aborts records, record
  failure leaves/report samples, no panel assignment, strict refusal.
- **W4.4** Document the real-unit command mapping; do not run it.

Acceptance: focused tests; `make check` green; no hardware.

## W5 — UI integration

Goal: the import plan shows the sample phase.

- **W5.1** Extend `ImportPlanScreen` with sample/keymap rows (sample number,
  rate/frames, target slot, waveform, role) and a red “panel assignment
  required” row when the manifest is not confirmed.
- **W5.2** Wire `W`/the sample window as the source worksheet; show the
  manifest and free slots. No writes.
- **W5.3** Extend the selective import flow to show the sample plan before
  ctrl+s; the write still requires the gate and the record plan.
- **W5.4** Tests for rows, warnings and cancellation.

Acceptance: focused tests; `make check` green; no hardware.

## W6 — Integration, docs and full gate

- **W6.1** Update `docs/SAMPLE-IMPORT-PLAN.md`/`SAMPLE-RAM-TODO.md`/KEY-MAP
  to match the implemented API and remaining panel-only steps.
- **W6.2** Full `make check`.
- **W6.3** Write a concise handoff: what is implemented, what is fake-only,
  exact hardware/panel steps left, and the branch commit list.

Acceptance: full gate green; handoff committed.

## W7 — Optional real-unit smoke (off by default)

Only when `SAMPLE_IMPORT_HARDWARE=1`:

- Read-only `sample-info`/`0040SA` inventory; if the port is busy or the
  unit does not answer, skip and say so.
- A single documented SDS/keymap/voice smoke using the existing CLI, no
  panel sequence, no Wave Initialize, and no backup (per the operator's
  choice). Verify with dump-back where the tool supports it.
- Never invent panel steps. Report the exact remaining panel work.

## Definition of done for the run

- W1–W4 green on the branch; W5 green if time; W6 handoff.
- Every wave has a focused test plus a green full gate before its commit.
- No master merge, no hardware writes outside W7, no uncommitted changes at
  the end.
