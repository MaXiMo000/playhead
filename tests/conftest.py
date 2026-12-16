"""Every test gets its own recording home, so none writes to the real one."""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def playhead_home(tmp_path, monkeypatch):
    home = tmp_path / "playhead-home"
    monkeypatch.setenv("PLAYHEAD_HOME", str(home))
    monkeypatch.delenv("PLAYHEAD_RECORD_CONTENT", raising=False)
    return home
