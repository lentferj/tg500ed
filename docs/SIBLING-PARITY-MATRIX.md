# Sibling parity matrix: ensqsqed, nanosyned, tg500ed

Status: **2026-12-05 refresh**, after the tg500ed TUI parity run (A1–A26c),
the first real-hardware write validation, and the gated-editing wave. Supersedes the 2026-12-04 version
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

`tg500ed` also **edits** now. Every stored-record page (voice, performance,
multi, drum, setup) steps a parameter with `+`/`-` and saves the whole record
with `Enter` through the same armed gate, fresh backup, read-back and undo
path; `r` reverts, `u` undoes. The effects page edits the measured parameters
of the slot's current effect types. That covers more record families than
either sibling: ensqsqed edits Multi and FX; nanosyned edits mix, effects,
global and a live parameter table (plus a name-only program editor).

What remains is nanosyned's `C` mix copy, which has no TG500 equivalent yet
(its layout does not carry over). Session state, the catalog/live marker,
auto-load, `db-fav`, the port scan (including a first-run offer), import
cancellation and manual-scoped voice pages are now present.

Real hardware is no longer theoretical: gate arming, store and undo were
driven through the TUI's own handlers against the unit and the touched slot
was restored byte-identically.

## 2. Feature matrix

### 2.1 Connection and shell

| Feature | ensqsqed | nanosyned | tg500ed | tg500ed gap |
|---|---|---|---|---|
| Port sweep | — | — | `ctrl+s` off-thread | none |
| Read device/preset names | `S` (ROM/card/drums) | `S` (User bank) | `S` preset banks, cached; startup offer | none |
| Remembered port | yes | yes | yes (`config.toml`, local) | none |
| MIDI channel selection | `[`/`]`/`c` | `[`/`]`/`c` | `[`/`]`/`c`, persisted | none |
| Device number / ID | CLI | CLI, `i` info | CLI `--device-number`, config | none |
| Demo mode | yes | yes | yes | none |
| Live-name cache | yes | yes, marks printed vs live | yes (sidecar); printed names from the manual catalog; `≠` marker | none |
| Help screen | `?` | `?` | `?` | none |
| Restores UI state (bank/slot/view/filters) | yes | yes | yes (`config.toml`) | none |

### 2.2 Browse and select

| Feature | ensqsqed | nanosyned | tg500ed | tg500ed gap |
|---|---|---|---|---|
| Two-pane bank/slot browser | yes | yes, plus `MIXES` pseudo-bank | yes | none (multi is its own bank) |
| Cursor move is silent | yes | yes, optional `a` | yes | none |
| Enter selects on unit | group selector + PC | CC0 + PC (+ mode) | CC0 + CC32 + PC | none |
| Mode select | `M` | `M` | n/a for TG500 | n/a |
| Auto-load on cursor | no (opt-in in import only) | `a`, persisted | `a`, persisted, 0.12 s debounce | none |
| Search | fields: names/tags/notes, substring | same, tags exact | fields: printed/live/tags/note (`S`), substring | none |
| Favourites persistence | SQLite | SQLite + content-addressed memory | SQLite (vinsynlib) | none |
| Ratings 0–5 / tags / notes | yes | yes | yes | none |
| Favourite / rating / category filters | yes | rating only | view cycle + rating + category | none |
| Catalog vs live marking | `src` column | `*` marker | `≠` marker, ignoring case/spacing (with `♥` for favourites) | none |
| Preset (ROM) bank listing | catalog file | manual catalog | printed names from the manual catalog, live names read on focus | none |
| Reread names / rebuild catalog | `R` documented but **unbound** | none by design | `r` reload (banks + live names) | none |

### 2.3 Editing

| Feature | ensqsqed | nanosyned | tg500ed | tg500ed gap |
|---|---|---|---|---|
| Voice/program parameters | Multi editor only | name-only editor; live parameter edits (not stored) | **gated edit**, pages scoped per manual page | none |
| Effects | `x`, editable | `x`, editable | `x`, **gated edit** of measured params | none; unmeasured types list/refuse |
| Multi / mix | `m` (8 tracks) | `e` mix (16 parts) | page, **gated edit** | none |
| Performance | via multi | n/a | page, **gated edit** | none |
| Drum | none | none | page, **gated edit** | none |
| Setup / global | none | `g`, editable | page, **gated edit** | none |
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
| Import file chooser | modal folder browser | modal folder browser | modal folder browser (`I`) | none |
| Import mode chooser | whole / append / single | whole / append / single | whole / append / single (`I`) | none |
| Import single/mapped sounds | yes | yes | yes (per-record target map) | none |
| Import progress / cancel | yes | yes | modal meter + ETA, Esc stops after the current record | none |
| Import preflight (BulkPr) | n/a | n/a | red `BulkPr` guard, `p` turns it off in place | none |
| Import backup / undo | **no auto backup; not undoable** | yes | yes: fresh full backup, read-back, undo | none (tg500ed leads) |
| Restore presets / memory | yes, pre-snapshot | `R` | `R`, two confirmations, safety backup, undo | none |
| Export | backup only | `E` favourites | `e` slot / `E` bank | none |
| Send file / store buffer | yes | yes | `s` / `o` | none |
| Sysex library browse | `L` | `L` | `L` (vinsynlib) | none |
| Library import / capture | yes | yes | yes; capture copies the slot's favourite/rating/tags/note | none |
| Preview / audition | yes | yes | yes (`l`, plus auto-preview) | none |
| Dedupe report / discard | yes | yes, per-duplicate policy | yes, keep-best/merge/discard; favourite-aware survivor + `fav` column | none |
| Library annotations | yes | yes | yes; capture carries them into new rows | none |
| `db-fav` CLI | yes | yes | `db-fav ID` (offline toggle) | none |
| Cancel long import | yes, partial report | yes | Esc between records, `n/m` progress | none |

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
| Browser panes | bank/slot, src/PC columns | bank/slot, PC/LSB/MSB columns, MIXES | bank/slot, marker + PC/LSB/MSB columns |
| Enter | select on unit | select on unit (+mode) | select on unit only; `p` opens the editor |
| Channel | `[`/`]`/`c` | `[`/`]`/`c` | `[`/`]`/`c` |
| Search | `/` fields | `/` fields | `/` live filter, `S` fields |
| Favourites | `f`, `v`, `*`, `t`, `n` | `f`, `F`, `*`, `t`, `n` | `f`, `v`/`F`, `*`, `t`, `n` |
| Filters | rating, category | rating | `V` rating, `C` category |
| Editors | `m`, `x` (editable) | `e`, `x`, `g`, `p` (editable) | `e`/`p`, `x`, `g`; six families, **gated edit** (`+`/`-`, enter save) |
| Import | `I` bank/single/restore | `I` whole/append/single | `I` file browser → mapped write |
| Library | `L` full | `L` full | `L` full |
| Backup/restore | `b`, CLI | `B`, `R` | `b`, `R` |
| Undo | `z`/`Z` | `z`/`Z` | `u`/`U` |
| Gate | `w` | `w` | `w` |
| Init | none | `N` bank | `N` record |
| Remote | `ctrl+o` | none | `ctrl+o` |
| Export | none (backup) | `E` favourites | `ctrl+e` slot / `E` bank |

### 3.3 Module/function coverage in tg500ed

| Sibling area | Sibling modules | tg500ed equivalent | Status |
|---|---|---|---|
| Browser | `app.py` | `tg500ed/app.py` | real |
| Editors | `multi.py`, `fx.py`, `editor.py`, `screens.py`, `paramsui.py` | `screens/voice_*.py`, `effects.py`, `performance.py`, `multi.py`, `drum.py`, `setup.py` + `EditorScreen` | reachable, **gated editing** |
| Import | `import_bank/single/flow/plan.py` | `importer` + `ImportPreviewScreen` + `_import_write` | real, gated, undoable |
| Library | `syxdbui/syxdblib/syxdb.py` | `vinsynlib.ui.library` + `vinsynlib.ui.dedupe` + `vinsynlib.staging`/`ingest`/`similarity` (historical 0.7.1 extraction; current floor 0.8.0) + `tg500.syxdb` | real |
| Backup/restore | `preset_backup.py`, `backup.py`, `restorebank.py` | `tg500/backup.py` + backup modal + `_do_restore` | real |
| Undo | `vinsynlib/undo.py` | `tg500/undo.py` + `u`/`U` | real |
| Favourites | `favorites.py` | `vinsynlib.favorites` | real |
| Remote | `remote.py` | `screens/remote.py` + `ctrl+o` | real |
| Catalog/live names | `catalog.py`, `livenames.py` | `tg500/catalog.py`, `livenames.py` | present; no disagreement marker |

Scoped 0.8.0 adoption note (current dependency floor `vinsynlib[ui]>=0.8.0`):
the shared 0.7.1 extraction remains historical fact, and the 0.8.0 floor adopts
shared `vinsynlib.ui.library` / `vinsynlib.ui.dedupe` features for browse/kind
filtering, hidden view/hide/restore, detail, window-local help, backup and
exact/similar dedupe in both windows (library and dedupe). Help stays
window-local and library keys remain distinct from browser keys. TG500
interpretation, assets, MIDI and write safety stay local. The local `C` clear
and `I` folder/archive import UI chains are intentionally retained as C01 and
F01 follow-ups; shared clear/staging/ingest backends do not mean those UI
chains were replaced. This note does not claim C01/F01 completion, publication,
fresh-environment resolution, hardware validation, or a new green full gate.

## 4. Residual gaps (ranked)

### Remaining

1. **Mix copy.** nanosyned `C`; TG500 multi layouts differ, so this needs a
   decision before it is worth mirroring.

### Docs and polish

9. Voice pages are scoped by the printed manual's Voice Edit blocks and cover
   all 129 bindings; the FEG page remains a convenience subset of `filter`.
10. Effects falls back to the measured-type list when the current type is not
    measured (or the map is absent), which is deliberate: no guessing slots.

## 5. Where tg500ed now leads

- **Write safety:** fresh full backup before *every* write, armed
  `SessionGate`, per-record read-back, undo inverse; batch undo for import,
  restore and init. ensqsqed's imports are explicitly not undoable and take no
  automatic backup.
- **Breadth:** six editable editor families (voice, effects, performance,
  multi, drum, setup), import mapping, library capture/dedupe, remote panel,
  init, export/send/store — all reachable from the browser.
- **Convenience:** persisted bank/slot/view/filters, printed-vs-live marker,
  opt-in auto-load, `db-fav`, off-thread port scan, cancellable import with
  progress.
- **Bulk protect:** only project that detects a protect-on read-back failure,
  names the cause and ships a `protect off/on` control.
- **CLI depth:** stored-record editing for every family plus `--render`/`--spec`.
- **Regression strength:** keymap suite covering every A17–A25 binding, a
  read-only hardware suite, and now a real-hardware gate/store/undo check.

## 6. Bottom line

`tg500ed` is no longer "TUI-early". For the TG500's use cases it is at parity
on browsing, selection, the library, import/export/send/store, safety,
editing and the day-to-day conveniences (session state, markers, auto-load,
`db-fav`, scan, cancelling imports), and ahead on verified, undoable writes
and the breadth of editable record families. What remains is a first-run scan
offer, mix copy (if wanted) and the cosmetic voice-page scoping.
