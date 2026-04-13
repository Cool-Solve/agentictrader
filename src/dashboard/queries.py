from __future__ import annotations

import json
import math
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from src.config import settings
from src.dashboard.state import (
    DebateSummaryView,
    HeartbeatStatusView,
    KpiCard,
    NewsSourceStatusView,
    PaperTransactionRowView,
    SignalSnapshotView,
    ToolMetricView,
    WatchlistRowView,
    parse_datetime,
)
from src.journal.sqlite_store import (
    MONITOR_PLAN_TERMINAL_STATUSES,
    PENDING_ACTION_TERMINAL_STATUSES,
    count_debates_for_day,
    init_db,
    table_exists as store_table_exists,
)

IST = ZoneInfo("Asia/Kolkata")
CONFIGURED_NEWS_SOURCES = ("moneycontrol", "livemint", "economictimes", "businessline", "marketaux")
NEWS_SOURCE_SERVICE_PREFIX = "news_source:"
_OVERVIEW_HEARTBEAT_SERVICES = (
    "orchestrator",
    "news_poller",
    "deep_pass_worker",
    "dashboard_refresh",
)


def connect() -> sqlite3.Connection:
    init_db()
    # FastAPI can enter the request dependency and execute the route handler on
    # different worker threads, so the request-scoped connection must allow
    # cross-thread use.
    connection = sqlite3.connect(settings.trades_db_path, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("ATTACH DATABASE ? AS news_db", (str(settings.news_db_path),))
    return connection


def _table_exists(connection: sqlite3.Connection, table: str, *, schema: str = "main") -> bool:
    row = connection.execute(
        f"SELECT name FROM {schema}.sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    return row is not None


def _json_loads(value: Any) -> Any:
    if value in {None, ""}:
        return None
    if isinstance(value, (dict, list)):
        return value
    return json.loads(value)


def _row_payload(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return _json_loads(row["payload"])


def _fetchone_payload(connection: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    row = connection.execute(query, params).fetchone()
    return _row_payload(row)


def _fetchall_payloads(connection: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    rows = connection.execute(query, params).fetchall()
    return [_json_loads(row["payload"]) for row in rows]


def _pending_action_from_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "origin_key": row["origin_key"],
        "symbol": row["symbol"],
        "action_mode": row["action_mode"],
        "status": row["status"],
        "trigger_kind": row["trigger_kind"],
        "headline_id": row["headline_id"],
        "debate_id": row["debate_id"],
        "trade_id": row["trade_id"],
        "next_check_at": row["next_check_at"],
        "attempt_count": row["attempt_count"],
        "last_error": row["last_error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "resolved_at": row["resolved_at"],
        "payload": _json_loads(row["payload"]) or {},
    }


def _latest_pending_action(
    connection: sqlite3.Connection,
    *,
    symbol: str | None = None,
    headline_id: str | None = None,
    debate_id: str | None = None,
    unresolved_only: bool = False,
) -> dict[str, Any] | None:
    query = ["SELECT * FROM pending_actions WHERE 1=1"]
    params: list[Any] = []
    if symbol is not None:
        query.append("AND symbol = ?")
        params.append(symbol.upper())
    if headline_id is not None:
        query.append("AND headline_id = ?")
        params.append(headline_id)
    if debate_id is not None:
        query.append("AND debate_id = ?")
        params.append(debate_id)
    if unresolved_only:
        placeholders = ", ".join("?" for _ in PENDING_ACTION_TERMINAL_STATUSES)
        query.append(f"AND status NOT IN ({placeholders})")
        params.extend(sorted(PENDING_ACTION_TERMINAL_STATUSES))
    query.append("ORDER BY updated_at DESC LIMIT 1")
    row = connection.execute(" ".join(query), params).fetchone()
    return _pending_action_from_row(row)


def _select_pending_actions(
    connection: sqlite3.Connection,
    *,
    symbol: str | None = None,
    headline_id: str | None = None,
    debate_id: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    query = ["SELECT * FROM pending_actions WHERE 1=1"]
    params: list[Any] = []
    if symbol is not None:
        query.append("AND symbol = ?")
        params.append(symbol.upper())
    if headline_id is not None:
        query.append("AND headline_id = ?")
        params.append(headline_id)
    if debate_id is not None:
        query.append("AND debate_id = ?")
        params.append(debate_id)
    query.append("ORDER BY updated_at DESC")
    query.append("LIMIT ?")
    params.append(limit)
    rows = connection.execute(" ".join(query), params).fetchall()
    return [_pending_action_from_row(row) for row in rows if row is not None]


def _monitor_plan_from_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "symbol": row["symbol"],
        "objective": row["objective"],
        "status": row["status"],
        "trigger_kind": row["trigger_kind"],
        "headline_id": row["headline_id"],
        "source_debate_id": row["source_debate_id"],
        "follow_up_debate_id": row["follow_up_debate_id"],
        "base_cadence_seconds": row["base_cadence_seconds"],
        "started_at": row["started_at"],
        "expires_at": row["expires_at"],
        "next_check_at": row["next_check_at"],
        "last_polled_at": row["last_polled_at"],
        "triggered_at": row["triggered_at"],
        "reason": row["reason"],
        "payload": _json_loads(row["payload"]) or {},
    }


def _latest_monitor_plan(
    connection: sqlite3.Connection,
    *,
    symbol: str | None = None,
    headline_id: str | None = None,
    debate_id: str | None = None,
    active_only: bool = False,
) -> dict[str, Any] | None:
    query = ["SELECT * FROM monitor_plans WHERE 1=1"]
    params: list[Any] = []
    if symbol is not None:
        query.append("AND symbol = ?")
        params.append(symbol.upper())
    if headline_id is not None:
        query.append("AND headline_id = ?")
        params.append(headline_id)
    if debate_id is not None:
        query.append("AND (source_debate_id = ? OR follow_up_debate_id = ?)")
        params.extend([debate_id, debate_id])
    if active_only:
        query.append("AND status IN ('active', 'paused')")
    query.append("ORDER BY started_at DESC LIMIT 1")
    row = connection.execute(" ".join(query), params).fetchone()
    return _monitor_plan_from_row(row)


def _select_monitor_plans(
    connection: sqlite3.Connection,
    *,
    symbol: str | None = None,
    headline_id: str | None = None,
    debate_id: str | None = None,
    unresolved_only: bool = False,
    limit: int = 20,
) -> list[dict[str, Any]]:
    query = ["SELECT * FROM monitor_plans WHERE 1=1"]
    params: list[Any] = []
    if symbol is not None:
        query.append("AND symbol = ?")
        params.append(symbol.upper())
    if headline_id is not None:
        query.append("AND headline_id = ?")
        params.append(headline_id)
    if debate_id is not None:
        query.append("AND (source_debate_id = ? OR follow_up_debate_id = ?)")
        params.extend([debate_id, debate_id])
    if unresolved_only:
        placeholders = ", ".join("?" for _ in MONITOR_PLAN_TERMINAL_STATUSES)
        query.append(f"AND status NOT IN ({placeholders})")
        params.extend(sorted(MONITOR_PLAN_TERMINAL_STATUSES))
    query.append("ORDER BY started_at DESC")
    query.append("LIMIT ?")
    params.append(limit)
    rows = connection.execute(" ".join(query), params).fetchall()
    return [_monitor_plan_from_row(row) for row in rows if row is not None]


def _news_source_service_name(source: str) -> str:
    return f"{NEWS_SOURCE_SERVICE_PREFIX}{source}"


def _news_source_kind(source: str) -> str:
    return "api" if source == "marketaux" else "rss"


def _news_source_interval_seconds(source: str) -> int:
    if source == "marketaux":
        return settings.MARKETAUX_POLL_INTERVAL_SECONDS
    return settings.NEWS_POLL_INTERVAL_SECONDS


def _load_heartbeat_statuses(connection: sqlite3.Connection, current_time: datetime) -> list[dict[str, Any]]:
    heartbeats: list[dict[str, Any]] = []
    if not store_table_exists("service_heartbeats"):
        return heartbeats

    rows = connection.execute("SELECT * FROM service_heartbeats ORDER BY service ASC").fetchall()
    for row in rows:
        payload = _json_loads(row["payload"])
        last_seen = parse_datetime(row["last_seen_at"]) or current_time
        fresh_for_seconds = int(payload.get("fresh_for_seconds", 180))
        stale = (current_time - last_seen).total_seconds() > fresh_for_seconds
        heartbeats.append(
            HeartbeatStatusView(
                service=row["service"],
                status=row["status"],
                last_seen_at=last_seen,
                stale=stale,
                fresh_for_seconds=fresh_for_seconds,
                payload=payload,
            ).model_dump(mode="json")
        )
    return heartbeats


def _missing_heartbeat(service: str, *, current_time: datetime) -> dict[str, Any]:
    return HeartbeatStatusView(
        service=service,
        status="missing",
        last_seen_at=current_time,
        stale=True,
        fresh_for_seconds=0,
        payload={},
    ).model_dump(mode="json")


def _overview_heartbeats(heartbeats: list[dict[str, Any]], *, current_time: datetime) -> list[dict[str, Any]]:
    by_service = {heartbeat["service"]: heartbeat for heartbeat in heartbeats}
    return [
        by_service.get(service) or _missing_heartbeat(service, current_time=current_time)
        for service in _OVERVIEW_HEARTBEAT_SERVICES
    ]


def _latest_portfolio_snapshot(connection: sqlite3.Connection) -> dict[str, Any]:
    if _table_exists(connection, "portfolio_snapshots"):
        row = connection.execute("SELECT * FROM portfolio_snapshots ORDER BY timestamp DESC LIMIT 1").fetchone()
        if row is not None:
            return {
                "timestamp": row["timestamp"],
                "cash": row["cash"],
                "equity": row["equity"],
                "realized_pnl": row["realized_pnl"],
                "unrealized_pnl": row["unrealized_pnl"],
                "day_pnl": row["day_pnl"],
                "open_positions": row["open_positions"],
                "gross_exposure": row["gross_exposure"],
                "net_exposure": row["net_exposure"],
                "payload": _json_loads(row["payload"]),
            }

    positions = _fetchall_payloads(connection, "SELECT payload FROM positions ORDER BY symbol ASC")
    last_trade = _fetchone_payload(connection, "SELECT payload FROM trades ORDER BY timestamp DESC LIMIT 1") or {}
    cash = float(last_trade.get("cash_after", 0.0))
    equity = cash + sum(float(position.get("last_price") or position.get("average_price") or 0.0) * float(position.get("quantity") or 0) for position in positions)
    start_of_day = float(last_trade.get("portfolio_start_of_day_equity", equity))
    unrealized = round(sum(float(position.get("unrealized_pnl", 0.0)) for position in positions), 6)
    return {
        "timestamp": last_trade.get("timestamp"),
        "cash": cash,
        "equity": equity,
        "realized_pnl": round(equity - start_of_day - unrealized, 6),
        "unrealized_pnl": unrealized,
        "day_pnl": round(equity - start_of_day, 6),
        "open_positions": len(positions),
        "gross_exposure": round(sum(abs(float(position.get("last_price") or position.get("average_price") or 0.0) * float(position.get("quantity") or 0)) for position in positions), 6),
        "net_exposure": round(sum(float(position.get("last_price") or position.get("average_price") or 0.0) * float(position.get("quantity") or 0) for position in positions), 6),
        "payload": {"positions": positions, "halted_reason": last_trade.get("halted_reason")},
    }


def _starting_portfolio_snapshot(connection: sqlite3.Connection) -> dict[str, Any]:
    if _table_exists(connection, "portfolio_snapshots"):
        row = connection.execute("SELECT * FROM portfolio_snapshots ORDER BY timestamp ASC LIMIT 1").fetchone()
        if row is not None:
            return {
                "timestamp": row["timestamp"],
                "cash": row["cash"],
                "equity": row["equity"],
                "realized_pnl": row["realized_pnl"],
                "unrealized_pnl": row["unrealized_pnl"],
                "day_pnl": row["day_pnl"],
                "open_positions": row["open_positions"],
                "gross_exposure": row["gross_exposure"],
                "net_exposure": row["net_exposure"],
                "payload": _json_loads(row["payload"]),
            }

    first_trade = _fetchone_payload(connection, "SELECT payload FROM trades ORDER BY timestamp ASC LIMIT 1") or {}
    starting_equity = float(first_trade.get("portfolio_start_of_day_equity") or 0.0)
    return {
        "timestamp": first_trade.get("timestamp"),
        "cash": starting_equity,
        "equity": starting_equity,
        "realized_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "day_pnl": 0.0,
        "open_positions": 0,
        "gross_exposure": 0.0,
        "net_exposure": 0.0,
        "payload": {},
    }


def load_portfolio_summary(connection: sqlite3.Connection) -> dict[str, Any]:
    starting = _starting_portfolio_snapshot(connection)
    current = _latest_portfolio_snapshot(connection)

    starting_equity = float(starting.get("equity") or 0.0)
    current_equity = float(current.get("equity") or 0.0)
    cash_balance = float(current.get("cash") or 0.0)
    invested_amount = float(current.get("gross_exposure") or 0.0)
    total_pnl = round(current_equity - starting_equity, 6)
    total_return_pct = round((total_pnl / starting_equity) * 100, 2) if starting_equity else 0.0
    day_pnl = float(current.get("day_pnl") or 0.0)
    realized_pnl = float(current.get("realized_pnl") or 0.0)
    unrealized_pnl = float(current.get("unrealized_pnl") or 0.0)
    open_positions = int(current.get("open_positions") or 0)

    cards = [
        KpiCard(label="Started With", value=f"Rs {starting_equity:.2f}", subtitle="Initial tracked capital"),
        KpiCard(label="Current Balance", value=f"Rs {cash_balance:.2f}", subtitle="Available cash"),
        KpiCard(label="Invested", value=f"Rs {invested_amount:.2f}", subtitle=f"{open_positions} open positions"),
        KpiCard(label="Current Equity", value=f"Rs {current_equity:.2f}", subtitle=f"{total_return_pct:.2f}% vs start"),
        KpiCard(label="Total P&L", value=f"Rs {total_pnl:.2f}", subtitle=f"Realized Rs {realized_pnl:.2f}"),
        KpiCard(label="Day P&L", value=f"Rs {day_pnl:.2f}", subtitle=f"Unrealized Rs {unrealized_pnl:.2f}"),
    ]
    return {
        "started_with": starting_equity,
        "current_balance": cash_balance,
        "invested": invested_amount,
        "current_equity": current_equity,
        "total_pnl": total_pnl,
        "total_return_pct": total_return_pct,
        "day_pnl": day_pnl,
        "realized_pnl": realized_pnl,
        "unrealized_pnl": unrealized_pnl,
        "open_positions": open_positions,
        "started_at": starting.get("timestamp"),
        "updated_at": current.get("timestamp"),
        "cards": [card.model_dump(mode="json") for card in cards],
    }


def _latest_system_event(connection: sqlite3.Connection, *, symbol: str | None = None) -> dict[str, Any] | None:
    query = "SELECT * FROM system_events"
    params: tuple[Any, ...] = ()
    if symbol is not None:
        query += " WHERE symbol = ?"
        params = (symbol.upper(),)
    query += " ORDER BY created_at DESC LIMIT 1"
    row = connection.execute(query, params).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "source": row["source"],
        "event_type": row["event_type"],
        "level": row["level"],
        "symbol": row["symbol"],
        "debate_id": row["debate_id"],
        "trade_id": row["trade_id"],
        "created_at": row["created_at"],
        "payload": _json_loads(row["payload"]),
    }


def load_overview(connection: sqlite3.Connection) -> dict[str, Any]:
    snapshot = _latest_portfolio_snapshot(connection)
    current_time = datetime.now(UTC)
    health = load_health(connection, now=current_time)
    last_news_row = connection.execute(
        "SELECT fetched_at FROM news_db.news_raw ORDER BY fetched_at DESC LIMIT 1"
    ).fetchone()
    last_news_at = last_news_row["fetched_at"] if last_news_row is not None else None
    today = datetime.now(IST).date()
    tool_errors = connection.execute(
        """
        SELECT COUNT(*) AS count
        FROM system_events
        WHERE event_type = 'error' AND created_at >= ?
        """,
        (datetime.combine(today, datetime.min.time(), tzinfo=IST).astimezone(UTC).isoformat(),),
    ).fetchone()
    veto_count = connection.execute(
        """
        SELECT COUNT(*) AS count
        FROM system_events
        WHERE event_type = 'risk_veto' AND created_at >= ?
        """,
        (datetime.combine(today, datetime.min.time(), tzinfo=IST).astimezone(UTC).isoformat(),),
    ).fetchone()
    kpis = [
        KpiCard(label="Equity", value=f"Rs {snapshot['equity']:.2f}", subtitle=f"Cash Rs {snapshot['cash']:.2f}"),
        KpiCard(label="Day P&L", value=f"Rs {snapshot['day_pnl']:.2f}", subtitle=f"Unrealized Rs {snapshot['unrealized_pnl']:.2f}"),
        KpiCard(label="Open Positions", value=str(snapshot["open_positions"]), subtitle=f"Net exposure {snapshot['net_exposure']:.2f}"),
        KpiCard(
            label="Debates Today",
            value=str(count_debates_for_day(today)),
            subtitle=f"Limit {settings.DEBATE_DAILY_LIMIT}",
            link_target="?page=Debates&debate_scope=today",
        ),
        KpiCard(label="Risk Vetoes", value=str(int(veto_count["count"]) if veto_count is not None else 0), subtitle="Today"),
        KpiCard(label="Tool Errors", value=str(int(tool_errors["count"]) if tool_errors is not None else 0), subtitle="Today"),
    ]
    return {
        "portfolio": snapshot,
        "heartbeats": _overview_heartbeats(health["heartbeats"], current_time=current_time),
        "last_news_at": last_news_at,
        "kpis": [card.model_dump(mode="json") for card in kpis],
    }


def load_watchlist(connection: sqlite3.Connection, *, symbols: list[str] | None = None) -> list[dict[str, Any]]:
    selected = symbols or settings.watchlist_symbols
    heartbeats = {item["service"]: item for item in load_health(connection)["heartbeats"]}
    halted_reason = None
    orchestrator = heartbeats.get("orchestrator")
    if orchestrator is not None:
        halted_reason = orchestrator["payload"].get("halted_reason")

    rows: list[dict[str, Any]] = []
    for symbol in selected:
        snapshot_row = connection.execute(
            "SELECT * FROM signal_snapshots WHERE symbol = ? ORDER BY generated_at DESC LIMIT 1",
            (symbol.upper(),),
        ).fetchone()
        pending_action = _latest_pending_action(connection, symbol=symbol, unresolved_only=True)
        monitor_plan = _latest_monitor_plan(connection, symbol=symbol, active_only=True)
        payload = _json_loads(snapshot_row["payload"]) if snapshot_row is not None else {}
        generated_at = parse_datetime(snapshot_row["generated_at"]) if snapshot_row is not None else None
        technical = _json_loads(snapshot_row["technical"]) if snapshot_row is not None and snapshot_row["technical"] else None
        sentiment = _json_loads(snapshot_row["sentiment"]) if snapshot_row is not None and snapshot_row["sentiment"] else None
        fundamentals = _json_loads(snapshot_row["fundamentals"]) if snapshot_row is not None and snapshot_row["fundamentals"] else None
        freshness_state = "missing"
        if generated_at is not None:
            age_seconds = (datetime.now(UTC) - generated_at).total_seconds()
            freshness_state = "fresh" if age_seconds <= settings.DASHBOARD_SNAPSHOT_INTERVAL_SECONDS * 2 else "stale"
        latest_event = _latest_system_event(connection, symbol=symbol)
        row = WatchlistRowView(
            symbol=symbol.upper(),
            generated_at=generated_at,
            technical_score=technical.get("score") if technical else None,
            sentiment_score=sentiment.get("score") if sentiment else None,
            sector=fundamentals.get("sector") if fundamentals else None,
            last_price=snapshot_row["last_price"] if snapshot_row is not None else None,
            position_qty=int(snapshot_row["position_qty"]) if snapshot_row is not None else 0,
            last_brief_id=snapshot_row["last_brief_id"] if snapshot_row is not None else None,
            last_debate_id=snapshot_row["last_debate_id"] if snapshot_row is not None else None,
            last_event_type=latest_event["event_type"] if latest_event is not None else None,
            freshness_state=freshness_state,
            trigger_state=(
                snapshot_row["trigger_state"]
                if snapshot_row is not None and snapshot_row["trigger_state"] is not None
                else (
                    pending_action["status"]
                    if pending_action is not None
                    else (monitor_plan["status"] if monitor_plan is not None else None)
                )
            ),
            halted_reason=halted_reason,
            pending_action_id=pending_action["id"] if pending_action is not None else None,
            pending_action_status=pending_action["status"] if pending_action is not None else None,
            pending_action_mode=pending_action["action_mode"] if pending_action is not None else None,
            next_check_at=parse_datetime(pending_action["next_check_at"]) if pending_action is not None else None,
            monitor_plan_id=monitor_plan["id"] if monitor_plan is not None else None,
            monitor_status=monitor_plan["status"] if monitor_plan is not None else None,
            monitor_objective=monitor_plan["objective"] if monitor_plan is not None else None,
            monitor_next_check_at=parse_datetime(monitor_plan["next_check_at"]) if monitor_plan is not None else None,
            monitor_expires_at=parse_datetime(monitor_plan["expires_at"]) if monitor_plan is not None else None,
            signals_link=f"?page=Signals&symbol={symbol.upper()}",
            news_link=f"?page=News&symbol={symbol.upper()}",
            lineage_link=f"?page=Lineage&symbol={symbol.upper()}",
            timeline_link=f"?page=Timeline&symbol={symbol.upper()}",
            debate_link=f"?page=Debates&debate_id={snapshot_row['last_debate_id']}" if snapshot_row is not None and snapshot_row["last_debate_id"] else None,
            payload={
                **(payload or {}),
                "pending_action": pending_action,
                "monitor_plan": monitor_plan,
            },
        )
        rows.append(row.model_dump(mode="json"))
    return rows


def preferred_signal_symbol(connection: sqlite3.Connection, requested_symbol: str | None = None) -> str | None:
    if requested_symbol:
        return requested_symbol.upper()

    watchlist_rows = load_watchlist(connection)
    for row in watchlist_rows:
        if row.get("freshness_state") != "missing":
            return str(row["symbol"]).upper()
    if watchlist_rows:
        return str(watchlist_rows[0]["symbol"]).upper()
    if settings.watchlist_symbols:
        return settings.watchlist_symbols[0]
    return None


def _matched_symbols_text(symbols: list[str]) -> str:
    if not symbols:
        return "a tracked ticker"
    return ", ".join(symbols)


def _news_status(headline: dict[str, Any], brief: dict[str, Any] | None, runs: list[dict[str, Any]], processed_at: str | None) -> tuple[str, str]:
    if brief is not None:
        return "analyzed", "Structured brief available."

    if any(run.get("status") == "error" for run in runs):
        matched_symbols = _news_matched_symbols(runs)
        if matched_symbols:
            return "error", f"Matched {_matched_symbols_text(matched_symbols)}, but analysis hit an error. Open raw JSON for details."
        return "error", "Analysis hit an error. Open raw JSON for details."

    finbert_run = next((run for run in runs if run.get("stage") == "finbert_filter"), None)
    finbert_output = finbert_run.get("output_payload") if isinstance(finbert_run, dict) else {}
    matched_symbols = list(finbert_output.get("matched_symbols", [])) if isinstance(finbert_output, dict) else []
    if finbert_run is not None and finbert_run.get("status") == "rejected":
        if matched_symbols:
            return "filtered", f"Matched {_matched_symbols_text(matched_symbols)}, but the FinBERT gate still rejected it."
        return "filtered", "Filtered out because it did not match a tracked ticker."

    if finbert_run is not None and finbert_run.get("status") == "accepted":
        if processed_at:
            return "processing", f"Matched {_matched_symbols_text(matched_symbols)} and passed FinBERT, but the deep analysis is not stored yet."
        return "processing", f"Matched {_matched_symbols_text(matched_symbols)} and passed FinBERT. Waiting for the deep analysis."

    if processed_at:
        return "filtered", "Processed without producing a stored brief."
    headline_text = f"{headline.get('title', '')} {headline.get('body') or ''}".strip()
    return "pending", "Raw headline ingested and waiting for ticker detection plus pipeline analysis." if headline_text else "Queued in raw headlines and waiting for the pipeline."


def _news_matched_symbols(runs: list[dict[str, Any]]) -> list[str]:
    finbert_run = next((run for run in runs if run.get("stage") == "finbert_filter"), None)
    output = finbert_run.get("output_payload") if isinstance(finbert_run, dict) else {}
    matched = output.get("matched_symbols", []) if isinstance(output, dict) else []
    return [str(symbol).upper() for symbol in matched]


def load_signal_details(connection: sqlite3.Connection, symbol: str) -> dict[str, Any]:
    rows = connection.execute(
        "SELECT * FROM signal_snapshots WHERE symbol = ? ORDER BY generated_at DESC LIMIT 2",
        (symbol.upper(),),
    ).fetchall()
    snapshots = [
        SignalSnapshotView(
            symbol=row["symbol"],
            generated_at=parse_datetime(row["generated_at"]) or datetime.now(UTC),
            technical=_json_loads(row["technical"]) if row["technical"] else None,
            sentiment=_json_loads(row["sentiment"]) if row["sentiment"] else None,
            fundamentals=_json_loads(row["fundamentals"]) if row["fundamentals"] else None,
            last_brief_id=row["last_brief_id"],
            last_debate_id=row["last_debate_id"],
            trigger_state=row["trigger_state"],
            payload=_json_loads(row["payload"]),
        ).model_dump(mode="json")
        for row in rows
    ]
    return {"symbol": symbol.upper(), "snapshots": snapshots}


def load_positions_table(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    positions = _fetchall_payloads(connection, "SELECT payload FROM positions ORDER BY symbol ASC")
    overview = _latest_portfolio_snapshot(connection)
    gross = float(overview["gross_exposure"] or 0.0) or 1.0
    table: list[dict[str, Any]] = []
    for position in positions:
        reference_price = float(position.get("last_price") or position.get("average_price") or 0.0)
        market_value = round(reference_price * abs(float(position.get("quantity") or 0)), 6)
        table.append(
            {
                **position,
                "market_value": market_value,
                "exposure_share": round(market_value / gross, 6) if gross else 0.0,
                "age_minutes": None
                if not position.get("opened_at")
                else round((datetime.now(UTC) - parse_datetime(position["opened_at"])).total_seconds() / 60, 2),
            }
        )
    return table


def _trade_transaction_type(side: str) -> str:
    return "entry" if side in {"BUY", "SHORT"} else "exit"


def _trade_cash_effect(side: str, gross_value: float, charges: float) -> float:
    if side in {"BUY", "COVER"}:
        return round(-(gross_value + charges), 6)
    return round(gross_value - charges, 6)


def _humanize_trade_reason(reason: Any) -> str | None:
    if reason in {None, ""}:
        return None
    normalized = str(reason).strip()
    if not normalized:
        return None
    aliases = {
        "target": "Target hit",
        "stop_loss": "Stop-loss hit",
        "manual_kill": "Manual kill triggered",
        "network_partition": "Network partition safeguard triggered",
        "flatten_all": "Flatten-all exit triggered",
    }
    mapped = aliases.get(normalized.lower())
    if mapped:
        return mapped
    pretty = normalized.replace("_", " ").strip()
    if pretty.islower():
        pretty = pretty.capitalize()
    return pretty


def _load_trade_reason_context(
    connection: sqlite3.Connection,
    trades: list[dict[str, Any]],
) -> tuple[dict[str, str], dict[str, str]]:
    debate_ids = sorted({str(trade.get("debate_id")) for trade in trades if trade.get("debate_id")})
    trade_ids = [str(trade.get("id")) for trade in trades if trade.get("id")]

    debate_reasoning_by_id: dict[str, str] = {}
    if debate_ids:
        placeholders = ", ".join("?" for _ in debate_ids)
        rows = connection.execute(
            f"SELECT id, payload FROM debates WHERE id IN ({placeholders})",
            tuple(debate_ids),
        ).fetchall()
        for row in rows:
            payload = _json_loads(row["payload"]) or {}
            decision = payload.get("decision") if isinstance(payload, dict) else None
            if not isinstance(decision, dict):
                continue
            reasoning = decision.get("reasoning")
            if reasoning:
                debate_reasoning_by_id[str(row["id"])] = str(reasoning).strip()

    exit_reason_by_trade_id: dict[str, str] = {}
    if trade_ids:
        placeholders = ", ".join("?" for _ in trade_ids)
        rows = connection.execute(
            f"""
            SELECT trade_id, payload
            FROM system_events
            WHERE event_type = ? AND trade_id IN ({placeholders})
            ORDER BY created_at DESC
            """,
            ("exit", *trade_ids),
        ).fetchall()
        for row in rows:
            trade_id = str(row["trade_id"] or "")
            if not trade_id or trade_id in exit_reason_by_trade_id:
                continue
            payload = _json_loads(row["payload"]) or {}
            reason = _humanize_trade_reason(payload.get("reason") if isinstance(payload, dict) else None)
            if reason:
                exit_reason_by_trade_id[trade_id] = reason

    return debate_reasoning_by_id, exit_reason_by_trade_id


def load_recent_paper_transactions(connection: sqlite3.Connection, *, limit: int | None = None) -> list[dict[str, Any]]:
    query = "SELECT payload FROM trades WHERE mode = ? ORDER BY timestamp DESC"
    params: tuple[Any, ...] = ("paper",)
    if limit is not None:
        query = f"{query} LIMIT ?"
        params = ("paper", limit)
    trades = _fetchall_payloads(
        connection,
        query,
        params,
    )
    debate_reasoning_by_id, exit_reason_by_trade_id = _load_trade_reason_context(connection, trades)
    rows: list[dict[str, Any]] = []
    for trade in trades:
        trade_id = str(trade.get("id") or "")
        side = str(trade.get("side") or "").upper()
        quantity = int(trade.get("quantity") or 0)
        price = float(trade.get("price") or 0.0)
        gross_value = round(quantity * price, 6)
        brokerage = float(trade.get("brokerage") or 0.0)
        fees = float(trade.get("fees") or 0.0)
        charges = round(brokerage + fees, 6)
        debate_id = str(trade.get("debate_id")) if trade.get("debate_id") else None
        reason = None
        reason_source = None
        if side in {"SELL", "COVER"}:
            reason = exit_reason_by_trade_id.get(trade_id)
            if reason is not None:
                reason_source = "exit_event"
        if reason is None and debate_id is not None:
            reason = debate_reasoning_by_id.get(debate_id)
            if reason is not None:
                reason_source = "debate"
        transaction = PaperTransactionRowView(
            id=trade_id,
            timestamp=parse_datetime(trade.get("timestamp")) or datetime.now(UTC),
            symbol=str(trade.get("symbol") or "").upper(),
            side=side,
            transaction_type=_trade_transaction_type(side),
            quantity=quantity,
            price=price,
            gross_value=gross_value,
            brokerage=brokerage,
            fees=fees,
            charges=charges,
            net_cash_effect=_trade_cash_effect(side, gross_value, charges),
            cash_after=float(trade["cash_after"]) if trade.get("cash_after") is not None else None,
            status=str(trade.get("status") or "filled"),
            mode=str(trade.get("mode") or "paper"),
            debate_id=debate_id,
            reason=reason,
            reason_source=reason_source,
        )
        rows.append(transaction.model_dump(mode="json"))
    return rows


def load_portfolio(connection: sqlite3.Connection) -> dict[str, Any]:
    rows = connection.execute("SELECT * FROM portfolio_snapshots ORDER BY timestamp ASC").fetchall()
    snapshots = [
        {
            "timestamp": row["timestamp"],
            "cash": row["cash"],
            "equity": row["equity"],
            "realized_pnl": row["realized_pnl"],
            "unrealized_pnl": row["unrealized_pnl"],
            "day_pnl": row["day_pnl"],
            "open_positions": row["open_positions"],
            "gross_exposure": row["gross_exposure"],
            "net_exposure": row["net_exposure"],
            "payload": _json_loads(row["payload"]),
        }
        for row in rows
    ]
    return {
        "current": _latest_portfolio_snapshot(connection),
        "summary": load_portfolio_summary(connection),
        "positions": load_positions_table(connection),
        "paper_transactions": load_recent_paper_transactions(connection),
        "snapshots": snapshots,
    }


def load_timeline(
    connection: sqlite3.Connection,
    *,
    symbol: str | None = None,
    event_type: str | None = None,
    level: str | None = None,
    debate_id: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    query = ["SELECT * FROM system_events WHERE 1=1"]
    params: list[Any] = []
    if symbol is not None:
        query.append("AND symbol = ?")
        params.append(symbol.upper())
    if event_type is not None:
        query.append("AND event_type = ?")
        params.append(event_type)
    if level is not None:
        query.append("AND level = ?")
        params.append(level)
    if debate_id is not None:
        query.append("AND debate_id = ?")
        params.append(debate_id)
    query.append("ORDER BY created_at DESC LIMIT ?")
    params.append(limit)
    rows = connection.execute(" ".join(query), params).fetchall()
    return _coerce_system_events(rows)


def _coerce_system_events(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [
        {
            "id": row["id"],
            "source": row["source"],
            "event_type": row["event_type"],
            "level": row["level"],
            "symbol": row["symbol"],
            "debate_id": row["debate_id"],
            "trade_id": row["trade_id"],
            "created_at": row["created_at"],
            "payload": _json_loads(row["payload"]),
        }
        for row in rows
    ]


def _event_headline_id(payload: dict[str, Any] | None) -> str | None:
    if not isinstance(payload, dict):
        return None
    headline_id = payload.get("headline_id")
    if headline_id:
        return str(headline_id)
    trigger_details = payload.get("trigger_details")
    if isinstance(trigger_details, dict) and trigger_details.get("headline_id"):
        return str(trigger_details["headline_id"])
    return None


def _headline_tickers(brief: dict[str, Any] | None) -> list[str]:
    if not isinstance(brief, dict):
        return []
    tickers = brief.get("tickers")
    if not isinstance(tickers, list):
        return []
    rows: list[str] = []
    seen: set[str] = set()
    for ticker in tickers:
        normalized = str(ticker or "").strip().upper()
        if not normalized or normalized in seen:
            continue
        rows.append(normalized)
        seen.add(normalized)
    return rows


def _headline_watchlist_tickers(brief: dict[str, Any] | None) -> list[str]:
    watchlist = {symbol.upper() for symbol in settings.watchlist_symbols}
    return [ticker for ticker in _headline_tickers(brief) if ticker in watchlist]


def _preferred_lineage_symbol(brief: dict[str, Any] | None) -> str | None:
    watchlist_tickers = _headline_watchlist_tickers(brief)
    if watchlist_tickers:
        return watchlist_tickers[0]
    tickers = _headline_tickers(brief)
    return tickers[0] if tickers else None


def _merge_lineage_events(*event_groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen_event_ids: set[str] = set()
    rows = [event for group in event_groups for event in group]
    for event in sorted(rows, key=lambda item: str(item.get("created_at") or ""), reverse=True):
        event_id = str(event.get("id") or "")
        if not event_id or event_id in seen_event_ids:
            continue
        seen_event_ids.add(event_id)
        merged.append(event)
    return merged


def _trade_notional(trade: dict[str, Any] | None) -> float | None:
    if not isinstance(trade, dict):
        return None
    try:
        quantity = abs(float(trade.get("quantity") or 0.0))
        price = float(trade.get("price") or 0.0)
    except (TypeError, ValueError):
        return None
    return round(quantity * price, 6)


def _signed_trade_quantity(trade: dict[str, Any]) -> int:
    side = str(trade.get("side") or "").upper()
    quantity = int(trade.get("quantity") or 0)
    if side in {"BUY", "COVER"}:
        return quantity
    if side in {"SELL", "SHORT"}:
        return -quantity
    return 0


def _flow_event_summary(event: dict[str, Any]) -> str:
    payload = event.get("payload") or {}
    event_type = str(event.get("event_type") or "")
    if event_type == "trigger":
        kind = payload.get("kind")
        headline_id = _event_headline_id(payload)
        parts = [str(kind).title() if kind else "Trigger"]
        if headline_id:
            parts.append(f"headline {headline_id}")
        return " · ".join(parts)
    if event_type == "debate_started":
        return "Debate started"
    if event_type == "debate_completed":
        decision = payload.get("decision")
        if isinstance(decision, dict):
            action = decision.get("action")
            quantity = decision.get("quantity")
            if action and quantity:
                return f"Decision {action} {quantity}"
            if action:
                return f"Decision {action}"
        if decision:
            return f"Decision {decision}"
        return "Debate completed"
    if event_type == "risk_veto":
        reason = payload.get("reason") or payload.get("rule")
        return f"Vetoed: {reason}" if reason else "Vetoed"
    if event_type == "alert":
        reason = payload.get("reason")
        message = payload.get("message")
        if reason == "debate_limit":
            if message:
                return f"Debate limit reached: {message}"
            limit = payload.get("limit")
            if limit is not None:
                return f"Debate limit reached: {limit} debates used today"
            return "Debate limit reached"
        detail = message or reason
        return f"Alert: {detail}" if detail else "Alert"
    if event_type in {"order_submitted", "fill", "exit"}:
        fill = payload.get("fill") if isinstance(payload.get("fill"), dict) else None
        if fill:
            side = fill.get("side")
            quantity = fill.get("quantity")
            price = fill.get("price")
            if side and quantity is not None and price is not None:
                return f"{side} {quantity} @ Rs {float(price):,.2f}"
        reason = payload.get("reason")
        if reason:
            return f"{event_type.replace('_', ' ').title()}: {reason}"
    if event_type == "heartbeat":
        service = str(payload.get("service") or "")
        stage = str(payload.get("stage") or "")
        matched_symbols = payload.get("matched_symbols")
        matched_text = ""
        if isinstance(matched_symbols, list) and matched_symbols:
            matched_text = f" · matched {', '.join(str(symbol) for symbol in matched_symbols)}"
        if service == "news_poller" and stage == "finbert_filter":
            accepted = payload.get("accepted")
            if accepted is True:
                return f"FinBERT accepted{matched_text}"
            if accepted is False:
                return f"FinBERT rejected{matched_text}"
        if service == "deep_pass_worker" and payload.get("brief_id"):
            return "Deep pass stored the brief"
        if service:
            return f"{service.replace('_', ' ').title()} heartbeat"
    if event_type == "fallback":
        detail = payload.get("stage") or payload.get("tool") or payload.get("provider") or payload.get("message")
        return f"Fallback: {detail}" if detail else "Fallback"
    if event_type == "error":
        detail = payload.get("message") or payload.get("error") or payload.get("reason")
        return f"Error: {detail}" if detail else "Error"
    if event_type == "pending_action":
        status = payload.get("status")
        reason = payload.get("reason")
        if status and reason:
            return f"Pending {status}: {reason}"
        if status:
            return f"Pending {status}"
    if event_type == "monitor_plan":
        status = payload.get("status")
        objective = payload.get("objective")
        if status and objective:
            return f"Monitor {status}: {objective}"
        if status:
            return f"Monitor {status}"
    if event_type == "monitor_sample":
        datapoint_name = payload.get("datapoint_name")
        if datapoint_name:
            return f"Monitor sample: {datapoint_name}"
    return event_type.replace("_", " ").title() or "Event"


def _select_lineage_events(
    connection: sqlite3.Connection,
    *,
    headline_id: str | None,
    symbol: str | None,
) -> list[dict[str, Any]]:
    if headline_id is None:
        return load_timeline(connection, symbol=symbol, limit=500) if symbol else load_timeline(connection, limit=500)
    rows = connection.execute(
        "SELECT * FROM system_events WHERE payload LIKE ? ORDER BY created_at DESC LIMIT ?",
        (f"%{headline_id}%", 500),
    ).fetchall()
    return [
        event
        for event in _coerce_system_events(rows)
        if _event_headline_id(event.get("payload")) == headline_id
    ]


def _infer_trigger_linked_alerts(
    connection: sqlite3.Connection,
    *,
    symbol: str | None,
    trigger_event: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    if symbol is None or trigger_event is None:
        return []
    triggered_at = parse_datetime(trigger_event.get("created_at"))
    if triggered_at is None:
        return []

    inferred: list[dict[str, Any]] = []
    for event in load_timeline(connection, symbol=symbol, limit=100):
        if event.get("source") != "orchestrator" or event.get("event_type") != "alert":
            continue
        if event.get("debate_id") is not None:
            continue
        payload = event.get("payload") or {}
        if not isinstance(payload, dict) or payload.get("reason") != "debate_limit":
            continue
        if _event_headline_id(payload):
            continue
        event_time = parse_datetime(event.get("created_at"))
        if event_time is None:
            continue
        if abs((event_time - triggered_at).total_seconds()) <= 5:
            inferred.append(event)
    return inferred


def _is_analysis_flow_event(event: dict[str, Any], *, headline_id: str | None) -> bool:
    if headline_id is None:
        return False
    if event.get("source") != "news_pipeline":
        return False
    if event.get("event_type") not in {"heartbeat", "fallback", "error"}:
        return False
    return _event_headline_id(event.get("payload")) == headline_id


def _build_lineage_flow(
    *,
    raw_headline: dict[str, Any] | None,
    brief: dict[str, Any] | None,
    current_symbol: str | None,
    current_headline_id: str | None,
    current_debate_id: str | None,
    current_trade_id: str | None,
    headline_events: list[dict[str, Any]],
    events: list[dict[str, Any]],
    debate_payload: dict[str, Any] | None,
    trades: list[dict[str, Any]],
    tool_calls: list[dict[str, Any]],
    pending_actions: list[dict[str, Any]],
    monitor_plans: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any] | None]:
    event_candidates = _merge_lineage_events(headline_events, events)
    trigger_event = next((event for event in headline_events if event.get("event_type") == "trigger"), None)
    if trigger_event is None and current_headline_id is None:
        trigger_event = next((event for event in event_candidates if event.get("event_type") == "trigger"), None)
    debate_started = next((event for event in events if event.get("event_type") == "debate_started"), None)
    debate_completed = next((event for event in events if event.get("event_type") == "debate_completed"), None)
    veto_event = next((event for event in events if event.get("event_type") == "risk_veto"), None)
    debate_limit_event = next(
        (
            event
            for event in events
            if event.get("event_type") == "alert"
            and isinstance(event.get("payload"), dict)
            and event["payload"].get("reason") == "debate_limit"
        ),
        None,
    )
    order_event = next((event for event in events if event.get("event_type") == "order_submitted"), None)
    fill_event = next((event for event in events if event.get("event_type") == "fill"), None)
    exit_event = next((event for event in events if event.get("event_type") == "exit"), None)
    latest_pending_action = pending_actions[0] if pending_actions else None
    latest_monitor_plan = monitor_plans[0] if monitor_plans else None

    decision = (debate_payload or {}).get("decision") if isinstance(debate_payload, dict) else None
    if not isinstance(decision, dict):
        decision = None

    planned_notional = None
    if decision is not None:
        try:
            planned_notional = round(abs(float(decision.get("quantity") or 0.0) * float(decision.get("entry_price") or 0.0)), 6)
        except (TypeError, ValueError):
            planned_notional = None

    entry_trade = trades[0] if trades else None
    latest_trade = trades[-1] if trades else None
    remaining_quantity = sum(_signed_trade_quantity(trade) for trade in trades)
    entry_notional = _trade_notional(entry_trade)
    latest_notional = _trade_notional(latest_trade)

    time_sensitivity = str((brief or {}).get("time_sensitivity") or "").lower()
    eligible_symbols = _headline_watchlist_tickers(brief)
    trigger_status = "triggered" if trigger_event is not None else "pending"
    trigger_reason: str | None = None
    if trigger_event is None:
        if brief is None:
            trigger_status = "awaiting_analysis"
            trigger_reason = "Headline has not produced a stored news brief yet."
        elif not eligible_symbols:
            trigger_status = "watchlist_miss"
            trigger_reason = "No tracked watchlist symbol was eligible for this brief."
        elif time_sensitivity and time_sensitivity not in {"immediate", "intraday"}:
            trigger_status = "not_eligible"
            trigger_reason = (
                f"This brief is {time_sensitivity}; only immediate or intraday news auto-triggers debates."
            )
        else:
            trigger_status = "pending"
            trigger_reason = "This brief is eligible, but no trigger event has been recorded yet."

    execution_status = "pending"
    execution_reason = trigger_reason or "Waiting for the trigger to start the debate."
    if veto_event is not None:
        execution_status = "vetoed"
        veto_payload = veto_event.get("payload") or {}
        execution_reason = str(veto_payload.get("reason") or veto_payload.get("rule") or "Trade blocked by risk checks.")
    elif latest_monitor_plan is not None and not trades and latest_pending_action is None:
        execution_status = "monitoring" if latest_monitor_plan.get("status") in {"active", "paused"} else str(latest_monitor_plan.get("status"))
        execution_reason = str(
            latest_monitor_plan.get("objective")
            or latest_monitor_plan.get("reason")
            or "A monitor plan is actively collecting follow-up datapoints."
        )
    elif decision is not None and (decision.get("action") == "HOLD" or int(decision.get("quantity") or 0) <= 0):
        execution_status = "hold"
        execution_reason = "Debate finished with no actionable trade."
    elif trades:
        if exit_event is not None or remaining_quantity == 0:
            execution_status = "closed"
            execution_reason = "The trade was executed and later closed."
        else:
            execution_status = "open"
            execution_reason = "The trade was executed and is still open."
    elif order_event is not None or fill_event is not None:
        execution_status = "submitted"
        execution_reason = "An order was submitted, but no completed trade row is linked yet."
    elif debate_completed is not None and decision is not None:
        execution_status = "decision_ready"
        execution_reason = "The debate produced a decision, but no execution is linked yet."
    elif debate_limit_event is not None:
        execution_status = "debate_limit"
        limit_payload = debate_limit_event.get("payload") or {}
        limit = limit_payload.get("limit")
        execution_reason = str(
            limit_payload.get("message")
            or (
                f"Daily debate limit of {limit} is already exhausted."
                if limit is not None
                else "Daily debate limit is already exhausted."
            )
        )
    elif latest_pending_action is not None:
        execution_status = str(latest_pending_action.get("status") or "queued")
        pending_payload = latest_pending_action.get("payload") or {}
        execution_reason = str(
            pending_payload.get("resolution_reason")
            or pending_payload.get("queue_reason")
            or latest_pending_action.get("last_error")
            or "Pending action is still being monitored."
        )

    flow_events: list[dict[str, Any]] = []
    seen_event_ids: set[str] = set()
    for event in sorted(event_candidates, key=lambda item: str(item.get("created_at") or "")):
        event_id = str(event.get("id") or "")
        if not event_id or event_id in seen_event_ids:
            continue
        event_type = str(event.get("event_type") or "")
        if (
            event_type not in {"trigger", "debate_started", "debate_completed", "risk_veto", "alert", "order_submitted", "fill", "exit", "pending_action", "monitor_plan", "monitor_sample"}
            and not _is_analysis_flow_event(event, headline_id=current_headline_id)
        ):
            continue
        seen_event_ids.add(event_id)
        flow_events.append(
            {
                "time": event.get("created_at"),
                "event_type": event.get("event_type"),
                "level": event.get("level"),
                "symbol": event.get("symbol"),
                "debate_id": event.get("debate_id"),
                "trade_id": event.get("trade_id"),
                "summary": _flow_event_summary(event),
            }
        )

    return (
        {
            "headline": {
                "headline_id": current_headline_id,
                "title": raw_headline.get("title") if raw_headline else None,
                "source": raw_headline.get("source") if raw_headline else None,
                "fetched_at": raw_headline.get("fetched_at") if raw_headline else None,
                "symbol": current_symbol,
                "tickers": list((brief or {}).get("tickers") or []),
                "event_type": (brief or {}).get("event_type"),
                "direction": (brief or {}).get("direction"),
                "time_sensitivity": (brief or {}).get("time_sensitivity"),
            },
            "trigger": {
                "event_id": trigger_event.get("id") if trigger_event else None,
                "kind": (trigger_event.get("payload") or {}).get("kind") if trigger_event else None,
                "headline_id": _event_headline_id(trigger_event.get("payload")) if trigger_event else current_headline_id,
                "triggered_at": trigger_event.get("created_at") if trigger_event else None,
                "symbol": (trigger_event.get("symbol") if trigger_event else None) or current_symbol,
                "details": (
                    (trigger_event.get("payload") or {}).get("details") or {}
                    if trigger_event
                    else {
                        key: value
                        for key, value in {
                            "eligible_symbols": eligible_symbols,
                            "time_sensitivity": (brief or {}).get("time_sensitivity"),
                        }.items()
                        if value
                    }
                ),
                "status": trigger_status,
                "reason": trigger_reason,
            },
            "debate": None
            if current_debate_id is None and debate_payload is None
            else {
                "debate_id": current_debate_id or (debate_payload or {}).get("debate_id"),
                "started_at": debate_started.get("created_at") if debate_started else (debate_payload or {}).get("created_at"),
                "completed_at": debate_completed.get("created_at") if debate_completed else None,
                "triggered_by": (debate_payload or {}).get("triggered_by"),
                "transcript_count": len((debate_payload or {}).get("transcript") or []),
                "tool_call_count": len(tool_calls),
            },
            "decision": None
            if decision is None
            else {
                "action": decision.get("action"),
                "quantity": decision.get("quantity"),
                "entry_price": decision.get("entry_price"),
                "stop_loss": decision.get("stop_loss"),
                "target": decision.get("target"),
                "confidence": decision.get("confidence"),
                "reasoning": decision.get("reasoning"),
                "planned_notional": planned_notional,
            },
            "execution": {
                "status": execution_status,
                "reason": execution_reason,
                "trade_count": len(trades),
                "trade_id": current_trade_id or (latest_trade or {}).get("id"),
                "entry_trade": entry_trade,
                "latest_trade": latest_trade,
                "entry_notional": entry_notional,
                "latest_notional": latest_notional,
                "remaining_quantity": remaining_quantity,
                "veto": (veto_event or {}).get("payload") if veto_event else None,
                "entry_fill_price": (entry_trade or {}).get("price"),
                "entry_fill_qty": (entry_trade or {}).get("quantity"),
                "latest_fill_price": (latest_trade or {}).get("price"),
                "latest_fill_qty": (latest_trade or {}).get("quantity"),
                "pending_action": latest_pending_action,
                "monitor_plan": latest_monitor_plan,
            },
        },
        flow_events,
        trigger_event,
    )


def _debate_summary_from_row(row: sqlite3.Row) -> DebateSummaryView:
    payload = _json_loads(row["payload"]) or {}
    decision = payload.get("decision") or {}
    created_at = parse_datetime(row["created_at"]) or parse_datetime(payload.get("created_at")) or datetime.now(UTC)
    return DebateSummaryView(
        debate_id=row["id"],
        symbol=str(row["symbol"] or payload.get("symbol") or "?").upper(),
        created_at=created_at,
        decision_action=decision.get("action"),
        confidence=decision.get("confidence"),
        reasoning=decision.get("reasoning"),
        transcript_count=len(payload.get("transcript", [])),
        payload=payload,
    )


def load_debate_summaries(
    connection: sqlite3.Connection,
    *,
    symbol: str | None = None,
    trade_day: date | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    query = ["SELECT id, symbol, created_at, payload FROM debates WHERE 1=1"]
    params: list[Any] = []
    if symbol is not None:
        query.append("AND symbol = ?")
        params.append(symbol.upper())
    if trade_day is not None:
        start_local = datetime.combine(trade_day, datetime.min.time(), tzinfo=IST)
        end_local = start_local + timedelta(days=1)
        query.append("AND created_at >= ? AND created_at < ?")
        params.extend([start_local.astimezone(UTC).isoformat(), end_local.astimezone(UTC).isoformat()])
    query.append("ORDER BY created_at DESC LIMIT ?")
    params.append(limit)
    rows = connection.execute(" ".join(query), params).fetchall()
    return [_debate_summary_from_row(row).model_dump(mode="json") for row in rows]


def load_debate(connection: sqlite3.Connection, debate_id: str) -> dict[str, Any] | None:
    row = connection.execute("SELECT id, symbol, created_at, payload FROM debates WHERE id = ?", (debate_id,)).fetchone()
    if row is None:
        return None
    summary = _debate_summary_from_row(row)
    payload = summary.payload
    tool_calls = _fetchall_payloads(
        connection,
        "SELECT payload FROM tool_calls WHERE debate_id = ? ORDER BY called_at ASC",
        (debate_id,),
    )
    return {"summary": summary.model_dump(mode="json"), "payload": payload, "tool_calls": tool_calls}


def load_news(connection: sqlite3.Connection, *, symbol: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    sources = [
        row["source"]
        for row in connection.execute("SELECT DISTINCT source FROM news_db.news_raw ORDER BY source ASC").fetchall()
    ]
    per_source_limit = max(5, int(math.ceil(limit / max(1, len(sources)))))
    raw_rows: list[sqlite3.Row] = []
    for source in sources:
        raw_rows.extend(
            connection.execute(
                """
                SELECT id, payload, processed_at
                FROM news_db.news_raw
                WHERE source = ?
                ORDER BY fetched_at DESC
                LIMIT ?
                """,
                (source, per_source_limit),
            ).fetchall()
        )
    raw_rows.sort(key=lambda row: _json_loads(row["payload"]).get("fetched_at", ""), reverse=True)
    raw_rows = raw_rows[:limit]
    rows: list[dict[str, Any]] = []
    for raw_row in raw_rows:
        headline = _json_loads(raw_row["payload"])
        brief = _fetchone_payload(
            connection,
            "SELECT payload FROM news_db.news_briefs WHERE headline_id = ?",
            (headline["id"],),
        )
        if symbol is not None and brief is not None:
            if symbol.upper() not in {ticker.upper() for ticker in brief.get("tickers", [])}:
                continue
        runs = [
            {
                "id": row["id"],
                "headline_id": row["headline_id"],
                "stage": row["stage"],
                "model": row["model"],
                "status": row["status"],
                "created_at": row["created_at"],
                "latency_ms": row["latency_ms"],
                "input_payload": _json_loads(row["input_payload"]),
                "output_payload": _json_loads(row["output_payload"]),
            }
            for row in connection.execute(
                "SELECT * FROM news_db.news_analysis_runs WHERE headline_id = ? ORDER BY created_at ASC",
                (headline["id"],),
            ).fetchall()
        ]
        matched_symbols = _news_matched_symbols(runs)
        if symbol is not None:
            normalized = symbol.upper()
            brief_symbols = {ticker.upper() for ticker in (brief or {}).get("tickers", [])}
            if normalized not in brief_symbols and normalized not in matched_symbols:
                headline_text = f"{headline.get('title', '')} {headline.get('body') or ''}".upper()
                if normalized not in headline_text:
                    continue
        status, status_reason = _news_status(headline, brief, runs, raw_row["processed_at"])
        rows.append({"headline": headline, "brief": brief, "analysis_runs": runs})
        rows[-1]["status"] = status
        rows[-1]["status_reason"] = status_reason
        rows[-1]["matched_symbols"] = matched_symbols
    return rows


def load_news_sources(connection: sqlite3.Connection, *, now: datetime | None = None) -> list[dict[str, Any]]:
    current_time = now or datetime.now(UTC)
    heartbeats = {item["service"]: item for item in _load_heartbeat_statuses(connection, current_time)}
    source_rows = connection.execute(
        """
        SELECT source, COUNT(*) AS headline_count, MAX(fetched_at) AS last_successful_ingest_at
        FROM news_db.news_raw
        GROUP BY source
        ORDER BY source ASC
        """
    ).fetchall()
    source_stats = {row["source"]: row for row in source_rows}
    ordered_sources = list(dict.fromkeys([*CONFIGURED_NEWS_SOURCES, *sorted(source_stats)]))
    global_news_poller = heartbeats.get("news_poller")

    rows: list[dict[str, Any]] = []
    for source in ordered_sources:
        interval_seconds = _news_source_interval_seconds(source)
        source_service = _news_source_service_name(source)
        source_heartbeat = heartbeats.get(source_service)
        source_stat = source_stats.get(source)
        last_successful_ingest_at = (
            parse_datetime(source_stat["last_successful_ingest_at"])
            if source_stat is not None and source_stat["last_successful_ingest_at"]
            else None
        )
        headline_count = int(source_stat["headline_count"]) if source_stat is not None else 0

        if source_heartbeat is not None:
            last_checked_at = parse_datetime(source_heartbeat["last_seen_at"])
            stale = bool(source_heartbeat["stale"])
            status = "stale" if stale else str(source_heartbeat["status"])
            payload = dict(source_heartbeat["payload"])
            message = payload.get("message") or payload.get("error")
        else:
            payload = {}
            if source == "marketaux" and not settings.MARKETAUX_API_KEY:
                last_checked_at = None
                stale = False
                status = "disabled"
                message = "MARKETAUX_API_KEY not configured."
            else:
                last_checked_at = parse_datetime(global_news_poller["last_seen_at"]) if global_news_poller is not None else last_successful_ingest_at
                if global_news_poller is not None:
                    stale = bool(global_news_poller["stale"])
                    status = "stale" if stale else str(global_news_poller["status"])
                    message = "Using shared poller heartbeat until source telemetry arrives."
                elif last_successful_ingest_at is not None:
                    stale = (current_time - last_successful_ingest_at).total_seconds() > max(120, interval_seconds * 2)
                    status = "stale" if stale else "ok"
                    message = "Source schedule is inferred from recent ingest activity."
                else:
                    stale = True
                    status = "missing"
                    message = "Source has not produced a headline yet."

        next_check_at = None
        if last_checked_at is not None and status != "disabled":
            next_check_at = last_checked_at + timedelta(seconds=interval_seconds)

        rows.append(
            NewsSourceStatusView(
                source=source,
                kind=_news_source_kind(source),
                service=source_service,
                status=status,
                stale=stale,
                check_interval_seconds=interval_seconds,
                last_checked_at=last_checked_at,
                next_check_at=next_check_at,
                last_successful_ingest_at=last_successful_ingest_at,
                headline_count=headline_count,
                message=str(message) if message else None,
                payload=payload,
            ).model_dump(mode="json")
        )
    return rows


def load_lineage(
    connection: sqlite3.Connection,
    *,
    headline_id: str | None = None,
    brief_id: str | None = None,
    symbol: str | None = None,
    debate_id: str | None = None,
    trade_id: str | None = None,
) -> dict[str, Any]:
    current_symbol = symbol.upper() if symbol else None
    current_headline_id = headline_id or brief_id
    current_debate_id = debate_id
    current_trade_id = trade_id

    if current_trade_id:
        trade = _fetchone_payload(connection, "SELECT payload FROM trades WHERE id = ?", (current_trade_id,))
        if trade:
            current_symbol = trade.get("symbol")
            current_debate_id = trade.get("debate_id")
    else:
        trade = None

    if current_debate_id:
        debate_payload = _fetchone_payload(connection, "SELECT payload FROM debates WHERE id = ?", (current_debate_id,))
        if debate_payload:
            current_symbol = current_symbol or debate_payload.get("symbol")
    else:
        debate_payload = None

    if current_headline_id:
        brief = _fetchone_payload(connection, "SELECT payload FROM news_db.news_briefs WHERE headline_id = ?", (current_headline_id,))
        raw_headline = _fetchone_payload(connection, "SELECT payload FROM news_db.news_raw WHERE id = ?", (current_headline_id,))
        if brief and not current_symbol:
            current_symbol = _preferred_lineage_symbol(brief)
    else:
        brief = None
        raw_headline = None

    headline_events = _select_lineage_events(
        connection,
        headline_id=current_headline_id,
        symbol=current_symbol,
    )
    trigger_event = next((event for event in headline_events if event.get("event_type") == "trigger"), None)
    if current_debate_id is None:
        event_with_debate = next((event for event in headline_events if event.get("debate_id")), None)
        if event_with_debate is not None:
            current_debate_id = event_with_debate.get("debate_id")
            if current_debate_id and debate_payload is None:
                debate_payload = _fetchone_payload(connection, "SELECT payload FROM debates WHERE id = ?", (current_debate_id,))
    if trigger_event is not None:
        current_symbol = str(trigger_event.get("symbol") or current_symbol or (debate_payload or {}).get("symbol") or "").upper() or current_symbol
        inferred_alerts = _infer_trigger_linked_alerts(
            connection,
            symbol=current_symbol,
            trigger_event=trigger_event,
        )
        if inferred_alerts:
            headline_events = _merge_lineage_events(headline_events, inferred_alerts)

    signal_rows = []
    if current_symbol:
        signal_rows = load_signal_details(connection, current_symbol)["snapshots"]
        if not current_headline_id and signal_rows:
            current_headline_id = signal_rows[0].get("last_brief_id")
            if current_headline_id and brief is None:
                brief = _fetchone_payload(connection, "SELECT payload FROM news_db.news_briefs WHERE headline_id = ?", (current_headline_id,))
                raw_headline = _fetchone_payload(connection, "SELECT payload FROM news_db.news_raw WHERE id = ?", (current_headline_id,))
        if not current_debate_id and signal_rows:
            current_debate_id = signal_rows[0].get("last_debate_id")
            if current_debate_id:
                debate_payload = _fetchone_payload(connection, "SELECT payload FROM debates WHERE id = ?", (current_debate_id,))

    if current_trade_id is None and current_debate_id is not None:
        trade = _fetchone_payload(
            connection,
            "SELECT payload FROM trades WHERE debate_id = ? ORDER BY timestamp DESC LIMIT 1",
            (current_debate_id,),
        )
        if trade is not None:
            current_trade_id = trade.get("id")
    trades = []
    if current_debate_id is not None:
        trades = _fetchall_payloads(
            connection,
            "SELECT payload FROM trades WHERE debate_id = ? ORDER BY timestamp ASC",
            (current_debate_id,),
        )
    elif current_symbol is not None:
        trades = _fetchall_payloads(
            connection,
            "SELECT payload FROM trades WHERE symbol = ? ORDER BY timestamp ASC",
            (current_symbol.upper(),),
        )

    if current_headline_id is not None and current_debate_id is None:
        events = list(headline_events)
    else:
        symbol_events = load_timeline(connection, symbol=current_symbol, debate_id=current_debate_id, limit=100)
        events = _merge_lineage_events(headline_events, symbol_events)
    tool_calls = []
    if current_debate_id is not None:
        tool_calls = _fetchall_payloads(
            connection,
            "SELECT payload FROM tool_calls WHERE debate_id = ? ORDER BY called_at ASC",
            (current_debate_id,),
        )

    analysis_runs = []
    if current_headline_id is not None:
        analysis_runs = [
            {
                "id": row["id"],
                "headline_id": row["headline_id"],
                "stage": row["stage"],
                "model": row["model"],
                "status": row["status"],
                "created_at": row["created_at"],
                "latency_ms": row["latency_ms"],
                "input_payload": _json_loads(row["input_payload"]),
                "output_payload": _json_loads(row["output_payload"]),
            }
            for row in connection.execute(
                "SELECT * FROM news_db.news_analysis_runs WHERE headline_id = ? ORDER BY created_at ASC",
                (current_headline_id,),
            ).fetchall()
        ]

    pending_actions = _select_pending_actions(
        connection,
        symbol=current_symbol,
        headline_id=current_headline_id,
        debate_id=current_debate_id,
    )
    monitor_plans = _select_monitor_plans(
        connection,
        symbol=current_symbol,
        headline_id=current_headline_id,
        debate_id=current_debate_id,
    )

    flow, flow_events, trigger_event = _build_lineage_flow(
        raw_headline=raw_headline,
        brief=brief,
        current_symbol=current_symbol,
        current_headline_id=current_headline_id,
        current_debate_id=current_debate_id,
        current_trade_id=current_trade_id,
        headline_events=headline_events,
        events=events,
        debate_payload=debate_payload,
        trades=trades,
        tool_calls=tool_calls,
        pending_actions=pending_actions,
        monitor_plans=monitor_plans,
    )

    return {
        "symbol": current_symbol,
        "headline_id": current_headline_id,
        "debate_id": current_debate_id,
        "trade_id": current_trade_id,
        "raw_headline": raw_headline,
        "brief": brief,
        "trigger_event": trigger_event,
        "analysis_runs": analysis_runs,
        "signal_snapshots": signal_rows,
        "debate": debate_payload,
        "tool_calls": tool_calls,
        "trades": trades,
        "pending_actions": pending_actions,
        "monitor_plans": monitor_plans,
        "events": events,
        "flow": flow,
        "flow_events": flow_events,
    }


def load_tool_metrics(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    tool_calls = _fetchall_payloads(connection, "SELECT payload FROM tool_calls ORDER BY called_at ASC")
    buckets: dict[str, dict[str, Any]] = {}
    for call in tool_calls:
        bucket = buckets.setdefault(
            call["name"],
            {
                "name": call["name"],
                "calls": 0,
                "error_count": 0,
                "cache_hits": 0,
                "total_duration_ms": 0.0,
                "providers": set(),
            },
        )
        bucket["calls"] += 1
        bucket["error_count"] += int(bool(call.get("error")))
        bucket["cache_hits"] += int(bool(call.get("cache_hit")))
        bucket["total_duration_ms"] += float(call.get("duration_ms") or 0.0)
        provider = ((call.get("outputs") or {}) if isinstance(call.get("outputs"), dict) else {}).get("provider")
        if provider:
            bucket["providers"].add(provider)

    metrics = [
        ToolMetricView(
            name=name,
            calls=bucket["calls"],
            error_count=bucket["error_count"],
            cache_hits=bucket["cache_hits"],
            avg_duration_ms=round(bucket["total_duration_ms"] / bucket["calls"], 6) if bucket["calls"] else 0.0,
            providers=sorted(bucket["providers"]),
        ).model_dump(mode="json")
        for name, bucket in sorted(buckets.items())
    ]
    return metrics


def load_health(connection: sqlite3.Connection, *, now: datetime | None = None) -> dict[str, Any]:
    current_time = now or datetime.now(UTC)
    heartbeats = _load_heartbeat_statuses(connection, current_time)
    alerts = load_timeline(connection, event_type="alert", limit=20)
    errors = load_timeline(connection, event_type="error", limit=20)
    fallbacks = load_timeline(connection, event_type="fallback", limit=20)
    last_news = connection.execute("SELECT fetched_at FROM news_db.news_raw ORDER BY fetched_at DESC LIMIT 1").fetchone()
    last_debate = connection.execute("SELECT id, created_at FROM debates ORDER BY created_at DESC LIMIT 1").fetchone()
    return {
        "heartbeats": heartbeats,
        "alerts": alerts,
        "errors": errors,
        "fallbacks": fallbacks,
        "last_successful_news_ingest": last_news["fetched_at"] if last_news is not None else None,
        "last_successful_debate": None
        if last_debate is None
        else {"debate_id": last_debate["id"], "created_at": last_debate["created_at"]},
    }


def load_status_text(connection: sqlite3.Connection) -> str:
    overview = load_overview(connection)
    portfolio = overview["portfolio"]
    heartbeats = overview["heartbeats"]
    active_monitors = _select_monitor_plans(connection, unresolved_only=True, limit=100)
    active_count = len([item for item in active_monitors if item["status"] in {"active", "paused"}])
    freshest = next((heartbeat for heartbeat in heartbeats if heartbeat["service"] == "orchestrator"), None)
    freshness = "unknown"
    if freshest is not None:
        freshness = "stale" if freshest["stale"] else freshest["status"]
    return (
        f"Equity: Rs {portfolio['equity']:.2f}\n"
        f"Day P&L: Rs {portfolio['day_pnl']:.2f}\n"
        f"Open positions: {portfolio['open_positions']}\n"
        f"Active monitors: {active_count}\n"
        f"Debates used today: {count_debates_for_day(datetime.now(IST).date())}/{settings.DEBATE_DAILY_LIMIT}\n"
        f"Orchestrator heartbeat: {freshness}"
    )


def load_positions_markdown(connection: sqlite3.Connection) -> str:
    positions = load_positions_table(connection)
    if not positions:
        return "No open positions."
    lines = ["| Symbol | Side | Qty | Avg | Last | U-PnL | Exposure |", "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for position in positions:
        lines.append(
            "| {symbol} | {side} | {quantity} | {average_price:.2f} | {last_price:.2f} | {unrealized_pnl:.2f} | {exposure_share:.2%} |".format(
                symbol=position["symbol"],
                side=position["side"],
                quantity=abs(int(position["quantity"])),
                average_price=float(position.get("average_price") or 0.0),
                last_price=float(position.get("last_price") or position.get("average_price") or 0.0),
                unrealized_pnl=float(position.get("unrealized_pnl") or 0.0),
                exposure_share=float(position.get("exposure_share") or 0.0),
            )
        )
    return "\n".join(lines)


def load_health_text(connection: sqlite3.Connection) -> str:
    health = load_health(connection)
    if not health["heartbeats"]:
        return "No heartbeats recorded yet."
    lines = []
    for heartbeat in health["heartbeats"]:
        freshness = "stale" if heartbeat["stale"] else "fresh"
        lines.append(f"{heartbeat['service']}: {heartbeat['status']} ({freshness})")
    newest_error = health["errors"][0] if health["errors"] else None
    if newest_error is not None:
        lines.append(f"Latest error: {newest_error['source']} {newest_error['payload'].get('message', newest_error['event_type'])}")
    return "\n".join(lines)


def load_last_debate_text(connection: sqlite3.Connection) -> str:
    row = connection.execute("SELECT id, payload FROM debates ORDER BY created_at DESC LIMIT 1").fetchone()
    if row is None:
        return "No debates recorded yet."
    payload = _json_loads(row["payload"])
    decision = payload.get("decision") or {}
    reasoning = str(decision.get("reasoning") or "No reasoning recorded.")
    return (
        f"Debate: {row['id']}\n"
        f"Symbol: {payload['symbol']}\n"
        f"Decision: {decision.get('action', 'unknown')} qty={decision.get('quantity', 0)}\n"
        f"Reasoning: {reasoning}"
    )


def load_monitors_text(connection: sqlite3.Connection) -> str:
    monitors = _select_monitor_plans(connection, unresolved_only=True, limit=20)
    active = [item for item in monitors if item["status"] in {"active", "paused"}]
    if not active:
        return "No active monitors."
    lines = []
    for monitor in active:
        next_check_at = parse_datetime(monitor.get("next_check_at"))
        expires_at = parse_datetime(monitor.get("expires_at"))
        next_text = next_check_at.isoformat() if next_check_at is not None else "n/a"
        expiry_text = expires_at.isoformat() if expires_at is not None else "n/a"
        lines.append(
            f"{monitor['symbol']}: {monitor['status']} · {monitor['objective']} · next={next_text} · expires={expiry_text}"
        )
    return "\n".join(lines)


def portfolio_snapshot_frame(connection: sqlite3.Connection) -> pd.DataFrame:
    portfolio = load_portfolio(connection)
    if not portfolio["snapshots"]:
        return pd.DataFrame(columns=["timestamp", "equity", "day_pnl", "gross_exposure", "net_exposure"])
    frame = pd.DataFrame(portfolio["snapshots"])
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    return frame
