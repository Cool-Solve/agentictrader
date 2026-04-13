from __future__ import annotations

from pathlib import Path

import pytest

from src.config import settings
from src.data.rss_poller import RSSPoller
from src.journal.sqlite_store import count_rows


def test_rss_poller_parses_fixtures_and_dedupes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    poller = RSSPoller()
    moneycontrol = Path("tests/fixtures/rss_moneycontrol.xml").read_text()
    livemint = Path("tests/fixtures/rss_livemint.xml").read_text()

    first_batch = poller.store_headlines(poller.parse_feed_text(moneycontrol, "moneycontrol"))
    first_batch += poller.store_headlines(poller.parse_feed_text(livemint, "livemint"))
    second_batch = poller.store_headlines(poller.parse_feed_text(moneycontrol, "moneycontrol"))
    second_batch += poller.store_headlines(poller.parse_feed_text(livemint, "livemint"))

    assert first_batch == 10
    assert second_batch == 0
    assert count_rows("news_raw") == 10

