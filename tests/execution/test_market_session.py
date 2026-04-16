from __future__ import annotations

from datetime import UTC, datetime

from src.execution.market_session import (
    MarketSessionClock,
    TradingHolidayCalendar,
    _normalize_nse_holiday_payload,
    _parse_google_holiday_markdown,
)


def test_market_session_marks_nse_holiday_and_skips_to_next_open() -> None:
    when = datetime(2026, 4, 14, 4, 0, tzinfo=UTC)

    clock = MarketSessionClock(
        now_provider=lambda: when,
        holiday_calendar_loader=lambda year: TradingHolidayCalendar(
            year=year,
            holidays={"2026-04-14": "Dr. Baba Saheb Ambedkar Jayanti"} if year == 2026 else {},
            provider="test-calendar",
        ),
    )

    status = clock.session_status(when)

    assert status.status == "holiday"
    assert status.is_open is False
    assert status.holiday_name == "Dr. Baba Saheb Ambedkar Jayanti"
    assert status.next_regular_open == datetime(2026, 4, 15, 3, 45, tzinfo=UTC)


def test_market_session_returns_unknown_when_calendar_is_missing_during_session() -> None:
    when = datetime(2026, 4, 14, 4, 0, tzinfo=UTC)
    clock = MarketSessionClock(now_provider=lambda: when, holiday_calendar_loader=lambda year: None)

    status = clock.session_status(when)

    assert status.status == "unknown"
    assert status.is_open is False
    assert "could not be confirmed" in status.reason


def test_normalize_nse_holiday_payload_extracts_cm_holidays() -> None:
    calendar = _normalize_nse_holiday_payload(
        {
            "CM": [
                {
                    "tradingDate": "14-Apr-2026",
                    "weekDay": "Tuesday",
                    "description": "Dr. Baba Saheb Ambedkar Jayanti",
                }
            ]
        },
        year=2026,
    )

    assert calendar.provider == "nse-api"
    assert calendar.holidays == {"2026-04-14": "Dr. Baba Saheb Ambedkar Jayanti"}


def test_parse_google_holiday_markdown_reads_markdown_table() -> None:
    calendar = _parse_google_holiday_markdown(
        """
        | Date | Description |
        | --- | --- |
        | 2026-04-14 | Dr. Baba Saheb Ambedkar Jayanti |
        | 2026-05-01 | Maharashtra Day |
        """,
        year=2026,
    )

    assert calendar.provider == "google-ai-scraper"
    assert calendar.holidays["2026-04-14"] == "Dr. Baba Saheb Ambedkar Jayanti"
    assert calendar.holidays["2026-05-01"] == "Maharashtra Day"
