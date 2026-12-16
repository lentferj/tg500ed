# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Modal summary of a finished import.

The import worker builds an :class:`ImportReport` when it ends -- however
it ends -- and the app pushes this screen on top of the browser.  The
screen only renders that report: it opens no MIDI port, touches no device
and imports nothing from the app.  Record names and other caller text are
untrusted, so every line is rendered with markup disabled.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from tg500ed.ui.legend import Legend

__all__ = ["ImportReport", "ImportReportScreen"]

#: Fields of :class:`ImportReport` the screen constructor also accepts as
#: keyword arguments, so ``ImportReportScreen(title=..., written=...)``
#: works as well as ``ImportReportScreen(ImportReport(...))``.
_REPORT_FIELDS = frozenset(
    {
        "title",
        "written",
        "identical",
        "failed",
        "unattempted",
        "in_flight",
        "backup_dir",
        "undo_lines",
        "notes",
        "lines",
    }
)

#: Keyword arguments belonging to :class:`ModalScreen` itself.
_SCREEN_KWARGS = frozenset({"name", "id", "classes"})


def _text_tuple(value: Any) -> tuple[str, ...]:
    """Coerce a report line collection to a tuple of strings."""
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    return tuple(str(item) for item in value)


@dataclass(frozen=True)
class ImportReport:
    """What one import did, in the shape the report screen renders."""

    title: str
    written: int
    identical: int
    failed: int
    unattempted: int
    in_flight: str = ""
    backup_dir: str = ""
    undo_lines: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    lines: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "title", str(self.title))
        for field_name in ("written", "identical", "failed", "unattempted"):
            object.__setattr__(self, field_name, int(getattr(self, field_name)))
        object.__setattr__(self, "in_flight", str(self.in_flight))
        object.__setattr__(self, "backup_dir", str(self.backup_dir))
        for field_name in ("undo_lines", "notes", "lines"):
            object.__setattr__(self, field_name, _text_tuple(getattr(self, field_name)))


def _build_report(
    report: ImportReport | str | None,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> tuple[ImportReport, dict[str, Any]]:
    """Resolve the screen constructor's flexible arguments to a report."""
    fields = {key: value for key, value in kwargs.items() if key in _REPORT_FIELDS}
    screen_kwargs = {
        key: value for key, value in kwargs.items() if key in _SCREEN_KWARGS
    }
    if isinstance(report, ImportReport):
        if fields:
            return replace(report, **fields), screen_kwargs
        return report, screen_kwargs
    if isinstance(report, str):
        fields.setdefault("title", report)
    if args:
        # A second positional is free body text, in the shape of the
        # family's ReportScreen(title, text).
        fields.setdefault("lines", _text_tuple(args[0]))
    fields.setdefault("title", "Import complete")
    for field_name in ("written", "identical", "failed", "unattempted"):
        fields.setdefault(field_name, 0)
    return ImportReport(**fields), screen_kwargs


class ImportReportScreen(ModalScreen[None]):
    """Show the headline counts and detail lines of a finished import.

    ``esc``, ``q`` and ``enter`` close the screen, dismissing ``None``.
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "close", "Close"),
        Binding("q", "close", "Close"),
        Binding("enter", "close", "Close"),
    ]

    CSS = """
    ImportReportScreen { align: center middle; }
    #import-report-dialog {
        width: 84; max-width: 95%; height: 90%; max-height: 92%;
        padding: 1 2; border: thick $accent; background: $surface;
    }
    #import-report-title { height: auto; text-style: bold; }
    #import-report-summary { height: auto; }
    #import-report-in-flight { height: auto; color: $warning; }
    #import-report-backup { height: auto; }
    #import-report-scroll { height: 1fr; }
    .import-report-line { width: 100%; height: auto; }
    """

    def __init__(
        self,
        report: ImportReport | str | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        built, screen_kwargs = _build_report(report, args, kwargs)
        super().__init__(**screen_kwargs)
        self._report = built

    @property
    def report(self) -> ImportReport:
        """The report this screen is showing."""
        return self._report

    @property
    def import_report(self) -> ImportReport:
        """Alias for :attr:`report`."""
        return self._report

    def _headline(self) -> str:
        report = self._report
        return (
            f"written {report.written}, identical {report.identical}, "
            f"failed {report.failed}, unattempted {report.unattempted}"
        )

    def compose(self) -> ComposeResult:
        report = self._report
        with Vertical(id="import-report-dialog"):
            yield Static(report.title, id="import-report-title", markup=False)
            yield Static(self._headline(), id="import-report-summary", markup=False)
            if report.in_flight:
                yield Static(
                    f"slot in flight (may be partly written): {report.in_flight}",
                    id="import-report-in-flight",
                    markup=False,
                )
            if report.backup_dir:
                yield Static(
                    f"backup: {report.backup_dir}",
                    id="import-report-backup",
                    markup=False,
                )
            with VerticalScroll(id="import-report-scroll"):
                for line in (*report.undo_lines, *report.notes, *report.lines):
                    yield Static(line, classes="import-report-line", markup=False)
            yield Legend(("esc close", "q close", "enter close"), cap=10)

    def on_mount(self) -> None:
        try:
            self.query_one("#import-report-scroll", VerticalScroll).focus()
        except Exception:
            pass

    def action_close(self) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        """Alias for :meth:`action_close`."""
        self.action_close()
