# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""A minimal Textual application for tg500ed."""

from __future__ import annotations

import argparse
from typing import ClassVar

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header, Static


class Tg500edApp(App):
    """The tg500ed terminal application."""

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("q", "quit", "Quit")
    ]

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("tg500ed — target: TG500 / SY85 (unverified)")
        yield Footer()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tg500ed")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--port", default="")
    parser.add_argument("--profile", choices=["tg500", "sy85"], default="tg500")
    parser.parse_args(argv)
    Tg500edApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
