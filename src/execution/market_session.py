from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Callable, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from src.config import settings

IST = ZoneInfo("Asia/Kolkata")


@dataclass
class TradingHolidayCalendar:
    year: int
    holidays: dict[str, str]  # "YYYY-MM-DD" -> holiday name
    provider: str


class MarketSessionStatus(BaseModel):
    status: Literal["open", "pre_open", "post_close", "weekend", "holiday", "unknown"]
    as_of: datetime
    is_open: bool
    trading_day: bool
    reason: str
    next_regular_open: datetime
    holiday_name: str | None = None
    provider: str | None = None


def _parse_session_time(raw: str, *, fallback: str) -> time:
    text = (raw or fallback).strip()
    try:
        hour_text, minute_text = text.split(":", maxsplit=1)
        return time(hour=int(hour_text), minute=int(minute_text), tzinfo=IST)
    except (AttributeError, TypeError, ValueError):
        hour_text, minute_text = fallback.split(":", maxsplit=1)
        return time(hour=int(hour_text), minute=int(minute_text), tzinfo=IST)


def _normalize_nse_holiday_payload(
    payload: dict[str, Any], *, year: int
) -> TradingHolidayCalendar:
    holidays: dict[str, str] = {}
    for entry in payload.get("CM", []):
        parsed = datetime.strptime(entry["tradingDate"], "%d-%b-%Y").date()
        holidays[parsed.isoformat()] = entry["description"]
    return TradingHolidayCalendar(year=year, holidays=holidays, provider="nse-api")


def _parse_google_holiday_markdown(
    text: str, *, year: int
) -> TradingHolidayCalendar:
    holidays: dict[str, str] = {}
    for line in text.strip().splitlines():
        line = line.strip()
        if not line or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.split("|")]
        # split on "|" produces empty strings at edges; filter to real cells
        cells = [c for c in cells if c]
        if len(cells) < 2:
            continue
        date_str, description = cells[0], cells[1]
        if "---" in date_str or date_str.lower() == "date":
            continue
        holidays[date_str] = description
    return TradingHolidayCalendar(year=year, holidays=holidays, provider="google-ai-scraper")


class MarketSessionClock:
    def __init__(
        self,
        *,
        open_time: str | None = None,
        close_time: str | None = None,
        now_provider: Any | None = None,
        holiday_calendar_loader: Callable[[int], TradingHolidayCalendar | None] | None = None,
    ) -> None:
        self.open_time = _parse_session_time(open_time or settings.MARKET_SESSION_OPEN_IST, fallback="09:15")
        self.close_time = _parse_session_time(close_time or settings.MARKET_SESSION_CLOSE_IST, fallback="15:30")
        self.now_provider = now_provider or (lambda: datetime.now(UTC))
        self.holiday_calendar_loader = holiday_calendar_loader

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

    def _next_open_skipping_holidays(
        self, when: datetime, calendar: TradingHolidayCalendar
    ) -> datetime:
        current = when.astimezone(IST)
        candidate_day = current.date() + timedelta(days=1)
        for _ in range(365):
            if candidate_day.weekday() < 5 and candidate_day.isoformat() not in calendar.holidays:
                open_dt = datetime.combine(candidate_day, self.open_time).replace(tzinfo=IST)
                return open_dt.astimezone(UTC)
            candidate_day += timedelta(days=1)
        return self.next_regular_open(when)

    def session_status(self, when: datetime | None = None) -> MarketSessionStatus:
        current = (when or self._now()).astimezone(IST)

        # Weekend
        if current.weekday() >= 5:
            return MarketSessionStatus(
                status="weekend",
                as_of=current,
                is_open=False,
                trading_day=False,
                reason="Market is closed for the weekend.",
                next_regular_open=self.next_regular_open(current),
            )

        # Load holiday calendar
        calendar: TradingHolidayCalendar | None = None
        if self.holiday_calendar_loader is not None:
            calendar = self.holiday_calendar_loader(current.year)
            if calendar is None:
                return MarketSessionStatus(
                    status="unknown",
                    as_of=current,
                    is_open=False,
                    trading_day=True,
                    reason="Trading day status could not be confirmed — holiday calendar unavailable.",
                    next_regular_open=self.next_regular_open(current),
                )

        # Holiday
        if calendar is not None:
            current_date_str = current.date().isoformat()
            if current_date_str in calendar.holidays:
                holiday_name = calendar.holidays[current_date_str]
                return MarketSessionStatus(
                    status="holiday",
                    as_of=current,
                    is_open=False,
                    trading_day=False,
                    reason=f"Market is closed for {holiday_name}.",
                    next_regular_open=self._next_open_skipping_holidays(current, calendar),
                    holiday_name=holiday_name,
                    provider=calendar.provider,
                )

        provider = calendar.provider if calendar is not None else None

        # Time-based status
        open_dt = datetime.combine(current.date(), self.open_time).replace(tzinfo=IST)
        close_dt = datetime.combine(current.date(), self.close_time).replace(tzinfo=IST)

        if open_dt <= current <= close_dt:
            return MarketSessionStatus(
                status="open",
                as_of=current,
                is_open=True,
                trading_day=True,
                reason="Regular trading session is open.",
                next_regular_open=current.astimezone(UTC),
                provider=provider,
            )

        if current < open_dt:
            return MarketSessionStatus(
                status="pre_open",
                as_of=current,
                is_open=False,
                trading_day=True,
                reason="Market opens at 09:15 IST.",
                next_regular_open=open_dt.astimezone(UTC),
                provider=provider,
            )

        # Post close
        next_open = (
            self._next_open_skipping_holidays(current, calendar)
            if calendar is not None
            else self.next_regular_open(current)
        )
        return MarketSessionStatus(
            status="post_close",
            as_of=current,
            is_open=False,
            trading_day=True,
            reason="Market has closed for the day.",
            next_regular_open=next_open,
            provider=provider,
        )
