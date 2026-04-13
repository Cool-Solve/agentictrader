from __future__ import annotations

import argparse
import json
import math
import statistics
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.journal.sqlite_store import list_portfolio_snapshots, list_trades

IST = ZoneInfo("Asia/Kolkata")


def _parse_timestamp(raw: str) -> datetime:
    return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))


class PaperSessionSummary(BaseModel):
    trade_day: str
    ending_equity: float
    day_pnl: float
    trade_count: int
    profitable_or_breakeven: bool


class PaperReadinessReport(BaseModel):
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    session_count: int = 0
    consecutive_profitable_sessions: int = 0
    monthly_pnl_after_costs: float = 0.0
    sharpe: float | None = None
    max_drawdown: float = 0.0
    sessions: list[PaperSessionSummary] = Field(default_factory=list)


def _daily_snapshots() -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for row in list_portfolio_snapshots():
        timestamp = _parse_timestamp(row["timestamp"])
        trade_day = timestamp.astimezone(IST).date().isoformat()
        grouped[trade_day] = row
    return [grouped[trade_day] for trade_day in sorted(grouped)]


def _daily_trade_counts() -> dict[str, int]:
    counts: dict[str, int] = {}
    for trade in list_trades():
        if str(trade.get("mode") or "").lower() != "paper":
            continue
        timestamp = _parse_timestamp(str(trade["timestamp"]))
        trade_day = timestamp.astimezone(IST).date().isoformat()
        counts[trade_day] = counts.get(trade_day, 0) + 1
    return counts


def _max_drawdown_from_snapshots(rows: list[dict[str, Any]]) -> float:
    peak = 0.0
    worst = 0.0
    for row in rows:
        equity = float(row.get("equity") or 0.0)
        peak = max(peak, equity)
        if peak <= 0:
            continue
        worst = max(worst, (peak - equity) / peak)
    return round(worst, 6)


def build_paper_readiness_report() -> PaperReadinessReport:
    daily_rows = _daily_snapshots()
    trade_counts = _daily_trade_counts()
    sessions: list[PaperSessionSummary] = []
    for row in daily_rows:
        timestamp = _parse_timestamp(row["timestamp"])
        trade_day = timestamp.astimezone(IST).date().isoformat()
        day_pnl = float(row.get("day_pnl") or 0.0)
        sessions.append(
            PaperSessionSummary(
                trade_day=trade_day,
                ending_equity=float(row.get("equity") or 0.0),
                day_pnl=day_pnl,
                trade_count=trade_counts.get(trade_day, 0),
                profitable_or_breakeven=day_pnl >= 0,
            )
        )

    consecutive = 0
    for session in reversed(sessions):
        if not session.profitable_or_breakeven:
            break
        consecutive += 1

    monthly_pnl = 0.0
    if sessions:
        latest_month = sessions[-1].trade_day[:7]
        monthly_pnl = round(sum(session.day_pnl for session in sessions if session.trade_day.startswith(latest_month)), 6)

    returns: list[float] = []
    previous_equity: float | None = None
    for session in sessions:
        if previous_equity and previous_equity > 0:
            returns.append((session.ending_equity - previous_equity) / previous_equity)
        previous_equity = session.ending_equity

    sharpe: float | None = None
    if len(returns) >= 2:
        deviation = statistics.stdev(returns)
        if deviation > 0:
            sharpe = round((statistics.mean(returns) / deviation) * math.sqrt(252), 6)

    return PaperReadinessReport(
        session_count=len(sessions),
        consecutive_profitable_sessions=consecutive,
        monthly_pnl_after_costs=monthly_pnl,
        sharpe=sharpe,
        max_drawdown=_max_drawdown_from_snapshots(daily_rows),
        sessions=sessions,
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Summarize the paper-mode track record for Phase 08 readiness.")
    return parser.parse_args()


def _main() -> None:
    _parse_args()
    report = build_paper_readiness_report()
    print(json.dumps(report.model_dump(mode="json"), indent=2))


if __name__ == "__main__":
    _main()
