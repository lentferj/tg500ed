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

"""The window is ``vinsynlib.ui.ingest.IngestProgressScreen``.

It shows ``verb done/total``, a bar, the current display path and a status
line.  ``esc`` / ``q`` asks the worker to stop after the current file.  The
library screen switches the verb from ``reading`` to ``importing``.
"""

from vinsynlib.ui.ingest import IngestProgressScreen

__all__ = ["LibraryIngestProgressScreen"]

#: The window is the shared vinsynlib ingest progress screen.
LibraryIngestProgressScreen = IngestProgressScreen
