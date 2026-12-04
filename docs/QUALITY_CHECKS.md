<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# Development checks

What `make check` runs, what is suppressed, and when each suppression goes.

The rule this file follows: a check that passes today and also passes on a
broken commit is worse than no check. Every suppression below is scoped as
narrowly as it can be and carries a removal condition.

## Running them

```sh
make bootstrap   # install the project and the pinned toolchain
make check       # lint, typecheck, test, audit
make help        # every target
```

`make check` runs, in order and stopping at the first failure:

| Step | Target | Tool |
|---|---|---|
| lint | `lint` | `ruff check` then `ruff format --check` |
| typecheck | `typecheck` | mypy against `quality/mypy-baseline.txt` |
| test | `test` | pytest with coverage, `term-missing` |
| audit | `audit` | pip-audit, vulture, deptry, detect-secrets |

`make audit` is the four `audit-*` targets. pip-audit checks the runtime
dependencies read from `pyproject.toml` and the pinned toolchain in
`requirements-dev.txt`; `vinsynlib` is left out because its `git+ssh` pin
cannot be resolved without a key. vulture runs at confidence 80. deptry
scans the declared dependencies. detect-secrets scans the tracked and
untracked Python sources, the Makefile and the configuration files.

## Ruff suppressions

`line-length = 88`; `tests/*` may use `assert` (`S101`), which is what a test
is for. The project-wide ignores in `pyproject.toml` are:

| Rule | Why |
|---|---|
| `PLR2004` | Protocol offsets, record sizes and function codes are compared as literals on purpose. Naming every `0x29` or `206` hides the wire format being written down. |
| `PLC0415` | Imports inside functions are deliberate: the CLI and the app defer Textual and rtmidi so the offline commands and the tests do not pay for importing them. |
| `S110`, `S112` | Best-effort MIDI teardown: a close that raises during cleanup must not mask the error that got us there. |
| `SIM105` | The explicit `try`/`except` carries a comment at each site; `contextlib.suppress` is not this codebase's idiom. |

`vinsynlib` is declared first-party in ruff's isort settings because it is a
sibling checkout, not a published package; that keeps the family imports in
one block instead of splitting them from the project's own.

## Temporary deptry ignores

deptry's `DEP002` ("declared but unused") is ignored for exactly one name in
`[tool.deptry.per_rule_ignores]`:

| Name | Used by | Remove the ignore when |
|---|---|---|
| `rich` | the Textual TUI | the first real `rich` import lands in a TUI module |


Both dependencies are declared now because they are part of the package's
runtime surface, but their first imports are in later cards. Remove each name
from the list in the same change that adds its import; do not add another name
to the list.

## mypy has a baseline

`quality/mypy-baseline.txt` records one normalized finding per line as
`path: error: message  [code]`, with line numbers dropped so unrelated edits
do not invalidate it. `make typecheck` fails only on a finding not already in
the file; a finding that disappears is ignored, because fixing things should
be easy and only new breakage should be loud. The baseline is currently empty
apart from its header.

```sh
make typecheck            # fail on anything new
make typecheck-baseline   # accept the current output as the new baseline
```

The project is non-strict. New modules are welcome to opt into stricter
settings, but `make check` holds them to the same baseline as the rest.

## vulture needs a whitelist as a path

vulture 2.x has no `--whitelist` flag. `quality/vulture_whitelist.py` is
passed among the scanned paths, which is why the Makefile names it explicitly.
That makes it real Python, so ruff lints it too; each bare name there carries
`# noqa: B018, F821`. The list is empty until a deliberate piece of dead code
needs an exception.

## Hardware is opt-in

`make check` and CI never open a MIDI port. `make hardware-test` refuses to
start unless `TG500ED_HARDWARE=1` is set; `tests/test_hardware.py` is read-only
and covers profile detection, the setup/key records against the reference
backup, the PC-table shape and the measured effect map. Writes stay in the
hardware-card tools, where the backup/gate/read-back/restore contract lives.
The default suite uses `DemoDevice` and fake transports.

The same rule applies to every test in `tests/`: a test that opens a real port
is not a unit test and must not be added to the default suite. `tests/test_app.py`
enforces this for the shell by monkeypatching `vinsynlib.midi.open_output` and
`open_input` to raise.

## Secrets

No baseline is committed yet. `make audit-secrets` scans fresh and fails on any
finding; `make secrets-baseline` creates `.secrets.baseline` on demand, and
reviewing it before committing is part of using it.
