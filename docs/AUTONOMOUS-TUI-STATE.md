# Autonomous TUI parity state

Resumable checklist for `docs/AUTONOMOUS-TUI-PROMPT.md`.
Update after every atomic task.

## Current position

- Phase: complete — all TUI parity tasks A1–A26c done
- Next task: **none**
- Last completed: A26c
- Gate: `make check` green at 1456 collected, 1 skipped (orchestrator re-run at 11adadc)

RUN COMPLETE

Note: A26b was too broad for one 15-minute session; it is split into A26b1
(keymap regression tests) and A26b2 (cheap UX minors + deferred list), then
A26c closes the run with the full gate and review ledger.

## Tasks

| Task | Status | Model | Commit | Notes |
|---|---|---|---|---|
| A1 MIDI channel state and picker | done | opencode-go/beam-contributor | e79ea6c | persisted channel, `[`/`]`/`c`, status |
| A2 Select focused slot on Enter | done | opencode-go/beam-contributor | 7742a61 | Bank Select + PC via `banks.selection` |
| A3 Editor screen stack | done | opencode-go/beam-contributor | 4d91146 | reusable read-only screen; 2 tests |
| A4 Voice common/osc | done | opencode-go/beam-contributor | be5285f | voice_common + voice_osc wired; 4 tests |
| A5 Voice pitch/LFO | done | opencode-go/beam-contributor | 024a597 | pitch/lfo wired; 2 tests |
| A6 Voice amp/filter | done | opencode-go/beam-contributor | 5a7b459 | amp/amp_filter/filter pages; 3 tests |
| A7 Voice FEG/controllers | done | opencode-go/beam-contributor | 2b4d64f | feg/ctrl wired; 2 tests |
| A8 Effects editor | done | opencode-go/beam-contributor | 46b2bab | measured map/refusal; 4 tests |
| A9 Performance editor | done | opencode-go/beam-contributor | d670a59 | common/layer navigation; 4 tests |
| A10 Multi editor | done | opencode-go/beam-contributor | ffc18d7 | common/part navigation; 4 tests |
| A11 Drum editor | done | opencode-go/beam-contributor | 815c7bf | common/key navigation; 4 tests |
| A12 Setup editor | done | opencode-go/beam-contributor | a1154fe | wired setup via `_setup_screen_data`; device.setup data; one record; 2 tests |
| A13 Import file picker/preview | done | opencode-go/beam-contributor | dee05fb | I binding, modal folder browser, preview via importer.read_import; 3 tests |
| A14 Import target mapping/write | done | opencode-go/beam-contributor | 273491f | map source records to bank/slot, gated WriteSession with backup/read-back/undo; 2 tests |
| A15 Library browser | done | opencode-go/beam-contributor | aaeca7e | L opens vinsynlib LibraryScreen; 1 test |
| A16 Library import/capture | done | opencode-go/beam-contributor | 9cf18ec | import_source + capture_source wired; 3 tests |
| A17 Library dedupe | done | not-disclosed | 2385401 | reachable `DedupeModal` (`D`); duplicate groups; keep-best/merge/discard via `SyxLibrary.discard`; `duplicate_groups`/`keep_best`/`merge`/`discard`/`dedupe`; `db-dedupe` parity; shared Legend; no MIDI; 5 tests |
| A18 Library send/preview/audition | done | not-disclosed | 800e80d | LibraryScreen send_handler + previewer + write-gate shim; preview loads edit buffer (mt 127) + verifies + audition; send to stored slot gated + backup + WriteSession read-back + undo; `w` arms SessionGate with full backup; 10 tests |
| A19 Backup/restore UI | done | not-disclosed | 93b66a0 | `b` backup selection via `backup.backup_all` + `BackupModal` manifest; `R` restore via `backup.restore_all` with two `ConfirmScreen`s + armed `w` `SessionGate` + full pre-restore safety backup + read-back + per-record undo inverse; demo/locked sends nothing; help/legend updated; 9 tests |
| A20 Undo and write gate | done | opencode-go/deepseek-v4.1-flash | 5ff73b1 | shared `SessionGate`+`WriteSession`; `u`/`U` via `undo`/`undo_all`; locked/demo no-op; editors/import/restore share gate; 13 tests |
| A21 Favourites DB | done | opencode-go/deepseek-v4.1-flash | 9537f90 | `vinsynlib.favorites` keyed bank+index; `f`, `*`, `t`, `n`; `v`/`F` view cycle; `V` rating filter; demo `:memory:`; `--favorites`; 7 tests |
| A22 Search fields/filters | done | opencode-go/deepseek-v4.1-flash | cf45264 | printed/live name, tags, notes substring; `S` shared `SearchScreen` field toggles; `C` shared `CategoryScreen`; rating/view/category/search combine; hidden bank auto-selects visible; detail shows category/search; 10 tests |
| A23 Init UI | done | opencode-go/deepseek-v4.1-flash | 9de283d | `N` init voice/drum/performance/multi via `tg500.initial`; armed gate + full `pre-init-*` backup + `WriteSession` read-back + undo inverse; setup/ROM/demo refused; 8 tests |
| A24 Remote panel | done | opencode-go/deepseek-v4.1-flash | 6266564 | `ctrl+o` `RemoteScreen`; shared `tg500.messages` table/frames; press+release+EXIT/cancel; armed gate required; demo/no-port/locked no-op; 18 tests |
| A25 Export/send/store UI | done | not-disclosed | 8c9d996 | `e` export slot / `E` export bank (read-only re-emit via `messages.bulk_dump`, no overwrite, nothing written to unit); `s` send file (.syx/.mid/raw) via `importer.read_import`, targets validated known/present/writable/non-ROM; `o` store edit buffer (mt 127) to focused slot, re-targeted; export requires real port + armed `SessionGate`; send/store gated + writes-allowed profile + fresh full `pre-send-`/`pre-store-` `backup_all` + shared `WriteSession` read-back + undo inverse; locked/demo/no-port/ROM/absent/unknown sends nothing; `ExportScreen` + shared legend, no native `Footer`; help updated; 17 tests |
| A26a Review fixes part 1 (safety + UX blockers) | done | not-disclosed | 7b76cc3 | 3 safety majors + modal/select/help/detail fixes; 12 focused tests; `make check` green; hardware offline (ports listed, no ESI/TG500) |
| A26b1 Keymap regression tests | done | not-disclosed | f68bfa38fbe84e111fb84459f9526d96f3c065fa | New `tests/test_app_keymap.py`: one key-driven `pilot.press` test per A17–A25 binding (`L`, `I`, `b`, `R`, `w`, `u`/`U`, `ctrl+o`, `e`/`E`/`s`/`o`, `f`/`*`/`t`/`n`, `v`/`V`, `g`) asserting the key reaches the intended handler with fake devices; no rewrites of existing test files; 21 tests; `make check` green (1445 passed, 1 skipped); note `g` has no binding — verified no-op; `D`→`action_dedupe` (A17) + `N`→`action_init` (A23) also key-tested |
| A26b2 UX minors pass | done | not-disclosed | d3c594a | help/legend wording, editor title/backspace, export hints, detail gate state; shared Legend; `SkipAction` modal key dispatch; `_Slot` identity; status accuracy; focused tests; `make check` green |
| A26c Final gate and close-out | done | orchestrator | 11adadc | Full `make check` green at 1456 collected, 1 skipped (re-verified at `11adadc`); review ledger clean; `RUN COMPLETE` in state; `/tmp/opencode/tui-parity-all-done` created |
| A27 Sysex-db parity fixes | done | opencode-go/deepseek-v4.1-flash-free + orchestrator | uncommitted | library `I` file browser (A13 pattern) with remembered folder/cursor and row provenance; shared screen now built by `tg500ed/syxdbui.py` with `ui_state_path`/`ui_state_settings` (so `a`/`p` persist), `row_note` digest prefixes, and `Tg500CaptureSource`; capture copies favourite/rating/tags/note from the favourites DB so duplicate detection's favourite-aware survivor choice sees them; `DedupeModal` shows a `fav` column; tests `test_file_picker.py`, `test_syxdbui.py`, `test_syxdblib.py`, `test_library_keys.py`; full gate 1649 passed, 1 skipped |
| A28 Wave RAM window | done | orchestrator | uncommitted | `W` opens read-only `SampleRamScreen`: live 64-slot `0040SA` map (Org/Low/High/Pitch/Loop/Vol), one-per-tick SDS probes for frames/rate/bits/seconds, optional `.G01`/SY85WVALL worksheet via the file picker (wave names/From/To, labelled worksheet-only), summary with mapped/SDS/total time/bulk-protect and the `0040WV`/names limitation; no writes, MIDI stays on the UI thread; 8 tests |
| A29 Import preview table | done | orchestrator | uncommitted | import preview no longer inherits the editor's `Parameter/Value` table; dedicated `#import-preview-table` shows `#`, source `bank:slot`, name, kind, target choice and action, with container/count/kinds/banks summary and fmt/mt/mn/bytes detail; `EditorScreen.on_mount` stands down when a subclass owns its layout; tests updated; the one-off preview is superseded in the live flow by A30 |
| A30 Sibling import flow | done | orchestrator | uncommitted | `I` now runs file → source bank → Import chooser (`Whole bank` / `Append to free slots` / `Single / multiple <kind>`, e.g. voices or performances); whole/append feed `Planner.plan_bank`/`plan_append` and the existing confirmation/write path; single/multiple opens `ImportSingleScreen` (`#`, name, target, state; space, typed digits + enter, A/U, w, ctrl+s, l preview, esc); `INIT*` slots count as free for append; non-G01 whole/append plans all records; old one-off preview removed from the flow; import tests updated |
| A31 Import gate retention and alarm styling | done | orchestrator | uncommitted | new `ImportPlanScreen` holds a resolved plan, shows every step and a red `locked` gate line, lets `w` arm the shared gate, and `ctrl+s` refuses in place (red status) instead of dismissing the plan; single-mapping gate refuses red in place; main `#status.refused` is a red alarm bar; tests cover both locked paths and the alarm class |
| A32 Import progress, BulkPr guard and stale-frame reads | done | orchestrator | uncommitted | `ImportProgressScreen` (ProgressBar/ETA, current record, failures, Esc cancels after the record in flight) stays up for the whole write; plan/mapping screens show `BulkPr` in red and `p` turns it off in place; a write refuses when BulkPr is on and reopens the plan instead of losing it; `Bridge` flushes the rtmidi queue and tolerates late/stale frames instead of shifting every read by one; tests for progress, alarm/gate retention, and bridge retry/wrong-record semantics |
| A33 Import folder persistence repair | done | orchestrator | uncommitted | a legacy unquoted `import.folder` is a TOML table, hiding the key and making every settings write refuse; `config.repair_config` flattens tables to quoted dotted keys (with a `.bak`), runs at startup when UI state is persistent, and the import picker now restores the last folder; tests cover repair, no-op and list refusal |
| A34 Import planning popup | done | orchestrator | uncommitted | whole/append and single-map plan resolution now run behind a modal `ImportPlanningScreen` with a spinner and status line, instead of only the main status bar; it dismisses into `ImportPlanScreen` on success or a red status on failure; test holds the snapshot slow and asserts the popup is visible first |
| A35 Gate is idempotent; popups swallow `w`; progress cannot strand | done | orchestrator | uncommitted | arming an already-armed gate now says so instead of taking another full safety backup (and never silently drops the gate); planning/progress modals consume `w` so it cannot fall through mid-flow; `_start_import_plan` preflights BulkPr/gate and reopens the plan instead of opening a doomed progress dialog; the progress popup auto-dismisses when `_import_running` clears and Esc/q always escape; plan/mapping gate hints name the full safety backup; tests for no-second-backup, import-running refusal, and popup escape |
| A36 One status palette: orange attention, red warning | done | orchestrator | uncommitted | `tg500ed/ui/status.py` classifies work-in-progress (connecting, scanning, reading, resolving, importing, probing, taking ...) as `attention` and refusals/failures (refused, locked, offline, BulkPr is on, mismatch ...) as `refused`; the main status line, import planning/progress, plan/mapping and Wave RAM screens share it, with orange `$warning` for attention and `$error` for warnings; unit and screen tests cover both classes |
| A37 Cheap arm, visible BulkPr, verified refresh, fuller legend | done | orchestrator | uncommitted | arming an already-armed gate is instant, re-arming after a disarm reuses the existing backup, and `_fresh_safety` reuses the arm backup while the undo log is unchanged, so the normal `w` then import takes one full dump, not two; the plan screen polls BulkPr at mount and confirm, always shows a red `BulkPr: ON — press p` line (muted `off` otherwise) and refuses `ctrl+s` in place; each import write's read-back name is applied to the browser bank slots with the cursor kept, and the status says `read back and verified; browser refreshed`; the main browser uses a 4-line `BrowserLegend` with the command keys (import, library, dedupe, effects, send, store, wave, init, export, remote, ...); tests cover no-second-dump, fresh-after-writes, BulkPr refusal/turn-off, browser refresh and legend contents |
| A38 Slot column, per-record init backup, `ctrl+n` init bank | done | orchestrator | uncommitted | the browser's first slot column shows the panel-style address (`I1-00`, `P1-04`, `P1-63`, `I1P-00`, `M-00`, `S-00`) using the profile bank's first memory number; `backup.backup_targets`/`backup_target` read only the named records, so `N` writes a one-record `pre-init-` safety copy instead of dumping every bank, and `ctrl+n` confirms and initialises the whole focused bank in a worker with the shared progress meter, a bank-sized `pre-init-bank-` backup, per-record read-back, undo entries, Esc cancel and a browser refresh; tests cover slot ids, no full dump for single init, all 64 performance slots for bank init, `ctrl+n` dispatch and help/KEY-MAP entries |
| A39 Persistent safety copies and a bank-init warning | done | orchestrator | uncommitted | TUI safety copies (arm, import, init, bank init, send, store, restore, library send) moved from `/tmp` to the gitignored `backups/safety/` through `tg500ed/safety.py`, so they survive a reboot; the `ctrl+n` confirmation names the exact bank backup directory and says undo is per record (`z` one, `Z` whole session), that the history is in memory, and to restore the backup with `R` or by importing its `.syx` files; cancelling/failing early removes the empty directory; tests cover the safety root, the confirmation text/path and the cleanup |
| A40 Selective import: two-digit slots and Yamaha nouns | done | orchestrator | uncommitted | the single/multiple import screen, plan, progress and target chooser use two-digit memory numbers (`00`–`62` voices, `63` drums, `64` performances, `00`–`15` multis) instead of `NNN`; `plural_for_kind` in `tg500/terms.py` turns the source kind into `voices`/`performances`/`multis`/`drum kits`/`setups`, so the mode option and screen title say `Single / multiple voices` (or the matching term) rather than `programs`; tests cover the plural helper, the chooser label, the screen title and the two-digit target cell |
| A41 Selective import: empty target marker and truthful overwrite warning | done | orchestrator | uncommitted | an unassigned target cell is `--` (two digits wide) instead of `---`; the planner warning now quotes the record name it read (`Int1 voices 00 holds 'Occupied'; it will be overwritten`) instead of the vague "is not free", and `Destination.name` is the shared reader; after a plan is built, the browser slot names are refreshed from the same destination snapshot before the plan screen opens, so the browser's `Init Vce` and the warning cannot disagree; an INIT-named explicit target is tested to produce no warning |
| A42 Selective import: target-now column and visible post-import refresh | done | orchestrator | uncommitted | the mapping table gains a `target now` column showing the chosen target bank's current name at the source record's same lot (row ordinal fallback, `(empty)` for a blank name); after a write, the read-back names are applied to the bank view and the live-name cache, and the browser switches to the written bank and selects the first written slot when the pane on screen is a different bank, so the result is visible without a full bank re-read |
| A43 Import flow: q/Esc steps back one screen | done | orchestrator | uncommitted | the import choosers use `ImportChoiceScreen`, which binds `q` like `escape`, and each cancel now reopens the previous step instead of dropping to the browser: mapping → target bank → mode → source bank/file picker; the choosers preselect the previous bank/mode, and a cancelled plan reopens the mapping with the same assignments; tests cover mapping→target→mode→file picker, the preserved assignment on plan cancel, and the new `q` binding |
| A44 Settings save keeps dotted keys quoted; the browser no longer sticks on Pre4 | done | orchestrator | uncommitted | `save_ui_state` used `vinsynlib.Settings.update`, which wrote the quoted `"import.folder"` key back unquoted; TOML read that as a table, every later save was refused, and `ui_bank` stayed at its last successful value (Pre4). A local `_update_config`/`_write_config` now uses `_toml_key` for every key, heals one legacy table via `repair_config`, and the tests cover repeated saves and migration. |
| A45 F/v cycle: all → this bank's favourites → this kind's favourites | done | orchestrator | uncommitted | `VIEW_KIND_FAVS` collects the favourites of every present bank with the current bank's kind (all VCE banks, all PERF banks, ...), shown in the slot pane with the `Slot` column naming each bank; row-aware `_slot_bank`/`_row_target` make detail, select, editor, auto-load, favourite/rating/tags/note, export, store and init use the row's bank. `VIEW_NON_FAVS` remains readable for old state but is no longer in the cycle. Tests cover cross-bank aggregation, the dynamic label and the `F` key. |
| A46 Sysex library legend and empty-state hint | done | orchestrator | uncommitted | the shared `LibraryScreen` has the bindings but no legend (the app adds no native Footer) and an empty store only said 'no records'; `Tg500LibraryScreen` adds a full-width `BrowserLegend` (`I import`, `c capture`, `i send`, `l preview`, `a/p auto`, `v view`, `s sort`, `/ search`, `f/*/t/n/V`, `w`, `D`, `E`, `esc/q`), an empty title/detail hint naming import and capture, and keeps the dialog at `1fr` so the legend stays visible; tests cover the legend, the empty hint and `l` reaching preview instead of the app's priority pane switch |
| A47 Library: audible audition, own import folder, targeted send backup | done | orchestrator | uncommitted | the audition held note-on and note-off in the same instant, so `p`/auto-play made no sound; it now holds each note 150 ms with a 20 ms gap and the toggle says it auditions after a verified preview. The library's `I` picker remembers `library.import.folder` instead of moving the main `I` picker's `import.folder` (both persist separately). A library send plans its target slots first and takes a `backup_targets` copy of just those records, not a second whole-unit dump; the legend distinguishes `I file→library` from `i send→unit`. Tests cover the separate folders, the one-record send backup and the library legend. |
| A48 I also imports from the sysex library | done | orchestrator | uncommitted | `I` now opens an import-source chooser (File / Sysex library); the library choice groups rows by `kind` (voices, performances, drum kits, multis; setup excluded), builds the same `ImportSource` with ordinal source numbers and the TG500 profile, and feeds the existing whole/append/single → target-bank → mapping → plan/write flow. The library's `i` send is unchanged; a cancelled mode chooser reopens the library source, not the file picker. Tests cover the source chooser, a library with voices and performances, the kind grouping, the kind-specific mode label and the mapping row. |
| A49 Import source chooser is in the back chain | done | orchestrator | uncommitted | canceling the file picker (`q`/`Esc`) returned straight to the browser instead of the File/Sysex source choice; the picker callback now reopens `Import source`, so the chain is file picker → source choice → browser. Tests cover the `q` path from the file picker to the source chooser and then to the browser. |
| A50 Selective import source rows: F favourite filter | done | orchestrator | uncommitted | `SourceRecord` carries the library row's favourite flag; the mapping table's `F` cycles all → favourites → non-favourites and keeps the map intact, `A` assigns only visible rows, and the source line names the view. File sources carry no favourites and `F` says so. Tests use a library with one favourite and one plain voice row. |
| A51 Library performance/multi dependency report | report only | orchestrator | uncommitted | `docs/IMPORT-DEPENDENCIES.md` records that file sources resolve dependencies within the source, while library sources group by kind and therefore leave performance/multi pointers alone with a warning; plans a provenance index, dependency pull-in, ambiguity and missing-reference rules, an `i` warning, and the tests, without implementing it. |
| A52 Library dependency-aware import | done | orchestrator | uncommitted | library performance/multi imports now build a provenance index from `source_label`/`source_slot`, interpret G01-sourced pointers with the SY85 encoding, pull the referenced rows in as hidden `SourceRecord` dependencies recursively, and let the existing planner allocate/reuse slots, order dependencies and rewrite pointers. Ambiguity is same-source-path then newest; missing references keep the planner warning and add a confirmation before the plan. The flat `i` send warns for G01 pointers and for missing internal references. `docs/IMPORT-DEPENDENCIES.md` is now the implemented contract; tests cover cross-bank G01 pull-in, pointer rewriting, the confirmation and the flat-send warning. |
| A53 Selective import: non-ROM voice count column | done | orchestrator | uncommitted | performance rows in the mapping table show `non-ROM`, the number of active layers addressing an internal (`int…`/`voice…`) or card voice bank; preset `pre…` layers are ROM and are not counted, non-performance rows show `-`. The count comes from `bundle.performance_references` using the row's source profile. Tests cover a performance with one RAM and one ROM layer and a voice row. |
| A54 Selective performance pre-listen | done | orchestrator | uncommitted | the mapping table's `l` now resolves the performance's non-ROM dependencies with the planner, writes them to free or digest-identical target voice slots, rewrites the pointers in memory, loads the performance edit buffer with read-back verification and auditions it, then undoes the temporary voice writes. `L` is the overwrite option: when strict allocation has no free slot it borrows a writable slot (INIT first, then highest), writes, auditions and restores through the session undo log. Both require `w`; the status reports writes restored and slots borrowed. Tests cover strict failure, strict free-slot use and overwrite restore. |
| A55 Sample-RAM import analysis and plan | report only | orchestrator | uncommitted | `docs/SAMPLE-IMPORT-PLAN.md` answers the three cases: record banks are dependency-aware; samples are a separate SDS domain with CLI automation but no TUI/one-transaction import; a whole `.G01` including samples is not automated because WVALL PCM extraction is missing and waveform names/Enable/From/To are panel-only (`0040WV` ignored, no target readback). A single voice names a waveform, not samples; a performance needs a third voice→waveform→sample level. The plan covers inventory/manifest, WVALL→SDS extraction, a sample dependency planner, two-phase execution with sample backup/verification, UI and hardware tests; no code implemented. |

## Model ledger

| Task | Model | Result |
|---|---|---|
| A1 | opencode-go/beam-contributor | done |
| A2 | opencode-go/beam-contributor | done |
| A3 | opencode-go/beam-contributor | done |
| A4 | opencode-go/beam-contributor | done |
| A5 | opencode-go/beam-contributor | done |
| A6 | opencode-go/beam-contributor | done |
| A7 | opencode-go/beam-contributor | done |
| A8 | opencode-go/beam-contributor | done |
| A9 | opencode-go/beam-contributor | done |
| A10 | opencode-go/beam-contributor | done |
| A11 | opencode-go/beam-contributor | done |
| A12 | opencode-go/beam-contributor | done |
| A13 | opencode-go/beam-contributor | done |
| A14 | opencode-go/beam-contributor | done |
| A15 | opencode-go/beam-contributor | done |
| A16 | opencode-go/beam-contributor | done |
| A17 | not-disclosed | done |
| A18 | not-disclosed | done |
| A19 | not-disclosed | done |
| A20 | opencode-go/deepseek-v4.1-flash | done |
| A21 | opencode-go/deepseek-v4.1-flash | done |
| A22 | opencode-go/deepseek-v4.1-flash | done |
| A23 | opencode-go/deepseek-v4.1-flash | done |
| A24 | opencode-go/deepseek-v4.1-flash | done |
| A25 | not-disclosed | done |
| A26a | not-disclosed | done |
| A26b1 | not-disclosed | done |
| A27 | opencode-go/deepseek-v4.1-flash-free + orchestrator | done |
| A28 | orchestrator | done |
| A29 | orchestrator | done |
| A30 | orchestrator | done |
| A31 | orchestrator | done |
| A32 | orchestrator | done |
| A33 | orchestrator | done |
| A34 | orchestrator | done |
| A35 | orchestrator | done |
| A36 | orchestrator | done |
| A37 | orchestrator | done |
| A38 | orchestrator | done |
| A39 | orchestrator | done |
| A40 | orchestrator | done |
| A41 | orchestrator | done |
| A42 | orchestrator | done |
| A43 | orchestrator | done |
| A44 | orchestrator | done |
| A45 | orchestrator | done |
| A46 | orchestrator | done |
| A47 | orchestrator | done |
| A48 | orchestrator | done |
| A49 | orchestrator | done |
| A50 | orchestrator | done |
| A51 | orchestrator | report only |
| A52 | orchestrator | done |
| A53 | orchestrator | done |
| A54 | orchestrator | done |
| A55 | orchestrator | report only |
## Known constraints

- No hardware writes in this run; read-only smoke only.
- Use `run_test()` and fake devices.
- No native Textual `Footer`; use `vinsynlib.ui.hints`.
- Do not commit `config.toml`, live names, backups or generated maps.

## Review ledger

| Finding | Severity | Status | Fix commit |
|---|---|---|---|
| Import write could run against a stale/unarmed gate | high | fixed | 7b76cc3 |
| Out-of-range import slot was clamped, not refused | high | fixed | 7b76cc3 |
| Modal keys leaked to browser pane, cursor and undo | medium | fixed | 7b76cc3 |
| Enter selected in detail but did not send PC or push editor | medium | fixed | 7b76cc3 |
| Help screens could stack | low | fixed | 7b76cc3 |
| Detail pane showed the wrong stored slot | low | fixed | 7b76cc3 |
| Help/KEY-MAP wording mismatches | low | fixed | 7b76cc3 |
| Residual UX minors 4–14 from the A26 UX review | low | deferred | A26b2 |
| Existing app tests call action methods directly instead of keys | low | fixed | f68bfa38fbe84e111fb84459f9526d96f3c065fa |
