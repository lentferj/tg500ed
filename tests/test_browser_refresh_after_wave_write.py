# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""A wave-aware library write shows its voices in the browser at once."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from tg500 import dumps
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice


@pytest.mark.asyncio
async def test_wave_write_updates_the_browser_names_and_keeps_the_status() -> None:
    payload = bytearray(206)
    payload[dumps.NAME_SLICE] = dumps.encode_name("FreshVce")
    step = SimpleNamespace(
        data=bytes(payload),
        target=SimpleNamespace(bank="int1-voices", slot=2),
    )
    plan = SimpleNamespace(steps=(step,))
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        view = next(bank for bank in app.banks if bank.key == "int1-voices")
        assert view.slots[2].name != "FreshVce"
        app._set_status("imported 1 record(s) via library wave send; undo available")
        app._refresh_browser_after_wave_write(
            plan, SimpleNamespace(directory="safety")
        )
        await pilot.pause()
        assert view.slots[2].name == "FreshVce"
        assert "via library wave send" in app._status_text
