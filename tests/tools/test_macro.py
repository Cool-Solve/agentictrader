from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from src.tools import macro


def test_macro_tools_with_stubbed_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(macro, "_GLOBAL_TICKERS", ["^NSEI", "YM=F"])

    index = pd.date_range("2026-01-01", periods=2, freq="D")
    frame = pd.DataFrame(
        {
            ("Close", "^NSEI"): [24000.0, 24120.0],
            ("Close", "YM=F"): [42000.0, 41800.0],
        },
        index=index,
    )
    monkeypatch.setattr(macro.yf, "download", lambda **kwargs: frame)
    monkeypatch.setattr(macro, "_fetch_zerodha_economic_calendar", lambda days_ahead: [{"event": "CPI", "country": "India"}])

    class FakeFinnhubClient:
        def calendar_economic(self, **kwargs):
            return {"economicCalendar": [{"event": "CPI", "country": "IN"}]}

    monkeypatch.setattr(macro.finnhub, "Client", lambda api_key: FakeFinnhubClient())
    monkeypatch.setattr("nselib.capital_market.event_calendar_for_equity", lambda **kwargs: [{"Symbol": "RELIANCE"}])

    cues = macro.global_cues()
    calendar = macro.economic_calendar(days_ahead=3)
    earnings = macro.earnings_calendar(["RELIANCE", "INFY"])

    assert cues.value["^NSEI"]["change_pct"] == 0.5
    assert cues.value["YM=F"]["change_pct"] == -0.47619
    assert calendar.value["records"][0]["event"] == "CPI"
    assert earnings.value["records"] == [{"Symbol": "RELIANCE"}]


def test_zerodha_economic_calendar_parser_filters_to_india(monkeypatch: pytest.MonkeyPatch) -> None:
    html = """
    <table>
      <tr><th>Date</th><th>Event</th><th>Importance</th><th>Previous</th><th>Actual</th><th>Unit</th></tr>
      <tr><td>Mon, 13 Apr 2026</td></tr>
      <tr><td></td><td>CPI Inflation Remind me</td><td>High</td><td>3.21</td><td>-</td><td>YoY%</td></tr>
      <tr><td></td><td>Goods Imports (China) Remind me</td><td>Medium</td><td>13.81</td><td>-</td><td>YoY%</td></tr>
    </table>
    """

    class FakeResponse:
        text = html

        def raise_for_status(self) -> None:
            return None

    monkeypatch.setattr(macro.httpx, "get", lambda *args, **kwargs: FakeResponse())

    records = macro._fetch_zerodha_economic_calendar(days_ahead=7)

    assert records == [
        {
            "date": "2026-04-13",
            "event": "CPI Inflation",
            "importance": "High",
            "previous": "3.21",
            "actual": "-",
            "unit": "YoY%",
            "country": "India",
        }
    ]


def test_economic_calendar_falls_back_to_google_ai_scraper(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(macro, "_fetch_zerodha_economic_calendar", lambda days_ahead: (_ for _ in ()).throw(RuntimeError("boom")))
    class FakeFinnhubClient:
        def calendar_economic(self, **kwargs):
            raise RuntimeError("403")

    monkeypatch.setattr(macro.finnhub, "Client", lambda api_key: FakeFinnhubClient())
    monkeypatch.setattr(
        macro,
        "search_google_ai_scraper",
        lambda query, mode="pro": {
            "markdown": "| Date | Time | Event | Impact |\n| --- | --- | --- | --- |\n| 2026-04-15 | 10:00 IST | CPI | High |",
            "summary": "India CPI on 2026-04-15",
        },
    )

    result = macro.economic_calendar(days_ahead=3)

    assert result.provider == "google-ai-scraper"
    assert result.value["records"][0]["date"] == "2026-04-15"
