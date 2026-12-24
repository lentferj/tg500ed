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

The WVALL base is a 16-bit word address with an implied zero low byte
(256-word blocks).  The earlier 24-bit decode read `raw[8]` as the base's low
byte and shortened every sample from slot 32 upward by one word per `0x100`;
after the fix, the Ambient/Techno corpus matches its 48 SDS files exactly,
including slots 32–47.  The volatile/SIMM variants keep absolute addresses
and are read relative to the image's lowest base.

Device reuse is decided by a **full PCM hash of every occupied slot**
(`wavedevice.target_sample_digests`), not by the manifest alone. Keymaps are
rewritten from the stored set on every send. Waveform bases are dense and
persisted in `wave_device_state.json` beside the sidecar; panel rows carry
**target** sample slots, and the sequence advances by the gap between
non-contiguous reused/new blocks.

Library import captures assets when the source has a `.G01`/`.G02` image, a
sibling `Samples/` directory, or an embedded `SY85WVALL` tag. Embedded PCM
uses SDS headers when present, otherwise the 44.1 kHz wave-memory base plus
the record's own pitch offset; `--period-ns` overrides that base. The library
import path needs no rate prompt.

## 1. Determining the source sample rate locally

### The record has no rate field

The 30-byte sample record's “rate identity” at bytes 1–2 is a misnomer:

- **byte 2 is the original key**, so `0x5530`, `0x5548` and `0x0054` are just
  `0x55` plus key 48/72, and `0x00` plus key 84;
- **bytes 4–5 are the 16-bit pitch code**, the same value the `0040SA` keymap
  carries (`0x200A` = Pitch 0).

The only rate evidence is that pitch code. The record's code is
`key_code(original_key) + 125 + D`; the fixed key code and 125 are format
bias, so `D` is the rate/pitch shift. Across the Ambient/Techno set (48
samples with known SDS headers):

| Samples | `D` | SDS period | Effective rate |
|---|---:|---:|---:|
| 47 samples | 0 | 22675 ns | 44.1 kHz |
| sample 30 | 994 | 45351 ns | 22.05 kHz |

So `D` is a downward shift from the **44.1 kHz wave-memory base**: 0 = base,
994 = one octave down. The keymap's neutral is `0x200A`, so the keymap pitch
is `0x200A - D`; its original-key field already supplies the key code. The
ProPiano set (`D = 413`) and the Mega-DX7 set (`D = 569`) then land near
33.1 kHz and 29.7 kHz, consistent with the model but not independently
verified.

### Policy: SDS first, else base + pitch offset

1. If a sibling `Samples/` directory (or `sds_dir`) exists, use each SDS
   header's `period_ns` and a neutral pitch. This is authoritative.
2. Otherwise store the embedded PCM at `EMBEDDED_BASE_PERIOD_NS` (22675 ns,
   44.1 kHz) and write `0x200A - D` into the keymap. The sound is reproduced
   without decoding a separate rate.
3. An explicit `--period-ns` overrides the base and uses a neutral pitch, for
   a caller who knows the source rate.

Each stored sample records `rate_source` (`sds`, `explicit` or
`embedded-base`) and its keymap `pitch`, so the choice is visible and a later
correction does not need the source file again. No prompt is needed.

**Validation still owed:** one hardware A/B check that an embedded sample
played at 44.1 kHz with `0x200A - D` matches the same sample sent at its SDS
period with a neutral pitch. Until then the base+pitch path is a documented
inference, not a hardware pass.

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
2. **Rate policy**: SDS headers first, else the 44.1 kHz base plus the
   record's pitch offset; `--period-ns` remains the override. Implemented in
   `capture_source`, not a separate `samplerate.py`.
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
- embedded capture stores the base period and the record's pitch; SDS capture
  keeps the header period and a neutral pitch;
- ProPiano Disk1+Disk2 asset capture;
- sample-RAM overflow is refused before MIDI upload;
- Capture is per waveform: a disk with one unreadable waveform still links its
  other voices, and only voices on the bad waveform show `(s!)` with the reason.
- `(s!)` marks bank-3 voices with no linked samples; the reverse switch
  (bit 2 of byte 119) does not change which bank a voice uses.
- `(s)` marker appears for bank-3 voices and not for preset/card voices;
- performance dependency marker counts only resolved voices;
- library backup/restore keeps the record→asset links.
