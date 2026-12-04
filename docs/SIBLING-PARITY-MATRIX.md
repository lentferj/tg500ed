# Sibling parity matrix: ensqsqed, nanosyned, tg500ed

Status: 2026-12-04. Sources: each project's README, `--help` output, Textual
`BINDINGS`/screens and module tree. This is a feature and function comparison,
not a claim that every sibling feature is desirable for the TG500.

Legend: **yes** = full user-facing feature; **CLI** = command line only;
**module** = a screen/data module exists but is not reachable from the app;
**no** = absent.

## 1. Executive summary

`tg500ed` has a broad **CLI** and a working **browser**, but the TUI is not a
peer of ensqsqed or nanosyned. It has one real screen (the browser) and one
modal (help). The 22 `*Screen` classes under `tg500ed/screens/` are dataclasses
that expose `rows()`/`values()`; only `HelpModal` is pushed by the app. There is
no route from the browser to an editor, import, library, backup, undo or
selection action.

The largest user-visible gaps are:

1. **No program selection from the TUI.** `Enter` on a slot updates the detail
   line; it does not send Bank Select/Program Change. The CLI `select` does.
2. **No MIDI channel control in the TUI.** The CLI has `--channel`; the TUI has
   no picker or remembered channel.
3. **No Import, Export, Send, Store or Sysex-library UI.** All exist as CLI
   commands; none has a reachable TUI screen.
4. **No editor pages.** Voice, effects, performance, multi, drum and setup
   editors exist as CLI commands and as dataclass modules, but `Enter` on a slot
   does not open them.
5. **No working write/undo/backup UI.** `w` is a no-op without a gate; `u` is a
   no-op without a session; the backup/undo screen modules are not pushed.
6. **Favourites are in-memory only.** There is no favourites database, rating,
   tags, notes, view filter or persistence.

## 2. Feature matrix

### 2.1 Connection and shell

| Feature | ensqsqed | nanosyned | tg500ed | tg500ed gap |
|---|---|---|---|---|
| `--scan` port sweep | yes | yes | yes | none |
| Remembered port | yes | yes | yes (`config.toml`, local) | none |
| MIDI channel selection | TUI `[`/`]`/`c`, CLI | TUI `[`/`]`/`c`, CLI | CLI `--channel` only | **TUI picker + persisted channel missing** |
| Device number / ID | CLI/device-channel | CLI/device-id | CLI `--device-number`, config | TUI picker missing |
| Demo mode | yes | yes | yes | none |
| Live-name cache | yes | yes | yes (sidecar) | none |
| Help screen | yes | yes | yes (`?`) | none |

### 2.2 Browse and select

| Feature | ensqsqed | nanosyned | tg500ed | tg500ed gap |
|---|---|---|---|---|
| Two-pane bank/slot browser | yes | yes | yes | none |
| Cursor move is silent | yes | yes | yes | none |
| Enter selects on unit | selector + PC | Bank Select + PC | **detail only** | **send Bank Select/PC missing** |
| Mode select (where applicable) | panel toggle | Mode Select | n/a for TG500 | n/a |
| Auto-load on cursor | no (explicit Enter) | yes (`a`) | no | optional parity gap |
| Search | fields: name/live/tag/note | regex name/tag/note | substring over slot name | **field/regex/filter search missing** |
| Favourites | SQLite DB | SQLite DB | in-memory only | **persistence missing** |
| Rating | 0–5 | 0–5 | no | **missing** |
| Tags / notes | yes | yes | no | **missing** |
| Favourite/rating/category filters | yes | rating filter | no | **missing** |
| Catalog vs live-name marking | yes | yes | names only | disagreement marking missing |
| Rebuild catalog / reread names | `R` / `r`/`S` | `S`/`r` | `r` reload | no explicit catalog rebuild key |

### 2.3 Editing

| Feature | ensqsqed | nanosyned | tg500ed | tg500ed gap |
|---|---|---|---|---|
| Voice/program editor | preset/multi | program editor | CLI `params`/`set`; module only | **not reachable from TUI** |
| Effects editor | `x` | `x` | CLI `fx`/`set-fx`; module only | **not reachable from TUI** |
| Multi editor | `m` (8 tracks) | mix editor | CLI `multi`/`set-multi`; module only | **not reachable from TUI** |
| Performance editor | via presets | n/a | CLI `perf`/`set-perf`; module only | **not reachable from TUI** |
| Drum editor | drum kits | n/a | CLI `drum`/`set-drum`; module only | **not reachable from TUI** |
| Setup/global editor | system/global | global editor | CLI `setup`/`set-setup`; module only | **not reachable from TUI** |
| Parameter table editor | yes | verified rows | CLI `params`/`set` | **TUI table editor missing** |
| Init record / init bank | initialize preset | `N` init bank | CLI `init` | **TUI init missing** |
| Write gate `w` | yes | yes | binding exists, **no-op** | **gate not wired** |
| Undo `z`/`Z` | yes | yes | binding exists, **no-op** | **undo log not wired** |
| Verified write + read-back | yes | yes | CLI yes | TUI write path missing |
| Bulk-protect handling | n/a | n/a | CLI `protect`; tools | TUI missing |

### 2.4 Files, import and library

| Feature | ensqsqed | nanosyned | tg500ed | tg500ed gap |
|---|---|---|---|---|
| Import whole bank | yes | yes | CLI `import --to` | **TUI import screen missing** |
| Import single/mapped sounds | yes | yes | no mapping UI; CLI appends | **mapping/import preview missing** |
| Import restore presets | yes | yes | no | **missing** |
| Export bank/record | partial | yes | CLI `export` | **TUI export missing** |
| Send file to unit | yes | yes | CLI `send` | **TUI send missing** |
| Store edit buffer | yes | yes | CLI `store` | **TUI store missing** |
| Sysex library browse | `L` | `L` | CLI `db-list` | **TUI library screen missing** |
| Library import | yes | yes | CLI `db-import` | **TUI missing** |
| Capture from unit | yes | yes | CLI `db-capture` | **TUI missing** |
| Library preview/audition | yes | yes | CLI `db-send --preview` prints name only | **edit-buffer/audition missing** |
| Dedupe report/discard | yes | yes | CLI `db-dedupe` | **TUI missing** |
| Library favourite/rating/tag/note | yes | yes | CLI rate/tag/note; no `db-fav` | **TUI and db-fav gap** |
| Backup | `b` | `B` | CLI `backup all` | **TUI missing** |
| Restore | CLI/import | `R` | CLI `restore` | **TUI missing** |
| Undo | `z`/`Z` | `z`/`Z` | no CLI, no-op TUI | **missing** |
| Init bank/record | preset init | `N` | CLI `init` | **TUI missing** |

### 2.5 Other

| Feature | ensqsqed | nanosyned | tg500ed | tg500ed gap |
|---|---|---|---|---|
| Remote/panel switches | `ctrl+o` | mode select | CLI `switch` | **TUI remote missing** |
| Render/spec/JSON | limited | limited | CLI `--render`, `--spec` | **TUI machine output n/a** |
| Hardware test suite | yes | yes | yes (read-only) | none |
| Gated writes | yes | yes | CLI yes; TUI no | **TUI gate** |
| ROM/card safety | yes | yes | CLI yes; TUI n/a | TUI not writing |
| Demo safe beside live session | yes | yes | yes | none |

## 3. Function matrix

### 3.1 CLI surfaces

| Area | ensqsqed (`sqcli`) | nanosyned (`nanocli`) | tg500ed (`tg500cli`) |
|---|---|---|---|
| Ports/status | `ports`, `status`, `hardware`, `channels` | `ports`, `status`, `current` | `ports`, `status`, `current` |
| Banks/names | `banks`, `list`, `find`, `names` | `banks`, `list`, `find`, `read`, `mixes` | `banks`, `list`, `find`, `names`, `scan` |
| Select | `select`/`reach` with `--dry-run`, channel | `select` with `--yes` | `select` with `--yes` |
| Read/dump | `presets`, `multi`, `dump` (partial) | `dump program/mix/effects/global/favourites` | `read`/`dump`, `syx` |
| Backup/restore | `backup`, `restore` | `backup save/list/restore` | `backup all/list`, `restore` |
| Import/export | `send`, `db-*`; no generic export | `import`, `send`, `init-bank`, `export` via `dump` | `import`, `export`, `send`, `store` |
| Sysex library | `db-import/list/fav/rate/tag/note/dedupe/capture/send` | same, plus `--discard-*` policies | `db-import/list/rate/tag/note/dedupe/capture/send`; **no `db-fav`** |
| Editors | limited CLI; most TUI | `set`, `params` | `params`, `set`, `multi`, `perf`, `drum`, `setup`, `fx`, `init` |
| Remote/panel | `remote` TUI; CLI? | `mode-select` via TUI/CLI? | `switch`, `protect` |
| Render/spec/JSON | no | no | `--render`, `--spec`, `--json` not yet? |
| Verify command | no | no | **no `verify` command** |

Note: `tg500ed` CLI is already broader than both siblings for **stored-record editing**
(`set`, `set-multi`, `set-perf`, `set-drum`, `set-setup`, `set-fx`, `init`), but
the TUI cannot reach any of it.

### 3.2 TUI bindings and reachable screens

| Area | ensqsqed | nanosyned | tg500ed |
|---|---|---|---|
| Browser panes | bank/slot, columns incl. selector/PC | bank/slot, columns incl. PC/LSB/MSB | bank/slot, name only |
| Enter | select on unit | select on unit | **detail only** |
| Channel | `[`/`]`/`c` | `[`/`]`/`c` | **none** |
| Search | `/` fields | `/` regex | `/` substring |
| Favourites | `f`, `v`, rating/tags/note | `f`, `F`, `*`, `t`, `n` | `f` in-memory |
| Filters | rating/category | rating | none |
| Editors | multi, fx, presets, sound picker | program, effects, global, mix, params | **none reachable** |
| Import | bank/single/restore | bank/append/single/restore | **none** |
| Library | `L` full | `L` full | **none** |
| Backup/restore | `b`, CLI | `B`/`R` | **none** |
| Undo | `z`/`Z` | `z`/`Z` | **no-op** |
| Gate | `w` | `w` | **no-op** |
| Help | `?` | `?` | `?` |
| Remote | `ctrl+o` | mode select | none |
| Demo | yes | yes | yes |

### 3.3 Module/function coverage in tg500ed

| Sibling area | Sibling modules | tg500ed equivalent | Status |
|---|---|---|---|
| Browser | `app.py` | `tg500ed/app.py` | real, works |
| Editors | `multi.py`, `fx.py`, `editor.py`, `screens.py` | `screens/voice_*.py`, `effects.py`, `multi.py`, `performance.py`, `drum.py`, `setup.py` | **dataclasses only** |
| Import | `import_bank.py`, `import_single.py`, `importflow.py`, `importplan.py` | none in TUI; `cli._cmd_import` | CLI only |
| Library | `syxdbui.py`, `syxdblib.py`, `syxdb.py` | `screens/library*.py` dataclasses; `cli._cmd_db_*` | CLI + modules, no UI |
| Backup/restore | `preset_backup.py`, `backup.py`, `restorebank.py` | `screens/backup.py` dataclass; CLI | CLI + module, no UI |
| Undo | `undo` in vinsynlib | none | **missing** |
| Favourites | `favorites.py` | none | **missing** |
| Remote | `remote.py` | none | CLI `switch` only |
| Catalog/live names | `catalog.py`, `livenames.py` | `tg500/catalog.py`, `livenames.py` | present |

## 4. Gap analysis for tg500ed

### P0 — basic browser parity

1. **Program selection.** `Enter` on a slot must send Bank Select (CC0/CC32)
   then Program Change on the current channel, with a dry-run/status line.
   `tg500ed` already has `banks.selection()` and CLI `select`.
2. **MIDI channel.** Add a channel picker (`c`), `[`/`]` step, remember it in
   `config.toml`, and show it in the status/detail line.
3. **Import UI.** Wire the existing `library_import`/`import` modules to real
   Textual screens: file picker, preview, target mapping, gate, backup,
   read-back.
4. **Sysex library UI.** Wire `library`, `library_browser`, `library_import`,
   `library_dedupe`, `library_send`, `library_preview`/`audition` to a real
   `LibraryScreen` with list/search/rate/tag/note/dedupe/capture/send/preview.
5. **Editor entry.** `Enter` on a slot opens the appropriate page(s) for its
   kind: voice common/osc/pitch/LFO/amp/filter/FEG/ctrl, effects, performance,
   multi, drum, setup.
6. **Write path.** Wire `w` to a real `SessionGate`, `u` to the undo log, and
   the editor save path to `WriteSession` with backup/read-back.
7. **Backup/restore UI.** Wire the backup/undo screens; expose `b`/`R`.

### P1 — parity with siblings

8. **Favourites database.** Persist favourites/ratings/tags/notes; add view
   cycles and rating/category filters.
9. **Search.** Regex or field search over printed name, live name, tags and
   notes; keep the simple substring as a fallback.
10. **Auto-load / preview / audition.** Optional cursor-move select; library
    preview loads the edit buffer and can play a short phrase.
11. **Init UI.** Expose `init` for voice/drum/performance/multi.
12. **Remote panel.** Expose `switch` with named buttons and safe EXIT
    behaviour.
13. **Export/send/store UI.** File pickers and target mapping.
14. **Catalog rebuild / live-name refresh keys.**

### P2 — polish

15. `--render`/`--spec`/JSON are CLI-only; document that the TUI is interactive.
16. Add `verify` CLI (currently absent) and a TUI verify action.
17. Add a real `db-fav` CLI command (siblings have it).
18. Keep the new read-only hardware suite and add write tests behind an explicit
    env flag.

## 5. Suggested implementation order

1. Selection + channel (P0.1–2) — smallest, highest user impact.
2. Import and library screens (P0.3–4) — the largest missing sections.
3. Editor entry + write/undo gate (P0.5–7).
4. Favourites/search/filters (P1.8–9).
5. Preview/audition/init/remote (P1.10–12).
6. Export/send/store UI (P1.13) and polish.

## 6. Bottom line

`tg500ed` is **CLI-complete for the implemented v1 surface** but **TUI-early**.
The CLI can import, export, send, store, browse a sysex library, edit stored
records and back up; the TUI exposes almost none of that. The immediate
“surprise” gaps are selection and channel, followed by import and the sysex
library. The 22 screen modules should be treated as unfinished adapters, not as
shipped screens, until they are pushed and tested through the Textual app.
