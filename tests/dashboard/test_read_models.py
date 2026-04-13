from __future__ import annotations

from src.dashboard.queries import load_health, load_portfolio, load_signal_details, load_watchlist
from src.dashboard.state import HeartbeatStatusView, PaperTransactionRowView, SignalSnapshotView, WatchlistRowView


def test_watchlist_rows_and_signal_snapshots_parse(seeded_dashboard_db) -> None:
    watchlist_rows = [WatchlistRowView.model_validate(row) for row in load_watchlist(seeded_dashboard_db)]
    signal_rows = [
        SignalSnapshotView.model_validate(row)
        for row in load_signal_details(seeded_dashboard_db, "RELIANCE")["snapshots"]
    ]

    assert any(row.symbol == "RELIANCE" and row.last_debate_id == "debate-rel-1" for row in watchlist_rows)
    assert signal_rows[0].symbol == "RELIANCE"
    assert signal_rows[0].last_brief_id == "headline-rel-1"


def test_heartbeat_rows_parse_and_preserve_staleness(seeded_dashboard_db) -> None:
    heartbeats = [HeartbeatStatusView.model_validate(row) for row in load_health(seeded_dashboard_db)["heartbeats"]]

    assert any(row.service == "dashboard_refresh" and row.stale for row in heartbeats)
    assert any(row.service == "orchestrator" and not row.stale for row in heartbeats)


def test_paper_transaction_rows_parse_and_preserve_cash_direction(seeded_dashboard_db) -> None:
    transactions = [
        PaperTransactionRowView.model_validate(row) for row in load_portfolio(seeded_dashboard_db)["paper_transactions"]
    ]

    assert any(row.side == "BUY" and row.net_cash_effect < 0 for row in transactions)
    assert any(row.side == "SELL" and row.net_cash_effect > 0 for row in transactions)
