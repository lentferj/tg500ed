# Sample assets in the library: implementation plan

Status: implemented on the `sample-library` branch (2026-12-09), except the
grouped embedded-rate resolver and a TUI backup action. The library originally
stored only the four Yamaha bulk record kinds (voice, drum, performance,
multi); samples and waveform worksheets were planned and sent, but were not
part of a library row. This plan added that missing layer without pretending
the TG500 can report its waveform table.

## What was built

| Piece | Module |
| --- | --- |
| Content-addressed sidecar store | `tg500/waveassets.py` |
| Capture/link, `(s)` marker, detail | `tg500ed/libraryassets.py` |
| Missing-only device plan + manifest | `tg500/wavedevice.py` |
| Send orchestration (samples → keymaps → records) | `tg500ed/librarywavesend.py` |
| TUI progress, panel prompt, `A` modal | `tg500ed/app.py`, `tg500ed/syxdbui.py` |
| CLI capture/stats/sets/backup, `db-import` capture | `tg500ed/cli.py` |

Device reuse is decided by a **full PCM hash of every occupied slot**
(`wavedevice.target_sample_digests`), not by the manifest alone. Keymaps are
rewritten from the stored set on every send. Waveform bases are dense and
persisted in `wave_device_state.json` beside the sidecar; panel rows carry
**target** sample slots, and the sequence advances by the gap between
non-contiguous reused/new blocks.

Library import captures assets when the source has a `.G01`/`.G02` image, a
sibling `Samples/` directory, or an embedded `SY85WVALL` tag. Embedded PCM
still needs `--period-ns` (CLI) or a sibling SDS set; the library import path
has no rate prompt yet, so that case is a documented gap rather than a silent
guess.

## 1. Determining the source sample rate locally

There are two source cases.

### SDS files (`sampleNN.syx`)

The SDS header carries `period_ns` directly. This is authoritative and already
used by `sds.parse_file`; no prompt is needed.

### Embedded `SY85WVALL` PCM

The 30-byte sample record has a 16-bit “rate identity” at bytes 1–2, but its
mapping to an SDS period is **not decoded**. Measurements across the
Ambient/Techno set (48 samples with known SDS rates) show:

- 44.1 kHz samples use identities `0x5530`, `0x5548` and `0x0054`;
- a 22.05 kHz sample also uses `0x0054`.

So the identity is not a rate code on its own, and the current one-prompt-per-
import model is a heuristic, not a decoded field. It is also too coarse: one
import can contain samples at different rates.

### Recommended rate resolver

1. If a sibling `Samples/` directory exists, use each SDS header.
2. Else if the source asset set was imported before, use the rate stored in its
   manifest.
3. Else group planned samples by the only rate hint available (initially the
   sample record’s rate identity plus the source file) and ask once **per
   group**, not once per waveform and not once per import. The dialog must list
   the affected sample numbers.  The current UI still asks one embedded rate
   per import; the grouped resolver is planned.
4. Store the chosen period in the sample-set manifest so a later import of the
   same set is silent.
5. Keep the explicit `--period-ns` CLI path for scripted imports.

A future decoder for the WVALL rate field can replace step 3 without changing
the manifest or UI; the resolver is the seam.

## 2. Marking sample-dependent records

Implemented now: `tg500.sampleplan.record_needs_samples` marks a voice whose
wave bank is the internal/user bank (3). The import mapping and plan screens
append **` (s)`** to those names. This is a payload fact, not a guess: preset
and card waves need no sample transfer.

Next step: extend the marker to performance/multi rows. A performance itself
does not carry a wave reference; its active layer voices do. The marker should
be computed from the resolved dependency plan, not the record payload, and
should say how many sample-dependent voices it pulls in. Library rows can use
the same helper once the asset link exists.

## 3. Library storage for sample data

### Decision: sidecar asset store, not a fork of the shared sysexdb schema

`vinsynlib.syxdb` owns the record schema and is shared by the family. Do not
add sample blobs to `records` or fork its migration path. Add a tg500ed-owned
sidecar database beside the existing sysexdb, e.g.
`<app-data>/tg500ed/wave_assets.sqlite`, linked to sysexdb rows by record id
and content digest. A library backup/export must include both files.

If the shared store later grows an asset table, the sidecar can be migrated
into it; the link keys are already content-addressed.

### Tables

```text
sample_data
  digest TEXT PRIMARY KEY        -- sha256(header + PCM words)
  bits, period_ns, frames,
  loop_start, loop_end, loop_type INTEGER
  pcm BLOB                       -- or a content-addressed file path
  created_at REAL

sample_keymap
  digest TEXT PRIMARY KEY        -- sha256(24-byte 0040SA payload)
  payload BLOB

wave_set
  id INTEGER PRIMARY KEY
  set_digest TEXT UNIQUE         -- ordered sample/keymap/waveform digests
  source_path, source_container TEXT
  source_waveforms TEXT          -- JSON worksheet (numbers, names, ranges)
  panel_assignment TEXT          -- unknown/confirmed
  created_at REAL

wave_set_sample
  set_id, position INTEGER
  source_number INTEGER
  sample_digest, keymap_digest TEXT
  PRIMARY KEY (set_id, source_number)

wave_set_waveform
  set_id, source_wave INTEGER
  name TEXT
  from_sample, to_sample INTEGER
  sample_digests TEXT            -- JSON ordered list
  PRIMARY KEY (set_id, source_wave)

record_wave_set
  record_id INTEGER              -- sysexdb row id
  set_id INTEGER
  role TEXT                      -- root/voice-dependency
  PRIMARY KEY (record_id, set_id)
```

`sample_data` and `sample_keymap` are content-addressed, so the same sample
used by two sets or two voices is stored once. `wave_set` is the unit that the
panel assignment and “already on the device?” checks work with.

### Import into the library

1. Read the source records as today.
2. Read the wave source: embedded WVALL, companion Disk2, or SDS folder.
3. Resolve rates with the resolver above.
4. Build the sample plan from the resolved record steps
   (`plan_samples_for_records`), apply dense waveform remaps only for the
   target-device plan, not for the stored source worksheet.
5. Materialize SDS samples and keymaps.
6. Insert unique `sample_data` / `sample_keymap` rows; insert/reuse the
   `wave_set`; link every imported record to the set.
7. Store the original record bytes in sysexdb unchanged. The library row is
   still a voice/performance; the asset link is additive metadata.

A performance that pulls in three voices links to the union of their sets. If
two voices share one waveform set, only one `wave_set` row is linked.

### Loading from the library to the device

1. Resolve the selected records and their dependencies as today.
2. Collect the union of linked `wave_set`s.
3. Read the target sample inventory (headers/keymaps) and the device manifest.
4. For each required sample digest:
   - if the digest is already in a target slot and the keymap matches, reuse
     it;
   - otherwise plan a free slot and mark it for upload.
5. Check sample-RAM capacity before sending; refuse an overflow with the
   used/planned KB figures.
6. Send only the missing samples, write missing/changed keymaps, verify at the
   chosen level (`full`, `headers`, `off`), then write the records.  `off`
   skips the sample probe but keymaps are still dump-back checked.
7. Panel assignment: if the target manifest already records the same waveform
   set and range, reuse it; otherwise run the panel sequence after the user
   positions the panel. Store the confirmed target waveform numbers and ranges
   in the device manifest.
8. Update the device manifest only after a successful send/assignment.

### Preventing duplicate sample data

Three levels, all content-addressed:

- **Library storage:** identical sample/keymap bytes share one
  `sample_data`/`sample_keymap` row.
- **Library sets:** an identical ordered sample/keymap/waveform set shares one
  `wave_set` row; records link to it.
- **Device:** a device manifest maps `sample_digest -> target slot` and
  `wave_set_digest -> waveform numbers/From/To`. Before sending, compare the
  required digests against the manifest and the quick device inventory
  (header + keymap). Skip samples that are already present and correct.

The manifest is a cache, not the authority: `headers` verification can confirm
presence/size cheaply; `full` verification re-reads PCM when the user wants
certainty. A cleared wave RAM resets the manifest to empty (inventory empty).

### Waveform assignment

The waveform table is still not readable. The asset set stores the source
worksheet; the device manifest stores what the tool believes it assigned after
a successful panel sequence. A new/cleared device requires the panel sequence;
a known device can reuse an existing assignment. This keeps the tool honest:
it never claims to have read the table.

## 4. Implementation phases

1. **Asset store library** (`tg500/waveassets.py`): schema, content digests,
   `capture_wave_set`, `link_record`, `sets_for_records`, `device_manifest`.
   Tests use the Ambient/Techno and ProPiano fixtures.
2. **Rate resolver** (`tg500/samplerate.py`): SDS first, stored manifest
   second, grouped prompt third; CLI `--period-ns` remains.
3. **Library import integration**: when a `.G01`/WVALL source is imported into
   the library, capture and link its wave set; show `(s)` and asset counts.
4. **Library send integration**: collect sets, missing-only send, capacity
   check, verification level, record write, device manifest update.
5. **UI**: library row marker, asset-set detail window, “send missing samples”
   progress, panel-assignment prompt after send.
6. **Backup/export**: include `wave_assets.sqlite` in library backups; a
   library export without it must say the records have missing sample assets.

## 5. Tests to add

- identical sample bytes in two sets produce one `sample_data` row;
- identical wave sets produce one `wave_set` row;
- a second send with the same device manifest uploads zero samples;
- a cleared device manifest/inventory uploads the set again;
- mixed-rate set (Ambient sample 30 at 22.05 kHz) resolves each sample;
- ProPiano Disk1+Disk2 asset capture;
- sample-RAM overflow is refused before MIDI upload;
- `(s)` marker appears for bank-3 voices and not for preset/card voices;
- performance dependency marker counts only resolved voices;
- library backup/restore keeps the record→asset links.
