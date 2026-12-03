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

from __future__ import annotations

import pytest

from tg500ed import entry
from tg500ed.cli import main


def test_entry_functions_callable():
    assert callable(entry.app)
    assert callable(entry.cli)


def test_ports_renders_patched_list(monkeypatch, capsys):
    monkeypatch.setattr("tg500ed.cli.list_ports", lambda: (["in1"], ["out1"]))
    code = main(["ports"])
    captured = capsys.readouterr()
    assert code == 0
    assert "in1" in captured.out
    assert "out1" in captured.out


def test_unknown_verb_exits_2(capsys):
    code = main(["frobnicate"])
    assert code == 2
    captured = capsys.readouterr()
    assert "not implemented in this card" in captured.err


def test_version_works(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
