from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from src.config import settings

IST = ZoneInfo("Asia/Kolkata")


def _parse_session_time(raw: str, *, fallback: str) -> time:
    text = (raw or fallback).strip()
    try:
        hour_text, minute_text = text.split(":", maxsplit=1)
        return time(hour=int(hour_text), minute=int(minute_text), tzinfo=IST)
    except (AttributeError, TypeError, ValueError):
        hour_text, minute_text = fallback.split(":", maxsplit=1)
        return time(hour=int(hour_text), minute=int(minute_text), tzinfo=IST)


class MarketSessionClock:
    def __init__(
        self,
        *,
        open_time: str | None = None,
        close_time: str | None = None,
        now_provider: Any | None = None,
    ) -> None:
        self.open_time = _parse_session_time(open_time or settings.MARKET_SESSION_OPEN_IST, fallback="09:15")
        self.close_time = _parse_session_time(close_time or settings.MARKET_SESSION_CLOSE_IST, fallback="15:30")
        self.now_provider = now_provider or (lambda: datetime.now(UTC))

    def _now(self) -> datetime:
        return self.now_provider()

    def is_trading_day(self, when: datetime | None = None) -> bool:
        current = (when or self._now()).astimezone(IST)
        return current.weekday() < 5

    def session_bounds(self, trade_day: date) -> tuple[datetime, datetime]:
        open_dt = datetime.combine(trade_day, self.open_time).astimezone(UTC)
        close_dt = datetime.combine(trade_day, self.close_time).astimezone(UTC)
        return open_dt, close_dt

    def is_regular_session_open(self, when: datetime | None = None) -> bool:
        current = (when or self._now()).astimezone(IST)
        if not self.is_trading_day(current):
            return False
        current_time = current.timetz().replace(tzinfo=IST)
        return self.open_time <= current_time <= self.close_time

    def next_regular_open(self, when: datetime | None = None) -> datetime:
        current = (when or self._now()).astimezone(IST)
        candidate_day = current.date()
        while True:
            if current.weekday() < 5:
                open_dt_local = datetime.combine(candidate_day, self.open_time)
                open_dt_local = open_dt_local.replace(tzinfo=IST)
                close_dt_local = datetime.combine(candidate_day, self.close_time)
                close_dt_local = close_dt_local.replace(tzinfo=IST)
                if current < open_dt_local:
                    return open_dt_local.astimezone(UTC)
                if open_dt_local <= current <= close_dt_local:
                    return current.astimezone(UTC)
            candidate_day = candidate_day + timedelta(days=1)
            current = datetime.combine(candidate_day, time.min).replace(tzinfo=IST)

    def session_close(self, when: datetime | None = None) -> datetime:
        current = (when or self._now()).astimezone(IST)
        trade_day = current.date()
        if not self.is_trading_day(current):
            trade_day = self.next_regular_open(current).astimezone(IST).date()
        _, close_dt = self.session_bounds(trade_day)
        return close_dt
