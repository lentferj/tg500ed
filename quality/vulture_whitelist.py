# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under
# the terms of the GNU General Public License as published by the Free
# Software Foundation, either version 2 of the License, or (at your option)
# any later version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.
#
# You should have received a copy of the GNU General Public License along
# with this program. If not, see <https://www.gnu.org/licenses/>.

"""Vulture whitelist: names referenced here count as used.

vulture 2.x has no --whitelist flag; a whitelist is supplied by passing this
file among the scanned paths, which is what the Makefile does. That means the
file has to stay valid Python that ruff is also willing to lint, so each bare
name gets a ``# noqa: B018, F821`` marker -- a bare expression is otherwise
both a useless expression and an undefined name.

The project starts with no accepted dead code, so this file holds no names
yet. When a finding is deliberate, add the bare name here instead of deleting
the code::

    name  # noqa: B018, F821
"""
