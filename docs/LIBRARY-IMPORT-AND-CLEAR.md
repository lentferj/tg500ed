<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# Library import from directories and archives, and clearing the library

Library ingest (`L` → `I` in the browser, and `tg500cli db-import`) accepts a
single file, a directory tree, or an archive, and imports every importable
record it finds. Files that fail are reported and skipped; the rest of the
import continues. Clearing the library (`C` on the library screen) is the
separate, destructive counterpart described at the end.

## Supported sources

- An explicitly picked plain file (`.syx`, `.G01`, raw records, ... — content
  is detected, whatever its suffix).
- A directory or archive scan, which stages only known import suffixes —
  `.syx`, `.sysex`, `.mid`, `.midi`, `.g01`, `.g02`, `.bin`
  (case-insensitive) — plus files and members detected as archives by suffix
  or magic, whose own members are filtered in turn. Everything else in a scan
  is skipped silently (not scanned, not a failure). A directory is walked
  recursively in sorted order. Symlinked directories are not followed; a
  symlink to a regular file is staged as that file.
- An archive, detected by both leading magic bytes and suffix, including
  archives nested inside other archives or inside a scanned directory:

  | Format | Suffixes |
  | --- | --- |
  | ZIP | `.zip` |
  | tar | `.tar`, `.tar.gz`, `.tgz`, `.tar.xz`, `.txz` |
  | single-file gzip | `.gz` |
  | single-file xz | `.xz` |

  A `.gz`/`.xz` file that decompresses to a tar is treated as a tar. A
  single-file `.gz`/`.xz` yields one member: the archive name with the
  compression suffix stripped (for example `voice.syx.gz` →
  `voice.syx`).

**RAR is recognised but unsupported.** A `.rar` file (by suffix or by its
magic bytes), or a RAR member inside an archive, is reported as unsupported,
is never opened or extracted, and does not stop the rest of the scan. There
is no RAR extraction path; unpack RAR files with another tool first.

Sample support data holds no TG500 records and is quietly skipped during
ingest — scanned, but reported as no issue and not counted as a failure: SDS
dumps under a `Samples/`/`samples/` folder, `sampleNN.syx` files (any number
of digits, any case) wherever they sit, and wave-only `.G01`/`.G02`
containers detected by content (such as a second-disk wave companion). A
corrupt `.G01` or a random `.syx` outside these cases is still reported.

## Archive safety limits

Archives are expanded member by member into a private temporary directory
(removed when staging ends); a member's own path is never trusted. The
defaults in `vinsynlib.staging.ArchiveLimits` are:

| Limit | Default |
| --- | --- |
| Nesting depth (`max_depth`) | 4 archive levels |
| Members per archive (`max_members`) | 2000 |
| Bytes per member (`max_member_bytes`) | 128 MiB |
| Total extracted bytes per top-level archive (`max_total_bytes`) | 512 MiB |
| Compression ratio (`max_ratio`) | 1000.0 |

Budgets apply per top-level archive: nested archives share the outermost
archive's budget, while each archive found in a directory scan starts a
fresh one. Limits are enforced while streaming members out, not only against
header sizes, so a header that understates a member's size cannot grow it
past a limit. Tar archives are read in one bounded, sequential pass — each
header is checked and the decompressed bytes tarfile can pull through are
capped before any member body is extracted — rather than by an unbounded
whole-stream scan. Members that must be skipped are reported as scan issues
while the remaining members still import:

- absolute paths, Windows drive paths, and paths containing `..` that would
  traverse outside the extraction root;
- symlink and hardlink members, and non-regular (special) members;
- encrypted ZIP members (corrupt archives are likewise issues, not crashes);
- members over a size, count, depth, or compression-ratio limit (past the
  depth limit an archive is kept only as a plain, unexpanded candidate).

## Provenance and recapture

Every imported row stores durable provenance in `source_path` — never a
temporary staging path:

- a plain file stores its absolute path;
- a file inside an archive stores an `archive-v1:` string: a JSON list
  holding the absolute path of the outermost archive followed by each member
  name from the outside in (duplicate member names keep their `~n` staged
  suffix in the chain, so the chain round-trips).

Display paths join the chain with `!`, for example
`pack.zip!Disk1/voice.syx` or `outer.zip!inner.zip!Disk1/voice.syx`.

Later sample capture (and any other recapture) re-materialises the member
from that provenance: the whole archive chain is re-extracted into a
private temporary directory, preserving each archive's internal layout, so
siblings such as `Disk1/` beside `Disk2/` and a `Samples/` folder resolve
relative to the member exactly as they did inside the archive. The original
archive must still exist at the recorded path for this to work; recapture
failures are reported as import issues, not raised over the records already
imported. Automatic wave-source discovery does not materialise an archive
just to inspect its members: an archive member counts only when its
innermost name ends `.g01`/`.g02`. A `.syx` archive member is still captured
when ingest hands its provenance directly, but a later reconcile scan will
not auto-discover it as a wave source.

## Importing in the TUI

On the library screen (`L`), `I` opens a file picker that may answer with a
whole folder:

- press `enter` on a file to import that file or archive;
- navigate into directories with `↑↓` and `enter` (`..` walks up);
  `⌫` with an empty filter also walks up, and `home` returns to the
  folder the picker opened in. Press **`ctrl+d`** (**use this folder**)
  to import the picker's current directory, filter or no filter. The
  folder is then imported recursively, and the next `I` opens the
  picker at the imported folder's parent.

Supported file extensions are grouped in the picker's priority order, then
by name within each group. If the starting folder cannot be read, the picker
opens the home folder instead.

After the duplicate-policy question, the import runs on a background worker
behind a progress screen showing `done/total`, a bar, and the current
display path (archive members keep their `!` chain): first `reading n/N` while
every file is read, then `importing n/N` while each one is stored.
Pressing `esc` or `q` requests a cooperative stop: the screen shows “stopping after the current
file …”, no further files are attempted, and rows already inserted stay
inserted. Every file is read before the first one is stored, so a stop while
files are still being read stores nothing. Each file is stored whole or not
at all: a library store failure rolls that file back, is reported once, and
ends the import. Sample capture runs on that worker with a store opened on the
worker thread for a persistent sidecar — the library screen's own store
stays on the UI thread and is never handed to the worker. With an in-memory
(or unavailable) store the worker imports records without capturing, and
the UI thread reconciles and captures once the rows land. The closing
status line reports imported, skipped, scanned, failed and linked counts,
plus the first issue when there is one.

## Duplicates, and records that differ only in their effects

An import checks each record against the library before inserting it. A
record is a *duplicate* when it matches a stored one except for its name,
and — for the library only — except for its **effect settings** (the effect
mode and types, effect parameters and levels, mix/balance, effect LFO and,
for a voice, its effect send level). Such a match is reported as the
`fx-only` tier; an exact match (name aside) is the `full` tier. A change in
any other byte, reserved bytes included, makes a different sound.

The duplicate-policy question maps onto the tiers:

| Policy | exact match (`full`) | effects-only variant (`fx-only`) |
|---|---|---|
| Insert, checking for duplicates (ask per duplicate) | asks | asks, naming the tier |
| Insert without checking | inserts | inserts |
| Skip 100% duplicates | skips | **inserts** |
| Skip all duplicates of the same sound | skips | **skips (refused)** |

`tg500cli db-import` always skips same-sound duplicates, so an effects-only
variant of a stored record is skipped too; `--keep-fx-variants` imports such
variants (an exact copy is still skipped). The Dedupe screen (`D`) groups
effects-only variants with the record they vary.

### Hidden records

A record can be *hidden* instead of erased (`H` in the library, or `H` /
`1` / `2` in the Dedupe screen). Hiding is reversible: the row keeps its id,
source, rating, tags, note and linked samples and only leaves the normal
views; the library's `v` view cycle ends with **hidden records**, where `H`
restores the highlighted row.

Erasing a row that an import can bring straight back achieves little, so an
import honours hidden rows. Before the duplicate policy runs, a record whose
sound matches a hidden row is skipped and counted as `already hidden` in the
summary (it is still part of `skipped`). The comparison ignores only the name:
a record whose effects or any other parameter differ is a different sound and
imports as usual. The same holds for `c` capture in the library window (the closing status names
how many were `already hidden`) and for `tg500cli db-capture`, which refuses a
slot whose sound is hidden. Policy *Insert without checking* ignores hidden
rows, as it ignores every other match. Restoring a row makes its sound an ordinary
duplicate again.

### Similar sounds on import

After the duplicate policy, the library's `I` import asks a second question,
**Similar sounds**:

| Answer | A voice similar to a library voice |
|---|---|
| no similarity check (default) | imports as usual |
| skip sounds similar to library sounds | is not imported; counted in `skipped` as `similar` |
| import similar sounds hidden | is imported as a hidden row; counted as `similar imported hidden` |

Either checking answer then asks for the minimum score, `80` by default. The
score is the one the library's Similar sounds view (`D`, then `s`) shows:
`100 - distance` over the voice parameters, a ranking out of 100 rather than a
probability. The same rules apply: only voices on the same waveform are
compared, a silent voice never matches an audible one, and a pair the exact
duplicate check already recognises is left to the duplicate policy.

Incoming voices are compared with the *active* library voices and with the
voices this import has already added visibly, so near-copies inside one
source are caught too. Existing rows are never changed. A voice on a user-RAM
waveform has no linked samples until it is imported, so its waveform cannot
be verified: it imports as usual, and the summary counts it as `not checked
for similarity`. Both answers are remembered for the next import from the
same library window.

The import planner is unaffected: when it decides which *device* slot
already holds a sound, an edited effect still counts as a different sound,
so a changed record is never written over a slot just because only its
effects differ.

A library written before this tier existed is re-indexed once, the first
time it is opened (a few seconds for several thousand rows); the stored
digests are then marked as current and later opens skip the pass.

## Command line

```sh
tg500cli db-import FILE --db library.db
tg500cli db-import path/to/tree/ --db library.db
tg500cli db-import path/to/tree/ --db library.db --no-recursive
```

`FILE` may be a single file, a directory, or a supported archive. A
directory source is **recursive by default**; `--no-recursive` considers
only its immediate children (archive files among those children are still
expanded, and archives may still nest). Sample capture into the wave-asset
sidecar runs by default; `--no-samples` skips it and creates no sidecar.

Exit codes:

- `0` — the import completed with no issues. Duplicates skipped by the
  duplicate policy are counted in the summary, not treated as failures, so
  re-importing a tree exits `0`.
- `1` — **partial success**: at least one file or archive member failed
  (corrupt, encrypted, unsafe or over-limit member, unsupported RAR, or a
  sample-capture failure). Records already imported stay imported; each
  problem is printed to stderr as `issue: …` or `unsupported: …`.
- `2` — the source path does not exist, or the library cannot be opened.

## Clearing the library (`C`)

Clearing is a library-screen action only; there is no CLI clear command.
Pressing `C` on the library screen starts a three-step confirmation. The
clear service is vinsynlib's `clear_library`: it takes a lock file beside
the library (`fcntl` on POSIX, `msvcrt` on Windows), copies the library,
its asset sidecar and the device manifest into a fresh `library-clear-`
safety directory as an online SQLite snapshot, and verifies the copy before
anything is deleted. The library copy must pass `PRAGMA integrity_check`
and hold the same record count, the sidecar copy the same asset stats, and
the manifest copy the same size and CRC-32; other library writers are held
off until the delete commits. A lock, backup or verification failure
refuses the clear with nothing changed; on success the status line names
the backup directory.

A persistent library whose asset sidecar exists is refused outright when no
asset store is supplied: clearing the records alone would leave
`record_wave_set` links behind for reused record ids to inherit. (With no
sidecar on disk, a records-only clear is allowed.) Once the backup is
verified, assets are cleared before records, so an asset-clear failure
leaves the records and their links untouched; a record-clear failure after
the assets are gone still raises with the verified backup in place.

A completed clear removes, from the two live databases:

- every wave asset in the sidecar: samples, keymaps, sets (including their
  waveforms) and the record↔set links;
- every library record (inactive rows included) and its metadata — ratings,
  tags, notes and the like live on the rows.

It preserves:

- every existing backup, including the verified pre-clear backup;
- the device state (`wave_device_state.json` beside the sidecar), which is
  copied into the backup but never modified in place.

The three confirmation steps are:

1. **Scope.** Names the library path, the record count and the asset counts
   (samples, keymaps, sets, links), and states that records, metadata,
   assets and links will be removed while existing backups and device state
   remain.
2. **Consequence.** States that the operation cannot be undone from this
   library, and that a backup copy is made before anything is removed.
3. **Exact phrase.** Type `CLEAR LIBRARY` exactly (case-sensitive) into the
   text prompt. Any other text — including the lowercase spelling — is
   refused.

Cancelling with `esc` (or any non-affirmative answer) at any step, or
entering the wrong phrase, leaves the records and assets untouched. The
clear is also refused while the screen is busy with another operation.
