# Family key map: ensqsqed, nanosyned, tg500ed

Status: 2026-12-05, after aligning tg500ed with the siblings' shared keys.
Sources: each app's `BINDINGS` at runtime, plus the shared vinsynlib library
screen. The goal is muscle memory: a function that exists in more than one
tool uses the same key, with local aliases where a sibling already taught a
different key.

Legend: **same** = identical key in all tools that have the function;
**alias** = tg500ed accepts more than one key; **local** = only one tool has
the function, so the key is free.

## 1. Shared keys (the family contract)

| Function | ensqsqed | nanosyned | tg500ed |
|---|---|---|---|
| Move / pane | arrows, j/k, tab | arrows, j/k, tab | arrows, j/k, tab, h/l |
| Select on the unit | enter (row) | enter (row) | enter |
| MIDI channel -/+ | `[` / `]` | `[` / `]` | `[` / `]` |
| Channel picker | `c` | `c` | `c` |
| Favourite | `f` | `f` | `f` |
| Favourite view | `v` | `F` | `v` and `F` |
| Rating 0-5 | `*` | `*` | `*` |
| Tags / note | `t` / `n` | `t` / `n` | `t` / `n` |
| Rating filter | `V` | `V` | `V` |
| Search | `/` | `/` | `/` |
| Scan device names | `S` (ROM/card/drums) | `S` (User bank) | `S` (preset banks; second press stops) |
| Read names / reload | `r` | `r` | `r` |
| Write gate | `w` | `w` | `w` |
| Undo / undo all | `z` / `Z` | `z` / `Z` | `z` / `Z` (and `u` / `U`) |
| Import | `I` | `I` | `I` |
| Library | `L` | `L` | `L` |
| Backup | `b` | `B` | `b` (and `B`) |
| Restore | (via import) | `R` | `R` |
| Init | — | `N` | `N` |
| Effects editor | `x` | `x` | `x` |
| Device info | `i` | `i` | `i` |
| Remote panel | `ctrl+o` | — | `ctrl+o` |
| Help / quit | `?` / `q` | `?` / `q` | `?` / `q` |

Inside the shared vinsynlib library screen all three use the same keys
(`I` import, `c` capture, `D` dedupe, `i` send, `l` preview, `a` auto-preview,
`p` auto-play, `E` erase, `f`/`*`/`t`/`n`, `/`, `V`, `v`, `s` sort, `w` gate).

## 2. Editor entry

The three instruments have different editor sets, but the entry keys now
agree where the function exists:

| Editor | ensqsqed | nanosyned | tg500ed |
|---|---|---|---|
| Open the focused slot's editor | `p` (preset list), `m` (multi), `x` (fx) | `e` (program), `g` (global), `x` (effects), `p` (parameters) | `e` or `p` (page stack), `x` (effects map), `g` (setup) |
| Multi / mix | `m` | `e` (Mix mode) | `p` on the multi bank |
| Global / setup | — | `g` | `g` |

Inside the editor, `n` renames the record, matching the siblings' rename
actions. `e` and `p` both open the editor in tg500ed so users of either sibling
hit a familiar key. Export moved off `e` to `ctrl+e` because `e` is the editor key in
nanosyned; `E` still exports the bank (nanosyned's `E` is a bulk export).

## 3. Intentional differences

| Function | Key | Why |
|---|---|---|
| Mode select | `M` in ensqsqed/nanosyned | The TG500 has no Program/Mix mode switch, so `M` stays free. |
| Copy mix | `C` in nanosyned | `C` is the category filter in ensqsqed and tg500ed; the TG500 multi is one record, so mix copy is not mirrored (open task). |
| Export slot | `ctrl+e` | Keeps `e` = editor (nanosyned) and `E` = bank export. |
| Port sweep | `ctrl+s` (local) | The siblings use `S` for scanning names; tg500ed moved its port sweep off the family key. |
| Search fields | `ctrl+f` | The siblings' search dialogs carry their fields inline; tg500ed adds a field picker without taking `S` (scan) or `/` (search). |
| Send file / store | `s` / `o` | The siblings send from the library screen (`i`); the TG500 browser has direct file send and edit-buffer store. |
| Auto-load | `a` | nanosyned has it; ensqsqed does not. tg500ed matches nanosyned. |
| Categories | `C` | ensqsqed has the same filter; nanosyned only filters by rating. |

## 4. Alias policy

Aliases are accepted but not advertised on the main legend:

| Function | Primary (family) | Alias |
|---|---|---|
| Undo / undo all | `z` / `Z` | `u` / `U` |
| Backup | `b` | `B` |
| Scan | `S` | `ctrl+s` |
| Editor | `e` | `p` |

Aliases exist so an existing tg500ed user's fingers keep working; the primary
key is always the family one, and tests pin both.
