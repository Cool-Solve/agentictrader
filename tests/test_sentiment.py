from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.config import settings
from src.journal.sqlite_store import insert_news_brief
from src.signals.sentiment import score


def test_sentiment_score_weights_fixture_briefs(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    now = datetime(2026, 1, 9, 10, 0, tzinfo=UTC)
    briefs = json.loads(Path("tests/fixtures/briefs_hdfcbank.json").read_text())
    for brief in briefs:
        insert_news_brief(brief)

    view = score("HDFCBANK", now=now, window_minutes=60)

    assert view.n_briefs == 4
    assert view.weighted_direction == 0.467867
    assert view.dominant_event_type == "earnings"
    assert view.max_magnitude == 4
    assert view.most_recent_brief_id == "brief-3"
    assert view.score == 0.467867


def test_sentiment_empty_window_returns_neutral(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    now = datetime(2026, 1, 9, 10, 0, tzinfo=UTC)

    view = score("HDFCBANK", now=now, window_minutes=30)

    assert view.n_briefs == 0
    assert view.weighted_direction == 0.0
    assert view.score == 0.0
    assert view.dominant_event_type is None
    assert view.max_magnitude == 0
    assert view.most_recent_brief_id is None
