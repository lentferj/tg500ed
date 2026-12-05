# Sibling parity matrix: ensqsqed, nanosyned, tg500ed

Status: **2026-12-05 refresh**, after the tg500ed TUI parity run (A1–A26c) and
the first real-hardware write validation. Supersedes the 2026-12-04 version
(kept in git history); several of its sibling claims were too generous.

Method: fresh read-only surveys of all three repositories — app `BINDINGS`,
screens actually pushed, import/library/safety modules, and CLI command
tables. Feature comparison only; a sibling feature is not automatically
desirable for the TG500.

Legend: **yes** = full user-facing feature; **CLI** = command line only;
**view** = page opens and shows data but cannot change it; **no** = absent.

## 1. Executive summary

`tg500ed` now **matches or exceeds both siblings** on browse/select, the
sysex library, import/export/send/store, and write safety. Every write in the
TUI is gated on a fresh, checksum-clean full backup, goes through
`WriteSession`, is read back and byte-compared, and keeps an undo inverse.
Import, restore and init are batch-undoable. That is **stronger than
ensqsqed**, whose imports explicitly cannot be undone and which takes no
automatic pre-import backup.

The one substantial functional difference left is **editing**. The tg500ed
editor pages cover more record families than either sibling (voice pages,
performance, multi, drum, setup, effects) but they are **viewers**: no
parameter can be changed or stored from the TUI yet. ensqsqed edits Multi and
FX; nanosyned edits mix, effects, global and a live parameter table (plus a
name-only program editor). Effects in tg500ed also shows the measured type
map without values.

Smaller differences: no auto-load-on-cursor toggle (`a` in nanosyned;
deliberate so far), no catalog-vs-live disagreement marker, UI state
(bank/slot/view/filters) is not restored across runs (only the channel is),
no `db-fav` CLI, and no TUI port-scan key/offer.

Real hardware is no longer theoretical: gate arming, store and undo were
driven through the TUI's own handlers against the unit and the touched slot
was restored byte-identically.

## 2. Feature matrix

### 2.1 Connection and shell

| Feature | ensqsqed | nanosyned | tg500ed | tg500ed gap |
|---|---|---|---|---|
| Port sweep | TUI `S` | TUI `S`, first-run offer | CLI `--scan`; `r` reload | **no TUI scan key/offer** |
| Remembered port | yes | yes | yes (`config.toml`, local) | none |
| MIDI channel selection | `[`/`]`/`c` | `[`/`]`/`c` | `[`/`]`/`c`, persisted | none |
| Device number / ID | CLI | CLI, `i` info | CLI `--device-number`, config | none |
| Demo mode | yes | yes | yes | none |
| Live-name cache | yes | yes, marks printed vs live | yes (sidecar); printed names used for search | **disagreement marker missing** |
| Help screen | `?` | `?` | `?` | none |
| Restores UI state (bank/slot/view/filters) | yes | yes | channel only | **missing** |

### 2.2 Browse and select

| Feature | ensqsqed | nanosyned | tg500ed | tg500ed gap |
|---|---|---|---|---|
| Two-pane bank/slot browser | yes | yes, plus `MIXES` pseudo-bank | yes | none (multi is its own bank) |
| Cursor move is silent | yes | yes, optional `a` | yes | none |
| Enter selects on unit | group selector + PC | CC0 + PC (+ mode) | CC0 + CC32 + PC | none |
| Mode select | `M` | `M` | n/a for TG500 | n/a |
| Auto-load on cursor | no (opt-in in import only) | `a`, persisted | no | optional difference |
| Search | fields: names/tags/notes, substring | same, tags exact | fields: printed/live/tags/note (`S`), substring | none |
| Favourites persistence | SQLite | SQLite + content-addressed memory | SQLite (vinsynlib) | none |
| Ratings 0–5 / tags / notes | yes | yes | yes | none |
| Favourite / rating / category filters | yes | rating only | view cycle + rating + category | none |
| Catalog vs live marking | `src` column | `*` marker | no | **missing** |
| Reread names / rebuild catalog | `R` documented but **unbound** | none by design | `r` reload (banks + live names) | none |

### 2.3 Editing

| Feature | ensqsqed | nanosyned | tg500ed | tg500ed gap |
|---|---|---|---|---|
| Voice/program parameters | Multi editor only | name-only editor; live parameter edits (not stored) | all voice pages, **view** | **no editing/save path** |
| Effects | `x`, editable | `x`, editable | `x`, **view** of measured types | **no editing; no values** |
| Multi / mix | `m` (8 tracks) | `e` mix (16 parts) | page, **view** | **no editing** |
| Performance | via multi | n/a | page, **view** | **no editing** |
| Drum | none | none | page, **view** | **no editing** |
| Setup / global | none | `g`, editable | page, **view** | **no editing** |
| Verified parameter table | via editors | `p`, live with read-back, no store | CLI `params`/`set` | TUI table editor missing |
| Init record / bank | none | `N` init bank | `N` init record (voice/drum/perf/multi) | none |
| Write gate | `w` | `w` | `w` | none |
| Undo / undo all | `z` / `Z` | `z` / `Z` | `u` / `U` | none |
| Verified write + read-back | yes | yes | yes | none |
| Bulk protect | n/a | n/a | CLI `protect`; TUI names it on read-back failure | handled |

### 2.4 Files, import and library

| Feature | ensqsqed | nanosyned | tg500ed | tg500ed gap |
|---|---|---|---|---|
| Import whole bank | yes | yes | yes | none |
| Import single/mapped sounds | yes | yes | yes (old→new mapping) | none |
| Import backup / undo | **no auto backup; not undoable** | yes | yes: fresh full backup, read-back, undo | none (tg500ed leads) |
| Restore presets / memory | yes, pre-snapshot | `R` | `R`, two confirmations, safety backup, undo | none |
| Export | backup only | `E` favourites | `e` slot / `E` bank | none |
| Send file / store buffer | yes | yes | `s` / `o` | none |
| Sysex library browse | `L` | `L` | `L` (vinsynlib) | none |
| Library import / capture | yes | yes | yes | none |
| Preview / audition | yes | yes | yes (`l`, plus auto-preview) | none |
| Dedupe report / discard | yes | yes, per-duplicate policy | yes, keep-best/merge/discard | none |
| Library annotations | yes | yes | yes | none |
| `db-fav` CLI | yes | yes | **no** (library `f` works) | **CLI gap** |
| Cancel long import | yes, partial report | yes | not surfaced in TUI | minor |

### 2.5 Other

| Feature | ensqsqed | nanosyned | tg500ed | tg500ed gap |
|---|---|---|---|---|
| Remote / panel switches | `ctrl+o` (ungated) | none | `ctrl+o`, 12 switches, gated | none |
| Copy mix | no | `C` | no | minor; TG500 multi differs |
| Content-addressed preset memory | no | yes (unique) | no | not applicable |
| Machine output (`--render`/`--spec`) | no | no | yes | tg500ed leads |
| Hardware write validation | yes | yes | yes; gate/store/undo driven through the TUI on the unit | none |
| Gated ROM/card/absent targets | yes | yes | yes (TUI + CLI) | none |

## 3. Function matrix

### 3.1 CLI surfaces

| Area | ensqsqed (`sqcli`) | nanosyned (`nanocli`) | tg500ed (`tg500cli`) |
|---|---|---|---|
| Ports/status | `ports`, `status`, `hardware`, `channels` | `ports`, `status`, `current` | `ports`, `status`, `current` |
| Banks/names | `banks`, `list`, `find`, `names` | `banks`, `list`, `find`, `read`, `mixes` | `banks`, `list`, `find`, `names`, `scan` |
| Select | `select` with `--dry-run`, channel | `select` with `--yes` | `select` with `--yes` |
| Read/dump | `presets`, `multi`, `dump` (partial) | `dump program/mix/effects/global/favourites` | `read`/`dump`, `syx` |
| Backup/restore | `backup`, `restore` | `backup save/list/restore` | `backup all/list`, `restore` |
| Import/export | `send`, `db-*`; no generic export | `import`, `send`, `init-bank`, export via `dump` | `import`, `export`, `send`, `store` |
| Sysex library | `db-import/list/fav/rate/tag/note/dedupe/capture/send` | same, plus duplicate policies | `db-import/list/rate/tag/note/dedupe/capture/send`; **no `db-fav`** |
| Stored-record editing | limited | `set`, `params` | `params`, `set`, `multi`, `perf`, `drum`, `setup`, `fx`, `init` |
| Remote / protect | `remote` (TUI); no protect | none | `switch`, `protect status/off/on` |
| Machine output | no | no | `--render`, `--spec` |

`tg500ed`'s CLI remains the broadest for stored-record editing and is the only
one with a bulk-protect control, because the TG500 is the only unit here whose
dumps are protected by a setup switch.

### 3.2 TUI bindings and reachable screens

| Area | ensqsqed | nanosyned | tg500ed |
|---|---|---|---|
| Browser panes | bank/slot, src/PC columns | bank/slot, PC/LSB/MSB columns, MIXES | bank/slot, marker column |
| Enter | select on unit | select on unit (+mode) | select on unit, then editor |
| Channel | `[`/`]`/`c` | `[`/`]`/`c` | `[`/`]`/`c` |
| Search | `/` fields | `/` fields | `/` live filter, `S` fields |
| Favourites | `f`, `v`, `*`, `t`, `n` | `f`, `F`, `*`, `t`, `n` | `f`, `v`/`F`, `*`, `t`, `n` |
| Filters | rating, category | rating | `V` rating, `C` category |
| Editors | `m`, `x` (editable) | `e`, `x`, `g`, `p` (editable) | enter/`x`, six families, **view only** |
| Import | `I` bank/single/restore | `I` whole/append/single | `I` mapped write |
| Library | `L` full | `L` full | `L` full |
| Backup/restore | `b`, CLI | `B`, `R` | `b`, `R` |
| Undo | `z`/`Z` | `z`/`Z` | `u`/`U` |
| Gate | `w` | `w` | `w` |
| Init | none | `N` bank | `N` record |
| Remote | `ctrl+o` | none | `ctrl+o` |
| Export | none (backup) | `E` favourites | `e`/`E` |

### 3.3 Module/function coverage in tg500ed

| Sibling area | Sibling modules | tg500ed equivalent | Status |
|---|---|---|---|
| Browser | `app.py` | `tg500ed/app.py` | real |
| Editors | `multi.py`, `fx.py`, `editor.py`, `screens.py`, `paramsui.py` | `screens/voice_*.py`, `effects.py`, `performance.py`, `multi.py`, `drum.py`, `setup.py` + `EditorScreen` | reachable, **view-only** |
| Import | `import_bank/single/flow/plan.py` | `importer` + `ImportPreviewScreen` + `_import_write` | real, gated, undoable |
| Library | `syxdbui/syxdblib/syxdb.py` | `vinsynlib.ui.library` + `tg500.syxdb` | real |
| Backup/restore | `preset_backup.py`, `backup.py`, `restorebank.py` | `tg500/backup.py` + backup modal + `_do_restore` | real |
| Undo | `vinsynlib/undo.py` | `tg500/undo.py` + `u`/`U` | real |
| Favourites | `favorites.py` | `vinsynlib.favorites` | real |
| Remote | `remote.py` | `screens/remote.py` + `ctrl+o` | real |
| Catalog/live names | `catalog.py`, `livenames.py` | `tg500/catalog.py`, `livenames.py` | present; no disagreement marker |

## 4. Residual gaps (ranked)

### Functional

1. **Gated parameter editing in the editor pages.** The single meaningful
   parity gap. All six record families already load, render and pass a
   gate/session to `EditorScreen`; the missing piece is a cursor, value
   step, and a commit through `WriteSession` (read-back + undo). The CLI
   already writes every one of these records, so the encoding is proven.
   Suggested split: voice pages first, then effects (measured map), then
   performance/multi/drum/setup.
2. **Session UI state.** Restore bank index, slot cursor, view, rating and
   category filters like both siblings (channel is already persisted).
3. **Catalog-vs-live marker.** nanosyned marks a slot whose live name differs
   from the printed catalog name; tg500ed keeps both names (search uses them)
   but draws no marker.

### Convenience

4. **Auto-load toggle.** nanosyned `a`; ensqsqed only inside single import.
   Deliberate omission in tg500ed so browsing never changes the unit; revisit
   as an opt-in, persisted, debounced key.
5. **`db-fav` CLI.** Siblings have it; the library screen can favourite, but
   scripting cannot.
6. **TUI port scan / first-run offer.** ensqsqed and nanosyned offer `S` and a
   first-run prompt; tg500ed has `--scan` and `r` reload only.
7. **Import cancel/progress.** Siblings can stop a long import and report the
   partial result; tg500ed's loop is all-or-refuse per record but has no
   progress screen.
8. **Mix copy.** nanosyned `C`; TG500 multi layouts differ, so this needs a
   decision before it is worth mirroring.

### Docs and polish

9. Editor page rows are not page-scoped in the voice family: cycling pages
   changes the title but every page lists the full 129-row table. Fix while
   doing (1), or filter by page.
10. Effects page has no values column (`values()` returns `[]`); it shows the
    measured effect-type map only. Part of (1).

## 5. Where tg500ed now leads

- **Write safety:** fresh full backup before *every* write, armed
  `SessionGate`, per-record read-back, undo inverse; batch undo for import,
  restore and init. ensqsqed's imports are explicitly not undoable and take no
  automatic backup.
- **Breadth:** six editor families, import mapping, library capture/dedupe,
  remote panel, init, export/send/store — all reachable from the browser.
- **Bulk protect:** only project that detects a protect-on read-back failure,
  names the cause and ships a `protect off/on` control.
- **CLI depth:** stored-record editing for every family plus `--render`/`--spec`.
- **Regression strength:** keymap suite covering every A17–A25 binding, a
  read-only hardware suite, and now a real-hardware gate/store/undo check.

## 6. Bottom line

`tg500ed` is no longer "TUI-early". For the TG500's use cases it is at parity
on browsing, selection, the library, import/export/send/store and safety, and
ahead on verified, undoable writes. The honest remaining headline is that its
editors **display** parameters but cannot change them; both siblings can edit
at least some families. Closing that (plus UI-state restore and the
catalog/live marker) is the next wave, not a rewrite.
