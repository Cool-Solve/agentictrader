from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.config import settings
from src.execution.readiness import build_paper_readiness_report
from src.journal.sqlite_store import insert_portfolio_snapshot, insert_trade


def test_build_paper_readiness_report_summarizes_sessions(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))

    snapshots = [
        ("2026-04-08T09:30:00+00:00", 100_000.0, 0.0),
        ("2026-04-09T09:30:00+00:00", 99_000.0, -1_000.0),
        ("2026-04-10T09:30:00+00:00", 101_500.0, 2_500.0),
        ("2026-04-11T09:30:00+00:00", 102_000.0, 500.0),
    ]
    for timestamp, equity, day_pnl in snapshots:
        insert_portfolio_snapshot(
            {
                "timestamp": timestamp,
                "cash": equity,
                "equity": equity,
                "realized_pnl": day_pnl,
                "unrealized_pnl": 0.0,
                "day_pnl": day_pnl,
                "open_positions": 0,
                "gross_exposure": 0.0,
                "net_exposure": 0.0,
                "payload": {"reason": "test"},
            }
        )

    insert_trade(
        {
            "id": "trade-1",
            "symbol": "RELIANCE",
            "side": "BUY",
            "quantity": 1,
            "price": 100.0,
            "brokerage": 20.0,
            "timestamp": "2026-04-10T09:31:00+00:00",
            "mode": "paper",
            "debate_id": "debate-1",
            "payload": {},
        }
    )
    insert_trade(
        {
            "id": "trade-2",
            "symbol": "RELIANCE",
            "side": "SELL",
            "quantity": 1,
            "price": 101.0,
            "brokerage": 20.0,
            "timestamp": "2026-04-11T09:31:00+00:00",
            "mode": "paper",
            "debate_id": "debate-2",
            "payload": {},
        }
    )

    report = build_paper_readiness_report()

    assert report.session_count == 4
    assert report.consecutive_profitable_sessions == 2
    assert report.monthly_pnl_after_costs == 2000.0
    assert report.sharpe is not None
    assert report.max_drawdown > 0
    assert report.sessions[-1].trade_count == 1
