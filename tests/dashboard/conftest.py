from __future__ import annotations

from contextlib import closing

import pytest

from src.config import settings
from src.dashboard.queries import connect
from src.dashboard.seed import seed_dashboard_demo_day


@pytest.fixture
def seeded_dashboard_db(tmp_path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(settings, "CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(settings, "TELEGRAM_OWNER_CHAT_ID", "12345")
    monkeypatch.setattr(settings, "TELEGRAM_CHAT_ID", "12345")
    seed_dashboard_demo_day()
    with closing(connect()) as connection:
        yield connection
