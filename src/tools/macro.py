from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import re
from typing import Any
from zoneinfo import ZoneInfo

import finnhub
import httpx
from bs4 import BeautifulSoup
import yfinance as yf

from src.config import settings

from .base import ToolRegistry, ToolResult
from .nse import _as_records, _normalize_symbol
from .web import search_google_ai_scraper


_GLOBAL_TICKERS = ["^NSEI", "YM=F", "NQ=F", "CL=F", "BZ=F", "USDINR=X", "^TNX"]
_DATE_HEADER_RE = re.compile(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*[,\s]")
_ZERODHA_CALENDAR_URL = "https://zerodha.com/markets/calendar/"
IST = ZoneInfo("Asia/Kolkata")


def _parse_markdown_table(markdown: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    lines = [line.strip() for line in markdown.splitlines() if line.strip()]
    for index, line in enumerate(lines):
        if not line.startswith("|"):
            continue
        if index + 1 >= len(lines):
            continue
        separator = lines[index + 1]
        if not separator.startswith("|") or "-" not in separator:
            continue
        headers = [cell.strip() for cell in line.strip("|").split("|")]
        for row_line in lines[index + 2 :]:
            if not row_line.startswith("|"):
                break
            cells = [cell.strip() for cell in row_line.strip("|").split("|")]
            if len(cells) != len(headers):
                continue
            rows.append({header.lower().replace(" ", "_"): cell for header, cell in zip(headers, cells, strict=False)})
        if rows:
            return rows
    return rows


def _strip_emphasis(text: str) -> str:
    return text.replace("**", "").strip()


def _parse_google_calendar_markdown(markdown: str) -> list[dict[str, str]]:
    table_rows = _parse_markdown_table(markdown)
    if table_rows:
        return table_rows

    lines = [_strip_emphasis(line) for line in markdown.splitlines() if line.strip()]
    records: list[dict[str, str]] = []
    current_date: str | None = None
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.lower().startswith("date") or line.lower().startswith("time (ist)") or line.lower().startswith("what to watch"):
            index += 1
            continue
        if _DATE_HEADER_RE.match(line):
            current_date = line
            index += 1
            continue
        if current_date and index + 3 < len(lines):
            time_value = line
            event = lines[index + 1]
            impact = lines[index + 2]
            consensus = lines[index + 3]
            records.append(
                {
                    "date": current_date,
                    "time": time_value,
                    "event": event,
                    "impact": impact,
                    "consensus": consensus,
                }
            )
            index += 4
            continue
        index += 1
    return records


def _clean_event_label(value: str) -> str:
    cleaned = " ".join(value.split())
    cleaned = cleaned.replace("Remind me", "").strip()
    return cleaned


def _split_event_country(value: str) -> tuple[str, str | None]:
    match = re.search(r"\(([^)]+)\)\s*$", value)
    if not match:
        return value, None
    country = match.group(1).strip()
    event = value[: match.start()].strip()
    return event, country


def _fetch_zerodha_economic_calendar(days_ahead: int) -> list[dict[str, str]]:
    response = httpx.get(
        _ZERODHA_CALENDAR_URL,
        timeout=20.0,
        headers={"User-Agent": "agentic-trader/0.1"},
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    table = soup.find("table")
    if table is None:
        raise RuntimeError("Zerodha economic calendar table not found.")

    today = date.today()
    end = today + timedelta(days=days_ahead)
    current_date: date | None = None
    records: list[dict[str, str]] = []
    for row in table.find_all("tr"):
        cells = row.find_all(["th", "td"])
        if not cells:
            continue
        if len(cells) == 1:
            label = cells[0].get_text(" ", strip=True)
            try:
                current_date = datetime.strptime(label, "%a, %d %b %Y").date()
            except ValueError:
                current_date = None
            continue
        if len(cells) < 6 or current_date is None or current_date < today:
            continue
        if current_date > end:
            break

        raw_event = _clean_event_label(cells[1].get_text(" ", strip=True))
        event, country = _split_event_country(raw_event)
        if country and country.lower() not in {"india", "indian"}:
            continue
        records.append(
            {
                "date": current_date.isoformat(),
                "event": event,
                "importance": cells[2].get_text(" ", strip=True),
                "previous": cells[3].get_text(" ", strip=True),
                "actual": cells[4].get_text(" ", strip=True),
                "unit": cells[5].get_text(" ", strip=True),
                "country": country or "India",
            }
        )
    return records


def _parse_calendar_scheduled_at(record: dict[str, Any]) -> datetime | None:
    date_value = str(record.get("date") or "").strip()
    time_value = str(record.get("time") or record.get("time_(ist)") or record.get("time_ist") or "").strip()
    if not date_value or not time_value:
        return None

    formats = (
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %I:%M %p",
        "%Y-%m-%d %I:%M%p",
        "%a, %d %b %Y %H:%M",
        "%a, %d %b %Y %I:%M %p",
        "%d %b %Y %H:%M",
        "%d %b %Y %I:%M %p",
    )
    raw = f"{date_value} {time_value.replace('IST', '').strip()}".strip()
    for fmt in formats:
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=IST)
        except ValueError:
            continue
    return None


def _normalize_calendar_record(record: dict[str, Any]) -> dict[str, Any]:
    normalized = {
        str(key).lower().replace(" ", "_"): value
        for key, value in record.items()
    }
    if "importance" in normalized and "impact" not in normalized:
        normalized["impact"] = normalized["importance"]
    scheduled_at = _parse_calendar_scheduled_at(normalized)
    if scheduled_at is not None:
        normalized["scheduled_at"] = scheduled_at.isoformat()
    return normalized


def global_cues() -> ToolResult:
    frame = yf.download(
        tickers=_GLOBAL_TICKERS,
        period="5d",
        interval="1d",
        auto_adjust=False,
        progress=False,
        threads=False,
    )
    cues: dict[str, dict[str, float]] = {}
    for ticker in _GLOBAL_TICKERS:
        try:
            closes = frame["Close"][ticker].dropna()
        except Exception:
            continue
        if len(closes) < 2:
            continue
        last = float(closes.iloc[-1])
        previous = float(closes.iloc[-2])
        change_pct = round(((last - previous) / previous) * 100 if previous else 0.0, 6)
        cues[ticker] = {"last": last, "previous_close": previous, "change_pct": change_pct}
    return ToolResult(
        name="global_cues",
        value=cues,
        evidence=["Yahoo Finance multi-ticker daily close snapshot"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=60,
        provider="yfinance",
    )


def economic_calendar(days_ahead: int = 7) -> ToolResult:
    start = date.today()
    end = start + timedelta(days=days_ahead)
    provider = "zerodha"
    try:
        records = _fetch_zerodha_economic_calendar(days_ahead)
    except Exception:
        if settings.FINNHUB_API_KEY:
            try:
                client = finnhub.Client(api_key=settings.FINNHUB_API_KEY)
                payload = client.calendar_economic(_from=start.isoformat(), to=end.isoformat())
                records = _as_records(payload.get("economicCalendar", payload))
                records = [record for record in records if str(record.get("country") or "IN").upper() in {"IN", "INDIA"}]
                provider = "finnhub"
            except Exception:
                try:
                    google_payload = search_google_ai_scraper(
                        f"For India, list scheduled economic calendar events in the next {days_ahead} days. "
                        "Return a markdown table with columns Date | Time | Event | Impact | Consensus if available.",
                        mode="pro",
                    )
                    records = _parse_google_calendar_markdown(str(google_payload.get("markdown") or ""))
                    if not records and str(google_payload.get("summary") or "").strip():
                        records = [{"summary": str(google_payload["summary"]).strip()}]
                    provider = "google-ai-scraper"
                except Exception:
                    records = []
                    provider = "economic-calendar-unavailable"
        else:
            try:
                google_payload = search_google_ai_scraper(
                    f"For India, list scheduled economic calendar events in the next {days_ahead} days. "
                    "Return a markdown table with columns Date | Time | Event | Impact | Consensus if available.",
                    mode="pro",
                )
                records = _parse_google_calendar_markdown(str(google_payload.get("markdown") or ""))
                if not records and str(google_payload.get("summary") or "").strip():
                    records = [{"summary": str(google_payload["summary"]).strip()}]
                provider = "google-ai-scraper"
            except Exception:
                records = []
                provider = "economic-calendar-unavailable"
    normalized_records = [_normalize_calendar_record(record) for record in records if isinstance(record, dict)]
    return ToolResult(
        name="economic_calendar",
        value={"records": normalized_records},
        evidence=[f"Economic calendar window {start.isoformat()}..{end.isoformat()} via {provider}"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=3600,
        provider=provider,
    )


def earnings_calendar(watchlist: list[str]) -> ToolResult:
    from nselib.capital_market import event_calendar_for_equity

    start = date.today()
    end = start + timedelta(days=30)
    records = _as_records(
        event_calendar_for_equity(
            from_date=start.strftime("%d-%m-%Y"),
            to_date=end.strftime("%d-%m-%Y"),
        )
    )
    normalized_watchlist = {_normalize_symbol(symbol) for symbol in watchlist}
    filtered = [
        row for row in records if _normalize_symbol(str(row.get("Symbol") or row.get("symbol") or "")) in normalized_watchlist
    ]
    return ToolResult(
        name="earnings_calendar",
        value={"records": filtered},
        evidence=[f"NSE earnings/event calendar for watchlist through {end.isoformat()}"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=3600,
        provider="nselib",
    )


def register_tools(registry: ToolRegistry) -> None:
    registry.register("global_cues", global_cues, {"macro"})
    registry.register("economic_calendar", economic_calendar, {"macro"})
    registry.register("earnings_calendar", earnings_calendar, {"macro"})
