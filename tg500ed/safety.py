# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Where the TUI keeps automatic safety copies.

The safety copies taken before an arm, import, init, send, store or restore
used to live in the system temporary directory.  ``/tmp`` is cleared on
reboot, which makes the only fallback for an in-memory-only undo log
disappear exactly when the user restarts.  They now go under the project's
``backups/`` tree (gitignored), beside the backups the user makes with ``b``.

``new_safety_dir`` only names and creates the directory; the backup writer
fills it and refuses a non-empty one, as before.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

__all__ = ["SAFETY_BACKUP_ROOT", "new_safety_dir"]

#: Persistent root for automatic safety copies; ``backups/`` is gitignored.
SAFETY_BACKUP_ROOT = Path("backups") / "safety"


def new_safety_dir(prefix: str) -> Path:
    """Create and return a new, empty safety directory under the root."""
    SAFETY_BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=prefix, dir=SAFETY_BACKUP_ROOT))
