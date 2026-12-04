# tg500ed -- development checks.
#
# Everything here runs against .venv, which the README tells you to create
# with --system-site-packages so the system python-rtmidi and textual are
# visible. Every target therefore goes through .venv/bin rather than PATH,
# because the tools are installed there and nowhere else.
#
#   make bootstrap   install the project and the pinned toolchain
#   make lint        ruff check + ruff format --check
#   make format      ruff format (rewrites files; NOT run by check)
#   make typecheck   mypy, against a baseline of pre-existing findings
#   make test        pytest with coverage
#   make audit       pip-audit, vulture, deptry, detect-secrets
#   make check       all of the above, in order, stopping at the first failure
#
# Hardware is orchestrator-only. `make check` never opens a MIDI port, and
# `make hardware-test` refuses to start unless TG500ED_HARDWARE=1.

VENV      := .venv
# Windows venvs put console scripts under Scripts; everything else uses
# bin.  CI runs this Makefile on all three platforms, so the layout must
# not be assumed to be POSIX.  `-m` module invocations below keep working
# even when an exact-version tool is supplied by --system-site-packages.
VENV_BIN  := $(shell if [ -x .venv/Scripts/python.exe ]; then echo .venv/Scripts; else echo .venv/bin; fi)
PYTHON    := $(VENV_BIN)/python
PIP       := $(PYTHON) -m pip
RUFF      := $(PYTHON) -m ruff
MYPY      := $(PYTHON) -m mypy
VULTURE   := $(PYTHON) -m vulture
PIP_AUDIT := $(PYTHON) -m pip_audit
DEPTRY    := $(PYTHON) -m deptry
DETECT    := $(PYTHON) -m detect_secrets
PRE_COMMIT := $(PYTHON) -m pre_commit

# Scanned source. tg500/data is the generated name catalogue and is
# excluded by ruff's extend-exclude and by detect-secrets' own filters.
SRC         := tg500 tg500ed tools tests quality
VULTURE_SRC := tg500 tg500ed tests

# vulture 2.x has no --whitelist flag: a whitelist is supplied by including
# the file among the scanned paths, so it belongs here.
WHITELIST := quality/vulture_whitelist.py

# mypy has no baseline of its own, and both built-in alternatives are worse:
# ignore_errors hides new errors of any kind, and per-module
# disable_error_code cannot tell "always was there" from "new, same code".
# The baseline records one normalized finding per line, without line numbers,
# so unrelated edits do not invalidate it. A finding that is no longer
# reported is simply ignored: only new findings fail the target.
MYPY_BASELINE := quality/mypy-baseline.txt
MYPY_REPORT   := .mypy-report.txt
MYPY_NEW      := .mypy-new.txt

# Tracked files PLUS untracked-but-not-ignored ones. A brand new module is
# untracked until it is committed, and it is exactly that file the pipeline
# must hold to the full rule set -- so `git ls-files` alone would leave the
# one gap that matters. --exclude-standard keeps .venv and the caches out.
PYFILES := $(shell git ls-files --cached --others --exclude-standard '*.py')

.DEFAULT_GOAL := help
.PHONY: help bootstrap lint format typecheck typecheck-baseline \
        test coverage hardware-test audit audit-vulns audit-dead audit-deps \
        audit-secrets secrets-baseline check clean

help:
	@echo 'tg500ed development checks'
	@echo
	@echo '  make bootstrap         install the project and the pinned toolchain'
	@echo '  make lint              ruff check + ruff format --check'
	@echo '  make format            ruff format (rewrites files; NOT run by check)'
	@echo '  make typecheck         mypy, vs quality/mypy-baseline.txt'
	@echo '  make typecheck-baseline  record current mypy findings as accepted'
	@echo '  make test              pytest + coverage (term-missing)'
	@echo '  make coverage          pytest with an explicit term-missing report'
	@echo '  make hardware-test     tests against a real unit (TG500ED_HARDWARE=1 only)'
	@echo '  make audit             pip-audit, vulture, deptry, detect-secrets'
	@echo '  make check             everything above; any failure stops the run'
	@echo '  make clean             remove caches and coverage output'
	@echo
	@echo 'Hardware is opt-in: make hardware-test requires TG500ED_HARDWARE=1.'
	@echo 'See docs/QUALITY_CHECKS.md for what is suppressed and why.'

bootstrap:
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements-dev.txt
	$(PIP) install -e .
	$(PRE_COMMIT) install
	@echo 'toolchain ready.'

# --- linting and formatting --------------------------------------------------

lint:
	$(RUFF) check $(SRC)
	$(RUFF) format --check $(SRC)

format:
	$(RUFF) format $(SRC)

# --- type checking -----------------------------------------------------------
#
# The report is normalized to `path: error: message  [code]` (line numbers
# dropped, backslashes turned into slashes) before the baseline is subtracted,
# so a baseline recorded on Linux still matches on Windows.
typecheck:
	@$(MYPY) --no-error-summary > $(MYPY_REPORT) 2>&1 || true
	@sed -E 's#\\#/#g; s/^([^:]+):[0-9]+: /\1: /' $(MYPY_REPORT) \
	    | grep -F -x -v -f $(MYPY_BASELINE) > $(MYPY_NEW) || true
	@if [ -s $(MYPY_NEW) ]; then \
	    cat $(MYPY_NEW); \
	    echo 'typecheck: new mypy findings (not in $(MYPY_BASELINE))'; \
	    rm -f $(MYPY_REPORT) $(MYPY_NEW); \
	    exit 1; \
	fi
	@rm -f $(MYPY_REPORT) $(MYPY_NEW)
	@echo 'typecheck: clean'

typecheck-baseline:
	@echo '# Pre-existing mypy findings, normalized as: path: error: message [code]' \
	    > $(MYPY_BASELINE)
	@$(MYPY) --no-error-summary 2>&1 \
	    | sed -E 's#\\#/#g; s/^([^:]+):[0-9]+: /\1: /' \
	    | sort -u >> $(MYPY_BASELINE) || true
	@echo 'recorded mypy findings in $(MYPY_BASELINE)'

# --- tests -------------------------------------------------------------------

test:
	$(PYTHON) -m pytest

coverage:
	$(PYTHON) -m pytest --cov-report=term-missing

# Hardware is never part of `check` or CI. The environment variable is a
# deliberate second lock: the orchestrator sets it, a stray `make` does not.
hardware-test:
	@if [ "$$TG500ED_HARDWARE" != "1" ]; then \
	    echo 'hardware-test: refusing to run without TG500ED_HARDWARE=1.'; \
	    echo 'Hardware is orchestrator-only; make check never opens a MIDI port.'; \
	    exit 1; \
	fi
	@if [ ! -f tests/test_hardware.py ]; then \
	    echo 'hardware-test: tests/test_hardware.py does not exist yet (T17/H05).'; \
	    exit 1; \
	fi
	$(PYTHON) -m pytest tests/test_hardware.py --hardware -o addopts='' \
	    -p no:cacheprovider -rs

# --- audit -------------------------------------------------------------------

audit: audit-vulns audit-dead audit-deps audit-secrets

# Audits what this project declares, not whatever happens to be installed in
# the ambient environment. vinsynlib is pinned to a git+ssh URL that pip-audit
# cannot resolve without an SSH key, so it is left out until it is released or
# installed from a wheel; everything else is audited normally.
audit-vulns:
	$(PYTHON) -c "import pathlib, tomllib; \
	    data = tomllib.load(open('pyproject.toml', 'rb')); \
	    pathlib.Path('$(CURDIR)/.audit-runtime-req.txt').write_text(\
	        ''.join(r + chr(10) for r in data['project']['dependencies'] \
	            if not r.lower().startswith('vinsynlib')))"
	@$(PIP_AUDIT) --progress-spinner=off -r $(CURDIR)/.audit-runtime-req.txt; \
	    status=$$?; rm -f $(CURDIR)/.audit-runtime-req.txt; exit $$status
	$(PIP_AUDIT) --progress-spinner=off --no-deps -r requirements-dev.txt

audit-dead:
	$(VULTURE) --min-confidence 80 $(VULTURE_SRC) $(WHITELIST)

audit-deps:
	$(DEPTRY) .

# No baseline is committed yet, so the audit scans the tree fresh and fails
# when anything is found. `make secrets-baseline` creates one on demand; once
# it exists, review it and switch this target to detect_secrets.pre_commit_hook
# (scan --baseline merges findings instead of checking, which would silently
# accept new secrets).
#
# The Makefile is excluded: its own audit-secrets/secrets-baseline recipe
# contains those words, and detect-secrets' keyword heuristic flags them.
# Nothing secret belongs in a Makefile; the source, docs and CI files are
# still scanned.
audit-secrets:
	@$(DETECT) scan --exclude-files '(^|/)Makefile$$' \
	    $(PYFILES) Makefile README.md pyproject.toml \
	    requirements-dev.txt .pre-commit-config.yaml \
	    .github/workflows/checks.yml > .secrets-scan.json
	@status=0; $(PYTHON) -c "import json, sys; \
	    data = json.load(open('.secrets-scan.json')); \
	    found = sum(len(v) for v in data.get('results', {}).values()); \
	    print(f'detect-secrets: {found} finding(s)'); \
	    sys.exit(1 if found else 0)" || status=$$?; \
	    rm -f .secrets-scan.json; exit $$status

# Regenerate .secrets.baseline after reviewing the diff. Review it: this file
# is what tells the next person which strings were considered and dismissed.
secrets-baseline:
	$(DETECT) scan --baseline .secrets.baseline \
	    --exclude-files '^\.venv/' \
	    --exclude-files '^tg500/data/' \
	    --exclude-files '^\.pytest_cache/' \
	    --exclude-files '^\.mypy_cache/' \
	    --exclude-files '^\.ruff_cache/'

# --- everything --------------------------------------------------------------

check:
	@echo '== lint =='      && $(MAKE) --no-print-directory lint
	@echo '== typecheck ==' && $(MAKE) --no-print-directory typecheck
	@echo '== test =='      && $(MAKE) --no-print-directory test
	@echo '== audit =='     && $(MAKE) --no-print-directory audit
	@echo
	@echo 'all checks passed.'

clean:
	rm -rf .coverage .pytest_cache .mypy_cache .ruff_cache htmlcov
	rm -f $(CURDIR)/.audit-runtime-req.txt .secrets-scan.json
	rm -f $(MYPY_REPORT) $(MYPY_NEW)
	find . -name __pycache__ -type d -prune -not -path './.venv/*' -exec rm -rf {} +
