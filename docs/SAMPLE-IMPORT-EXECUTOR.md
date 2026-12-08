# Sample-import executor: real-unit command mapping

Status: **real adapter and CLI, exercised end to end** (2026-12-08).
`tg500.sampleexec.BridgeSampleExecutor` implements the executor device over a
`tg500.bridge.Bridge`, and `tg500cli sample-import` drives the whole
backup → samples → keymaps → verify sequence. The real run sent source sample
47 to appended slot 52 and verified it; details are in
`docs/SAMPLE-IMPORT-HARDWARE.md`. This file maps every phase onto the existing
CLI commands and records the remaining limits.

## 1. Ordering contract

The executor follows this fixed order and never reorders it:

1. **Sample backup** — the phase exists because the record backup does not
   cover wave RAM. `BridgeSampleExecutor` writes a `NO-BACKUP.txt` marker by
   default; run `tg500cli sample-backup DIR` first if a dump is wanted, and
   pass `take_backup=True` only to an adapter that actually implements it.
2. **SDS sample sends** — open-loop, in sample-number order.
3. **`0040SA` keymap sends** — after the samples they describe.
4. **Batch verification** — samples by header/dump-back, keymaps by dump-back,
   once after the whole batch (a probe between SDS sends interrupts the
   receive).
5. **Record plan write** — only after samples, keymaps and verification pass.

Samples and keymaps always go before records. A sample, keymap or
verification failure aborts the record phase, so no voice or performance is
written. A record failure leaves the already-appended samples; the executor
reports them (`samples_remain`) or restores the sample backup when it was
given a `restore` callback.

The record `WriteSession` stays separate from the SDS transfer: the executor
does not wrap wave-RAM traffic in the record gate, and the record writer is
the existing gated import path. `sample-import --records` supplies that writer
and only reaches it after the sample/keymap verification passes. There is
**no Wave Initialize** anywhere in the executor.

## 2. Real-unit command mapping

Run these read-only/step commands in the order shown.

| Step | Command | Notes |
| --- | --- | --- |
| One sample transaction | `tg500cli sample-import IMAGE --waveform N --samples DIR --allow-write --yes` | Plans free slots, renumbers the SDS headers, then runs the executor. `--plan` is offline and prints the plan. |
| Records + samples | `tg500cli sample-import IMAGE --records FILE --to BANK --source-bank BANK --select N --append --samples DIR --allow-write --yes` | Derives the sample plan from the resolved record steps, applies wave remaps, then writes records after verification. |
| Later run | `... --waveform-offset N` | Places the referenced waveforms in a dense block starting at `N`; `panel-assign --waveform-offset N` prints the matching panel range. |
| Inventory (read-only) | `tg500cli sample-info --first 0 --last 63 --json` | Number, bits, rate, frames, loop. Compare headers, not just slot numbers. |
| Sample backup | `tg500cli sample-backup DIR --first 0 --last 63` | Writes `sampleNN.syx` plus `manifest.json` (header fields, SHA-256). Refuses a non-empty `DIR` unless `--force`. |
| BulkPr off | `tg500cli --allow-write --yes protect off` | Sample Receive is blocked while bulk protect is on. |
| Samples | `tg500cli sample-bank-send DIR --allow-write --yes --gap 0.05` | SDS open-loop, `sample*.syx` in number order, appends to the next free slot. Do not probe between sends. Verifies after the batch by default. |
| Keymaps | `tg500cli g01-keymap-send FILE --allow-write --yes` | Sends the planned `0040SA` keymaps (48 for the Ambient/Techno set) and verifies each by dump-back. |
| Records (preview) | `tg500cli import FILE --to BANK --plan --allow-write --yes` | Still previews and stops: `_cmd_import` checks the write gate before the `--plan` early return. |
| Records (write) | `tg500cli import FILE --to BANK --allow-write --yes` | Resolves dependencies, rewrites voice/performance pointers, writes through `WriteSession` with a pre-import safety backup. |
| Validated SysEx | `tg500cli send FILE --allow-write --yes` | Alternative when `FILE` is already a validated dump; validates targets, takes a safety backup, writes through `WriteSession`. |

`import` and `send` are record-only: they never touch wave RAM.

`sample-import` performs the inventory, sample sends, keymap writes and the
batch verification itself. With `--records` it also writes the resolved
voices/performances after that verification. The individual commands remain
useful for diagnosis and for sends that are not one waveform selection.

Post-batch verification:

- `tg500cli sample-info --first 0 --last 63 --json` (or the same range used
  for the send), compared against the planned headers/frames and the backup
  manifest.
- the `g01-keymap-send` dump-back comparison, which compares the editable
  keymap fields.
- `sample-bank-send` already dumps each sample back and compares headers and
  data; treat "not dumpable" as a failure for a planned slot.
- sample-verify full (dump PCM + header), headers (probe header/frames/rate/loop only), off (skip sample probe; keymaps still dump-back checked).

Compare header fields and frames, not just slot numbers: a wrong slot in the
append order still answers on a probe.

## 3. Append semantics and planned slots

The TG500 **appends** a received sample to the next free slot; it does not
overwrite the requested number. Planned target slots are therefore correct
only when the unit's free-slot order matches the plan. Confirm the order with
the backup/inventory and verify each sample's header after the batch; do not
assume a slot merely because the send "succeeded".

There is **no single-sample delete**. Removing or replacing one appended
sample is not possible by MIDI.

## 4. Rollback

Wave-RAM rollback is all-or-nothing:

- re-send the full `sample-backup` directory (its `sample*.syx`, e.g. with
  `sample-bank-send`). Because the unit appends, this reproduces the original
  slots only when the free-slot order is unchanged; otherwise run the panel's
  Wave Initialize first, then re-send the whole set.

The executor does neither: it never calls Wave Initialize and never re-sends a
backup on its own. If no `restore` callback is supplied, a failure is reported
with `samples_remain` rather than silently cleaned up; appended samples stay
until the operator restores or initializes.

## 5. Panel steps

Waveform **Enable/From/To** is now integrated as a switch sequence:

```text
tg500cli panel-assign FILE [--waveform N ...] [--dry-run]
```

It reproduces the exact sequence that was proven on the unit on 2026-12-06
for W00-W25. The panel must start on the **Assign screen of the waveform
before the first one to assign**; one iteration enables the next waveform and
raises `To` by `samples - 1` (`From` is auto-set by the TG500). `--dry-run`
prints the taps offline. There is no waveform-table readback, so the command
cannot verify the result.

Waveform **names** remain manual under `Wave Edit > Waveform > 1-3: Name`.
`0040WV` is ignored by the TG500, and the target's waveform table is not
readable over MIDI. The full worksheet, including names, is generated by:

```text
tg500cli g01-waves FILE --panel
```

`g01-keymap-send` covers the per-sample key range, pitch, loop and volume; it
does not assign a sample to a waveform.

## 6. What the adapter does not do

The real adapter does **not**:

- take a full sample backup (it writes a `NO-BACKUP.txt` marker; the operator
  for this run already had the source files and declined a wave-RAM dump);
- restore wave RAM on a failed send (it reports `samples_remain` instead);
- automate panel switches or waveform assignment;
- run Wave Initialize;
- write voices or performances.

`sample-import` writes wave RAM only when both `--allow-write` and `--yes`
are passed; `--plan` never opens the unit. `sample-import --records` writes
the resolved voices/performances after sample/keymap verification passes.
No command here runs Wave Initialize or writes a record directly.

`--wave-disk2 FILE` appends the Disk2 PCM at `0x400` for 1 MB two-disk sets
(Ambient/Techno style). Keymap volume defaults to 0 (full volume, wire
attenuation 0).
