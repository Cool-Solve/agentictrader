from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Literal, Sequence
from uuid import uuid4
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.config import settings

IST = ZoneInfo("Asia/Kolkata")

TRADES_TABLES = {
    "trades",
    "positions",
    "debates",
    "tool_calls",
    "system_events",
    "service_heartbeats",
    "portfolio_snapshots",
    "signal_snapshots",
    "pending_actions",
    "monitor_plans",
    "monitor_samples",
}
NEWS_TABLES = {
    "news_raw",
    "news_briefs",
    "news_analysis_runs",
}
PENDING_ACTION_TERMINAL_STATUSES = frozenset(
    {
        "filled",
        "hold",
        "vetoed",
        "no_decision",
        "exit_filled",
        "expired",
        "cancelled",
        "failed",
    }
)
MONITOR_PLAN_TERMINAL_STATUSES = frozenset(
    {
        "triggered",
        "expired",
        "cancelled",
        "completed",
        "failed",
        "replaced",
    }
)


class SystemEventRow(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    source: Literal[
        "orchestrator",
        "news_pipeline",
        "signal_refresh",
        "debate_graph",
        "risk",
        "broker",
        "telegram",
        "dashboard",
    ]
    event_type: Literal[
        "heartbeat",
        "trigger",
        "debate_started",
        "debate_completed",
        "risk_veto",
        "order_submitted",
        "fill",
        "exit",
        "kill_switch",
        "alert",
        "command",
        "fallback",
        "error",
        "pending_action",
        "monitor_plan",
        "monitor_sample",
    ]
    level: Literal["info", "warning", "error"] = "info"
    symbol: str | None = None
    debate_id: str | None = None
    trade_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    payload: dict[str, Any] = Field(default_factory=dict)


class ServiceHeartbeatRow(BaseModel):
    service: str
    status: Literal["ok", "degraded", "stopped"]
    last_seen_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    payload: dict[str, Any] = Field(default_factory=dict)


class PortfolioSnapshotRow(BaseModel):
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    cash: float
    equity: float
    realized_pnl: float
    unrealized_pnl: float
    day_pnl: float
    open_positions: int
    gross_exposure: float
    net_exposure: float
    payload: dict[str, Any] = Field(default_factory=dict)


class NewsAnalysisRunRow(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    headline_id: str
    stage: Literal["finbert_filter", "gemini_deep_pass", "groq_gate", "ollama_triage"]
    model: str
    status: Literal["accepted", "rejected", "error"]
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    latency_ms: float | None = None
    input_payload: dict[str, Any] = Field(default_factory=dict)
    output_payload: dict[str, Any] = Field(default_factory=dict)


class SignalSnapshotRow(BaseModel):
    symbol: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    technical: dict[str, Any] | None = None
    sentiment: dict[str, Any] | None = None
    fundamentals: dict[str, Any] | None = None
    event_type: str | None = None
    last_price: float | None = None
    position_qty: int = 0
    last_brief_id: str | None = None
    last_debate_id: str | None = None
    trigger_state: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class PendingActionRow(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    origin_key: str
    symbol: str
    action_mode: Literal["recheck_trigger", "retry_decision"]
    status: Literal[
        "queued",
        "rechecking",
        "retrying",
        "filled",
        "hold",
        "vetoed",
        "no_decision",
        "exit_filled",
        "expired",
        "cancelled",
        "failed",
        "debate_limit",
    ]
    trigger_kind: str | None = None
    headline_id: str | None = None
    debate_id: str | None = None
    trade_id: str | None = None
    next_check_at: datetime | None = None
    attempt_count: int = 0
    last_error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    resolved_at: datetime | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class MonitorPlanRow(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    symbol: str
    objective: str
    status: Literal["active", "paused", "triggered", "expired", "cancelled", "completed", "failed", "replaced"]
    trigger_kind: str | None = None
    headline_id: str | None = None
    source_debate_id: str | None = None
    follow_up_debate_id: str | None = None
    base_cadence_seconds: int = Field(default=30, ge=15)
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime
    next_check_at: datetime | None = None
    last_polled_at: datetime | None = None
    triggered_at: datetime | None = None
    reason: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class MonitorSampleRow(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    monitor_plan_id: str
    symbol: str
    datapoint_name: str
    sampled_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    payload: dict[str, Any] = Field(default_factory=dict)


def _json_default(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return str(value)


def _ensure_parent_dirs() -> None:
    settings.data_dir_path.mkdir(parents=True, exist_ok=True)
    settings.cache_dir_path.mkdir(parents=True, exist_ok=True)


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA journal_mode=WAL;")
        connection.execute("PRAGMA synchronous=NORMAL;")
        connection.execute("PRAGMA busy_timeout=5000;")
    except sqlite3.DatabaseError:
        pass
    return connection


def _db_path_for_table(table: str) -> Path:
    if table in TRADES_TABLES:
        return settings.trades_db_path
    if table in NEWS_TABLES:
        return settings.news_db_path
    raise KeyError(f"Unknown SQLite table {table!r}.")


def init_db() -> tuple[Path, Path]:
    _ensure_parent_dirs()
    with closing(_connect(settings.trades_db_path)) as trades_db:
        trades_db.executescript(
            """
            CREATE TABLE IF NOT EXISTS trades (
                id TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                price REAL NOT NULL,
                brokerage REAL DEFAULT 0,
                timestamp TEXT NOT NULL,
                mode TEXT NOT NULL,
                debate_id TEXT,
                payload TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_trades_symbol_timestamp ON trades(symbol, timestamp DESC);
            CREATE INDEX IF NOT EXISTS idx_trades_debate_timestamp ON trades(debate_id, timestamp DESC);

            CREATE TABLE IF NOT EXISTS positions (
                symbol TEXT PRIMARY KEY,
                quantity INTEGER NOT NULL,
                average_price REAL,
                updated_at TEXT NOT NULL,
                payload TEXT
            );

            CREATE TABLE IF NOT EXISTS debates (
                id TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_debates_symbol_created_at ON debates(symbol, created_at DESC);

            CREATE TABLE IF NOT EXISTS tool_calls (
                id TEXT PRIMARY KEY,
                debate_id TEXT,
                name TEXT NOT NULL,
                called_at TEXT NOT NULL,
                payload TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_tool_calls_name_called_at ON tool_calls(name, called_at DESC);
            CREATE INDEX IF NOT EXISTS idx_tool_calls_debate_called_at ON tool_calls(debate_id, called_at DESC);

            CREATE TABLE IF NOT EXISTS system_events (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                event_type TEXT NOT NULL,
                level TEXT NOT NULL,
                symbol TEXT,
                debate_id TEXT,
                trade_id TEXT,
                created_at TEXT NOT NULL,
                payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_system_events_created_at ON system_events(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_system_events_symbol_created_at ON system_events(symbol, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_system_events_debate_created_at ON system_events(debate_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_system_events_trade_created_at ON system_events(trade_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_system_events_source_created_at ON system_events(source, created_at DESC);

            CREATE TABLE IF NOT EXISTS service_heartbeats (
                service TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                payload TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS portfolio_snapshots (
                timestamp TEXT PRIMARY KEY,
                cash REAL NOT NULL,
                equity REAL NOT NULL,
                realized_pnl REAL NOT NULL,
                unrealized_pnl REAL NOT NULL,
                day_pnl REAL NOT NULL,
                open_positions INTEGER NOT NULL,
                gross_exposure REAL NOT NULL,
                net_exposure REAL NOT NULL,
                payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_portfolio_snapshots_timestamp ON portfolio_snapshots(timestamp DESC);

            CREATE TABLE IF NOT EXISTS signal_snapshots (
                symbol TEXT NOT NULL,
                generated_at TEXT NOT NULL,
                technical TEXT,
                sentiment TEXT,
                fundamentals TEXT,
                event_type TEXT,
                last_price REAL,
                position_qty INTEGER NOT NULL,
                last_brief_id TEXT,
                last_debate_id TEXT,
                trigger_state TEXT,
                payload TEXT NOT NULL,
                PRIMARY KEY (symbol, generated_at)
            );
            CREATE INDEX IF NOT EXISTS idx_signal_snapshots_symbol_generated_at
                ON signal_snapshots(symbol, generated_at DESC);

            CREATE TABLE IF NOT EXISTS pending_actions (
                id TEXT PRIMARY KEY,
                origin_key TEXT NOT NULL UNIQUE,
                symbol TEXT NOT NULL,
                action_mode TEXT NOT NULL,
                status TEXT NOT NULL,
                trigger_kind TEXT,
                headline_id TEXT,
                debate_id TEXT,
                trade_id TEXT,
                next_check_at TEXT,
                attempt_count INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                resolved_at TEXT,
                payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_pending_actions_status_next_check_at
                ON pending_actions(status, next_check_at ASC);
            CREATE INDEX IF NOT EXISTS idx_pending_actions_symbol_updated_at
                ON pending_actions(symbol, updated_at DESC);
            CREATE INDEX IF NOT EXISTS idx_pending_actions_headline_updated_at
                ON pending_actions(headline_id, updated_at DESC);

            CREATE TABLE IF NOT EXISTS monitor_plans (
                id TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                objective TEXT NOT NULL,
                status TEXT NOT NULL,
                trigger_kind TEXT,
                headline_id TEXT,
                source_debate_id TEXT,
                follow_up_debate_id TEXT,
                base_cadence_seconds INTEGER NOT NULL,
                started_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                next_check_at TEXT,
                last_polled_at TEXT,
                triggered_at TEXT,
                reason TEXT,
                payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_monitor_plans_symbol_started_at
                ON monitor_plans(symbol, started_at DESC);
            CREATE INDEX IF NOT EXISTS idx_monitor_plans_status_next_check_at
                ON monitor_plans(status, next_check_at ASC);

            CREATE TABLE IF NOT EXISTS monitor_samples (
                id TEXT PRIMARY KEY,
                monitor_plan_id TEXT NOT NULL,
                symbol TEXT NOT NULL,
                datapoint_name TEXT NOT NULL,
                sampled_at TEXT NOT NULL,
                payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_monitor_samples_plan_sampled_at
                ON monitor_samples(monitor_plan_id, sampled_at DESC);
            CREATE INDEX IF NOT EXISTS idx_monitor_samples_symbol_sampled_at
                ON monitor_samples(symbol, sampled_at DESC);
            """
        )
        trades_db.commit()

    with closing(_connect(settings.news_db_path)) as news_db:
        news_db.executescript(
            """
            CREATE TABLE IF NOT EXISTS news_raw (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                url TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                body TEXT,
                fetched_at TEXT NOT NULL,
                processed_at TEXT,
                payload TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_news_raw_processed_at ON news_raw(processed_at);
            CREATE INDEX IF NOT EXISTS idx_news_raw_fetched_at ON news_raw(fetched_at DESC);

            CREATE TABLE IF NOT EXISTS news_briefs (
                headline_id TEXT PRIMARY KEY,
                tickers TEXT NOT NULL,
                event_type TEXT NOT NULL,
                direction TEXT NOT NULL,
                magnitude INTEGER NOT NULL,
                time_sensitivity TEXT NOT NULL,
                rationale TEXT NOT NULL,
                counter_considerations TEXT NOT NULL,
                generated_at TEXT NOT NULL,
                payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_news_briefs_generated_at ON news_briefs(generated_at DESC);

            CREATE TABLE IF NOT EXISTS news_analysis_runs (
                id TEXT PRIMARY KEY,
                headline_id TEXT NOT NULL,
                stage TEXT NOT NULL,
                model TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                latency_ms REAL,
                input_payload TEXT NOT NULL,
                output_payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_news_analysis_runs_headline_stage_created_at
                ON news_analysis_runs(headline_id, stage, created_at DESC);
            """
        )
        news_db.commit()
    return settings.trades_db_path, settings.news_db_path


def table_exists(table: str) -> bool:
    init_db()
    database = _db_path_for_table(table)
    with closing(_connect(database)) as connection:
        row = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone()
    return row is not None


def insert_raw_headlines(headlines: Iterable[dict[str, Any]]) -> int:
    init_db()
    inserted = 0
    with closing(_connect(settings.news_db_path)) as connection:
        for headline in headlines:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO news_raw (
                    id, source, url, title, body, fetched_at, processed_at, payload
                ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?)
                """,
                (
                    headline["id"],
                    headline["source"],
                    headline["url"],
                    headline["title"],
                    headline.get("body"),
                    headline["fetched_at"],
                    json.dumps(headline, default=_json_default),
                ),
            )
            inserted += int(cursor.rowcount > 0)
        connection.commit()
    return inserted


def fetch_pending_headlines(limit: int = 50) -> list[dict[str, Any]]:
    init_db()
    with closing(_connect(settings.news_db_path)) as connection:
        rows = connection.execute(
            """
            SELECT payload
            FROM news_raw
            WHERE processed_at IS NULL
            ORDER BY fetched_at ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [json.loads(row["payload"]) for row in rows]


def fetch_raw_headline(headline_id: str) -> dict[str, Any] | None:
    init_db()
    with closing(_connect(settings.news_db_path)) as connection:
        row = connection.execute("SELECT payload FROM news_raw WHERE id = ?", (headline_id,)).fetchone()
    if row is None:
        return None
    return json.loads(row["payload"])


def list_raw_headlines(*, limit: int | None = None) -> list[dict[str, Any]]:
    init_db()
    query = "SELECT payload FROM news_raw ORDER BY fetched_at DESC"
    params: tuple[Any, ...] = ()
    if limit is not None:
        query += " LIMIT ?"
        params = (limit,)
    with closing(_connect(settings.news_db_path)) as connection:
        rows = connection.execute(query, params).fetchall()
    return [json.loads(row["payload"]) for row in rows]


def mark_headline_processed(headline_id: str, *, processed_at: datetime | None = None) -> None:
    init_db()
    timestamp = (processed_at or datetime.now(UTC)).isoformat()
    with closing(_connect(settings.news_db_path)) as connection:
        connection.execute(
            "UPDATE news_raw SET processed_at = ? WHERE id = ?",
            (timestamp, headline_id),
        )
        connection.commit()


def insert_news_brief(brief: dict[str, Any]) -> None:
    init_db()
    with closing(_connect(settings.news_db_path)) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO news_briefs (
                headline_id, tickers, event_type, direction, magnitude,
                time_sensitivity, rationale, counter_considerations,
                generated_at, payload
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                brief["headline_id"],
                json.dumps(brief["tickers"]),
                brief["event_type"],
                brief["direction"],
                brief["magnitude"],
                brief["time_sensitivity"],
                brief["rationale"],
                brief["counter_considerations"],
                brief["generated_at"],
                json.dumps(brief, default=_json_default),
            ),
        )
        connection.commit()


def fetch_news_brief(headline_id: str) -> dict[str, Any] | None:
    init_db()
    with closing(_connect(settings.news_db_path)) as connection:
        row = connection.execute(
            "SELECT payload FROM news_briefs WHERE headline_id = ?",
            (headline_id,),
        ).fetchone()
    if row is None:
        return None
    return json.loads(row["payload"])


def fetch_news_briefs(
    *,
    symbol: str | None = None,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    init_db()
    query = ["SELECT payload FROM news_briefs WHERE 1=1"]
    params: list[Any] = []
    if start_at is not None:
        query.append("AND generated_at >= ?")
        params.append(start_at.isoformat())
    if end_at is not None:
        query.append("AND generated_at <= ?")
        params.append(end_at.isoformat())
    query.append("ORDER BY generated_at DESC")
    if limit is not None:
        query.append("LIMIT ?")
        params.append(limit)

    with closing(_connect(settings.news_db_path)) as connection:
        rows = connection.execute(" ".join(query), params).fetchall()

    payloads = [json.loads(row["payload"]) for row in rows]
    if symbol is None:
        return payloads

    normalized = symbol.upper()
    return [
        payload
        for payload in payloads
        if normalized in {ticker.upper() for ticker in payload.get("tickers", [])}
    ]


def list_news_briefs() -> list[dict[str, Any]]:
    init_db()
    with closing(_connect(settings.news_db_path)) as connection:
        rows = connection.execute("SELECT payload FROM news_briefs ORDER BY generated_at ASC").fetchall()
    return [json.loads(row["payload"]) for row in rows]


def insert_news_analysis_run(run: NewsAnalysisRunRow | dict[str, Any]) -> NewsAnalysisRunRow:
    init_db()
    row = run if isinstance(run, NewsAnalysisRunRow) else NewsAnalysisRunRow.model_validate(run)
    with closing(_connect(settings.news_db_path)) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO news_analysis_runs (
                id, headline_id, stage, model, status, created_at, latency_ms, input_payload, output_payload
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row.id,
                row.headline_id,
                row.stage,
                row.model,
                row.status,
                row.created_at.isoformat(),
                row.latency_ms,
                json.dumps(row.input_payload, default=_json_default),
                json.dumps(row.output_payload, default=_json_default),
            ),
        )
        connection.commit()
    return row


def list_news_analysis_runs(
    *,
    headline_id: str | None = None,
    stage: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    init_db()
    query = ["SELECT * FROM news_analysis_runs WHERE 1=1"]
    params: list[Any] = []
    if headline_id is not None:
        query.append("AND headline_id = ?")
        params.append(headline_id)
    if stage is not None:
        query.append("AND stage = ?")
        params.append(stage)
    query.append("ORDER BY created_at ASC")
    if limit is not None:
        query.append("LIMIT ?")
        params.append(limit)
    with closing(_connect(settings.news_db_path)) as connection:
        rows = connection.execute(" ".join(query), params).fetchall()
    return [
        {
            "id": row["id"],
            "headline_id": row["headline_id"],
            "stage": row["stage"],
            "model": row["model"],
            "status": row["status"],
            "created_at": row["created_at"],
            "latency_ms": row["latency_ms"],
            "input_payload": json.loads(row["input_payload"]),
            "output_payload": json.loads(row["output_payload"]),
        }
        for row in rows
    ]


def insert_tool_call(
    *,
    tool_id: str,
    debate_id: str | None,
    name: str,
    called_at: datetime | None = None,
    payload: dict[str, Any],
) -> None:
    init_db()
    with closing(_connect(settings.trades_db_path)) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO tool_calls (id, debate_id, name, called_at, payload)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                tool_id,
                debate_id,
                name,
                (called_at or datetime.now(UTC)).isoformat(),
                json.dumps(payload, default=_json_default),
            ),
        )
        connection.commit()


def insert_trade(payload: dict[str, Any]) -> None:
    init_db()
    with closing(_connect(settings.trades_db_path)) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO trades (
                id, symbol, side, quantity, price, brokerage, timestamp, mode, debate_id, payload
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload["id"],
                str(payload["symbol"]).upper(),
                payload["side"],
                int(payload["quantity"]),
                float(payload["price"]),
                float(payload.get("brokerage", 0.0)),
                payload["timestamp"],
                payload["mode"],
                payload.get("debate_id"),
                json.dumps(payload, default=_json_default),
            ),
        )
        connection.commit()


def list_trades(*, symbol: str | None = None, limit: int | None = None) -> list[dict[str, Any]]:
    init_db()
    query = ["SELECT payload FROM trades WHERE 1=1"]
    params: list[Any] = []
    if symbol is not None:
        query.append("AND symbol = ?")
        params.append(symbol.upper())
    query.append("ORDER BY timestamp ASC")
    if limit is not None:
        query.append("LIMIT ?")
        params.append(limit)
    with closing(_connect(settings.trades_db_path)) as connection:
        rows = connection.execute(" ".join(query), params).fetchall()
    return [json.loads(row["payload"]) for row in rows]


def fetch_last_trade() -> dict[str, Any] | None:
    init_db()
    with closing(_connect(settings.trades_db_path)) as connection:
        row = connection.execute("SELECT payload FROM trades ORDER BY timestamp DESC LIMIT 1").fetchone()
    if row is None:
        return None
    return json.loads(row["payload"])


def upsert_position(
    *,
    symbol: str,
    quantity: int,
    average_price: float | None,
    payload: dict[str, Any],
    updated_at: datetime | None = None,
) -> None:
    init_db()
    timestamp = (updated_at or datetime.now(UTC)).isoformat()
    with closing(_connect(settings.trades_db_path)) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO positions (symbol, quantity, average_price, updated_at, payload)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                symbol.upper(),
                int(quantity),
                float(average_price) if average_price is not None else None,
                timestamp,
                json.dumps(payload, default=_json_default),
            ),
        )
        connection.commit()


def delete_position(symbol: str) -> None:
    init_db()
    with closing(_connect(settings.trades_db_path)) as connection:
        connection.execute("DELETE FROM positions WHERE symbol = ?", (symbol.upper(),))
        connection.commit()


def list_positions() -> list[dict[str, Any]]:
    init_db()
    with closing(_connect(settings.trades_db_path)) as connection:
        rows = connection.execute("SELECT payload FROM positions ORDER BY symbol ASC").fetchall()
    return [json.loads(row["payload"]) for row in rows]


def upsert_debate(
    *,
    debate_id: str,
    symbol: str,
    payload: dict[str, Any],
    created_at: datetime | None = None,
) -> None:
    init_db()
    timestamp = (created_at or datetime.now(UTC)).isoformat()
    with closing(_connect(settings.trades_db_path)) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO debates (id, symbol, created_at, payload)
            VALUES (?, ?, ?, ?)
            """,
            (
                debate_id,
                symbol.upper(),
                timestamp,
                json.dumps(payload, default=_json_default),
            ),
        )
        connection.commit()


def fetch_debate(debate_id: str) -> dict[str, Any] | None:
    init_db()
    with closing(_connect(settings.trades_db_path)) as connection:
        row = connection.execute("SELECT payload FROM debates WHERE id = ?", (debate_id,)).fetchone()
    if row is None:
        return None
    return json.loads(row["payload"])


def count_debates_for_day(trade_day: date) -> int:
    init_db()
    start_local = datetime.combine(trade_day, datetime.min.time(), tzinfo=IST)
    end_local = start_local + timedelta(days=1)
    start = start_local.astimezone(UTC)
    end = end_local.astimezone(UTC)
    with closing(_connect(settings.trades_db_path)) as connection:
        row = connection.execute(
            """
            SELECT COUNT(*) AS count
            FROM debates
            WHERE created_at >= ? AND created_at < ?
            """,
            (start.isoformat(), end.isoformat()),
        ).fetchone()
    return int(row["count"]) if row is not None else 0


def list_debates(
    *,
    status: str | None = None,
    created_after: datetime | None = None,
    created_before: datetime | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    init_db()
    query = ["SELECT payload, created_at FROM debates WHERE 1=1"]
    params: list[Any] = []
    if created_after is not None:
        query.append("AND created_at >= ?")
        params.append(created_after.isoformat())
    if created_before is not None:
        query.append("AND created_at < ?")
        params.append(created_before.isoformat())
    query.append("ORDER BY created_at DESC LIMIT ?")
    params.append(limit)
    with closing(_connect(settings.trades_db_path)) as connection:
        rows = connection.execute(" ".join(query), params).fetchall()
    results: list[dict[str, Any]] = []
    for row in rows:
        payload = json.loads(row["payload"])
        if status is not None and payload.get("status") != status:
            continue
        results.append(payload)
    return results


def list_tool_calls(*, debate_id: str | None = None) -> list[dict[str, Any]]:
    init_db()
    query = ["SELECT payload FROM tool_calls WHERE 1=1"]
    params: list[Any] = []
    if debate_id is not None:
        query.append("AND debate_id = ?")
        params.append(debate_id)
    query.append("ORDER BY called_at ASC")
    with closing(_connect(settings.trades_db_path)) as connection:
        rows = connection.execute(" ".join(query), params).fetchall()
    return [json.loads(row["payload"]) for row in rows]


def insert_system_event(event: SystemEventRow | dict[str, Any]) -> SystemEventRow:
    init_db()
    row = event if isinstance(event, SystemEventRow) else SystemEventRow.model_validate(event)
    with closing(_connect(settings.trades_db_path)) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO system_events (
                id, source, event_type, level, symbol, debate_id, trade_id, created_at, payload
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row.id,
                row.source,
                row.event_type,
                row.level,
                row.symbol.upper() if row.symbol else None,
                row.debate_id,
                row.trade_id,
                row.created_at.isoformat(),
                json.dumps(row.payload, default=_json_default),
            ),
        )
        connection.commit()
    return row


def list_system_events(
    *,
    source: str | None = None,
    event_type: str | None = None,
    level: str | None = None,
    symbol: str | None = None,
    debate_id: str | None = None,
    trade_id: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    init_db()
    query = ["SELECT * FROM system_events WHERE 1=1"]
    params: list[Any] = []
    if source is not None:
        query.append("AND source = ?")
        params.append(source)
    if event_type is not None:
        query.append("AND event_type = ?")
        params.append(event_type)
    if level is not None:
        query.append("AND level = ?")
        params.append(level)
    if symbol is not None:
        query.append("AND symbol = ?")
        params.append(symbol.upper())
    if debate_id is not None:
        query.append("AND debate_id = ?")
        params.append(debate_id)
    if trade_id is not None:
        query.append("AND trade_id = ?")
        params.append(trade_id)
    query.append("ORDER BY created_at DESC")
    if limit is not None:
        query.append("LIMIT ?")
        params.append(limit)
    with closing(_connect(settings.trades_db_path)) as connection:
        rows = connection.execute(" ".join(query), params).fetchall()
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
            "payload": json.loads(row["payload"]),
        }
        for row in rows
    ]


def upsert_service_heartbeat(heartbeat: ServiceHeartbeatRow | dict[str, Any]) -> ServiceHeartbeatRow:
    init_db()
    row = heartbeat if isinstance(heartbeat, ServiceHeartbeatRow) else ServiceHeartbeatRow.model_validate(heartbeat)
    with closing(_connect(settings.trades_db_path)) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO service_heartbeats (service, status, last_seen_at, payload)
            VALUES (?, ?, ?, ?)
            """,
            (
                row.service,
                row.status,
                row.last_seen_at.isoformat(),
                json.dumps(row.payload, default=_json_default),
            ),
        )
        connection.commit()
    return row


def list_service_heartbeats() -> list[dict[str, Any]]:
    init_db()
    with closing(_connect(settings.trades_db_path)) as connection:
        rows = connection.execute("SELECT * FROM service_heartbeats ORDER BY service ASC").fetchall()
    return [
        {
            "service": row["service"],
            "status": row["status"],
            "last_seen_at": row["last_seen_at"],
            "payload": json.loads(row["payload"]),
        }
        for row in rows
    ]


def insert_portfolio_snapshot(snapshot: PortfolioSnapshotRow | dict[str, Any]) -> PortfolioSnapshotRow:
    init_db()
    row = snapshot if isinstance(snapshot, PortfolioSnapshotRow) else PortfolioSnapshotRow.model_validate(snapshot)
    with closing(_connect(settings.trades_db_path)) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO portfolio_snapshots (
                timestamp, cash, equity, realized_pnl, unrealized_pnl, day_pnl, open_positions,
                gross_exposure, net_exposure, payload
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row.timestamp.isoformat(),
                row.cash,
                row.equity,
                row.realized_pnl,
                row.unrealized_pnl,
                row.day_pnl,
                row.open_positions,
                row.gross_exposure,
                row.net_exposure,
                json.dumps(row.payload, default=_json_default),
            ),
        )
        connection.commit()
    return row


def list_portfolio_snapshots(limit: int | None = None) -> list[dict[str, Any]]:
    init_db()
    query = "SELECT * FROM portfolio_snapshots ORDER BY timestamp ASC"
    params: tuple[Any, ...] = ()
    if limit is not None:
        query += " LIMIT ?"
        params = (limit,)
    with closing(_connect(settings.trades_db_path)) as connection:
        rows = connection.execute(query, params).fetchall()
    return [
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
            "payload": json.loads(row["payload"]),
        }
        for row in rows
    ]


def upsert_signal_snapshot(snapshot: SignalSnapshotRow | dict[str, Any]) -> SignalSnapshotRow:
    init_db()
    row = snapshot if isinstance(snapshot, SignalSnapshotRow) else SignalSnapshotRow.model_validate(snapshot)
    with closing(_connect(settings.trades_db_path)) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO signal_snapshots (
                symbol, generated_at, technical, sentiment, fundamentals, event_type, last_price,
                position_qty, last_brief_id, last_debate_id, trigger_state, payload
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row.symbol.upper(),
                row.generated_at.isoformat(),
                json.dumps(row.technical, default=_json_default) if row.technical is not None else None,
                json.dumps(row.sentiment, default=_json_default) if row.sentiment is not None else None,
                json.dumps(row.fundamentals, default=_json_default) if row.fundamentals is not None else None,
                row.event_type,
                row.last_price,
                row.position_qty,
                row.last_brief_id,
                row.last_debate_id,
                row.trigger_state,
                json.dumps(row.payload, default=_json_default),
            ),
        )
        connection.commit()
    return row


def list_signal_snapshots(*, symbol: str | None = None, limit: int | None = None) -> list[dict[str, Any]]:
    init_db()
    query = ["SELECT * FROM signal_snapshots WHERE 1=1"]
    params: list[Any] = []
    if symbol is not None:
        query.append("AND symbol = ?")
        params.append(symbol.upper())
    query.append("ORDER BY generated_at DESC")
    if limit is not None:
        query.append("LIMIT ?")
        params.append(limit)
    with closing(_connect(settings.trades_db_path)) as connection:
        rows = connection.execute(" ".join(query), params).fetchall()
    return [
        {
            "symbol": row["symbol"],
            "generated_at": row["generated_at"],
            "technical": json.loads(row["technical"]) if row["technical"] else None,
            "sentiment": json.loads(row["sentiment"]) if row["sentiment"] else None,
            "fundamentals": json.loads(row["fundamentals"]) if row["fundamentals"] else None,
            "event_type": row["event_type"],
            "last_price": row["last_price"],
            "position_qty": row["position_qty"],
            "last_brief_id": row["last_brief_id"],
            "last_debate_id": row["last_debate_id"],
            "trigger_state": row["trigger_state"],
            "payload": json.loads(row["payload"]),
        }
        for row in rows
    ]


def fetch_latest_signal_snapshot(symbol: str) -> dict[str, Any] | None:
    snapshots = list_signal_snapshots(symbol=symbol, limit=1)
    if not snapshots:
        return None
    return snapshots[0]


def upsert_pending_action(action: PendingActionRow | dict[str, Any]) -> PendingActionRow:
    init_db()
    row = action if isinstance(action, PendingActionRow) else PendingActionRow.model_validate(action)
    with closing(_connect(settings.trades_db_path)) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO pending_actions (
                id, origin_key, symbol, action_mode, status, trigger_kind, headline_id, debate_id, trade_id,
                next_check_at, attempt_count, last_error, created_at, updated_at, resolved_at, payload
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row.id,
                row.origin_key,
                row.symbol.upper(),
                row.action_mode,
                row.status,
                row.trigger_kind,
                row.headline_id,
                row.debate_id,
                row.trade_id,
                row.next_check_at.isoformat() if row.next_check_at is not None else None,
                row.attempt_count,
                row.last_error,
                row.created_at.isoformat(),
                row.updated_at.isoformat(),
                row.resolved_at.isoformat() if row.resolved_at is not None else None,
                json.dumps(row.payload, default=_json_default),
            ),
        )
        connection.commit()
    return row


def _pending_action_payload(row: sqlite3.Row) -> dict[str, Any]:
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
        "payload": json.loads(row["payload"]),
    }


def fetch_pending_action(action_id: str) -> dict[str, Any] | None:
    init_db()
    with closing(_connect(settings.trades_db_path)) as connection:
        row = connection.execute(
            "SELECT * FROM pending_actions WHERE id = ?",
            (action_id,),
        ).fetchone()
    if row is None:
        return None
    return _pending_action_payload(row)


def fetch_pending_action_by_origin(origin_key: str) -> dict[str, Any] | None:
    init_db()
    with closing(_connect(settings.trades_db_path)) as connection:
        row = connection.execute(
            "SELECT * FROM pending_actions WHERE origin_key = ?",
            (origin_key,),
        ).fetchone()
    if row is None:
        return None
    return _pending_action_payload(row)


def list_pending_actions(
    *,
    status: str | Sequence[str] | None = None,
    symbol: str | None = None,
    headline_id: str | None = None,
    debate_id: str | None = None,
    trade_id: str | None = None,
    unresolved_only: bool = False,
    due_before: datetime | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    init_db()
    query = ["SELECT * FROM pending_actions WHERE 1=1"]
    params: list[Any] = []
    if unresolved_only:
        placeholders = ", ".join("?" for _ in PENDING_ACTION_TERMINAL_STATUSES)
        query.append(f"AND status NOT IN ({placeholders})")
        params.extend(sorted(PENDING_ACTION_TERMINAL_STATUSES))
    if status is not None:
        if isinstance(status, str):
            query.append("AND status = ?")
            params.append(status)
        else:
            statuses = list(status)
            placeholders = ", ".join("?" for _ in statuses)
            query.append(f"AND status IN ({placeholders})")
            params.extend(statuses)
    if symbol is not None:
        query.append("AND symbol = ?")
        params.append(symbol.upper())
    if headline_id is not None:
        query.append("AND headline_id = ?")
        params.append(headline_id)
    if debate_id is not None:
        query.append("AND debate_id = ?")
        params.append(debate_id)
    if trade_id is not None:
        query.append("AND trade_id = ?")
        params.append(trade_id)
    if due_before is not None:
        query.append("AND next_check_at IS NOT NULL AND next_check_at <= ?")
        params.append(due_before.isoformat())
    if due_before is not None:
        query.append("ORDER BY next_check_at ASC, updated_at ASC")
    else:
        query.append("ORDER BY updated_at DESC")
    if limit is not None:
        query.append("LIMIT ?")
        params.append(limit)
    with closing(_connect(settings.trades_db_path)) as connection:
        rows = connection.execute(" ".join(query), params).fetchall()
    return [_pending_action_payload(row) for row in rows]


def count_pending_actions(*, unresolved_only: bool = False) -> int:
    init_db()
    query = ["SELECT COUNT(*) AS count FROM pending_actions WHERE 1=1"]
    params: list[Any] = []
    if unresolved_only:
        placeholders = ", ".join("?" for _ in PENDING_ACTION_TERMINAL_STATUSES)
        query.append(f"AND status NOT IN ({placeholders})")
        params.extend(sorted(PENDING_ACTION_TERMINAL_STATUSES))
    with closing(_connect(settings.trades_db_path)) as connection:
        row = connection.execute(" ".join(query), params).fetchone()
    return int(row["count"]) if row is not None else 0


def upsert_monitor_plan(plan: MonitorPlanRow | dict[str, Any]) -> MonitorPlanRow:
    init_db()
    row = plan if isinstance(plan, MonitorPlanRow) else MonitorPlanRow.model_validate(plan)
    with closing(_connect(settings.trades_db_path)) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO monitor_plans (
                id, symbol, objective, status, trigger_kind, headline_id, source_debate_id, follow_up_debate_id,
                base_cadence_seconds, started_at, expires_at, next_check_at, last_polled_at, triggered_at, reason, payload
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row.id,
                row.symbol.upper(),
                row.objective,
                row.status,
                row.trigger_kind,
                row.headline_id,
                row.source_debate_id,
                row.follow_up_debate_id,
                row.base_cadence_seconds,
                row.started_at.isoformat(),
                row.expires_at.isoformat(),
                row.next_check_at.isoformat() if row.next_check_at is not None else None,
                row.last_polled_at.isoformat() if row.last_polled_at is not None else None,
                row.triggered_at.isoformat() if row.triggered_at is not None else None,
                row.reason,
                json.dumps(row.payload, default=_json_default),
            ),
        )
        connection.commit()
    return row


def _monitor_plan_payload(row: sqlite3.Row) -> dict[str, Any]:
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
        "payload": json.loads(row["payload"]),
    }


def fetch_monitor_plan(plan_id: str) -> dict[str, Any] | None:
    init_db()
    with closing(_connect(settings.trades_db_path)) as connection:
        row = connection.execute("SELECT * FROM monitor_plans WHERE id = ?", (plan_id,)).fetchone()
    if row is None:
        return None
    return _monitor_plan_payload(row)


def fetch_active_monitor_plan(symbol: str) -> dict[str, Any] | None:
    plans = list_monitor_plans(symbol=symbol, active_only=True, limit=1)
    if not plans:
        return None
    return plans[0]


def list_monitor_plans(
    *,
    symbol: str | None = None,
    headline_id: str | None = None,
    debate_id: str | None = None,
    active_only: bool = False,
    unresolved_only: bool = False,
    due_before: datetime | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    init_db()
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
    elif unresolved_only:
        placeholders = ", ".join("?" for _ in MONITOR_PLAN_TERMINAL_STATUSES)
        query.append(f"AND status NOT IN ({placeholders})")
        params.extend(sorted(MONITOR_PLAN_TERMINAL_STATUSES))
    if due_before is not None:
        query.append("AND status = 'active' AND next_check_at IS NOT NULL AND next_check_at <= ?")
        params.append(due_before.isoformat())
        query.append("ORDER BY next_check_at ASC, started_at ASC")
    else:
        query.append("ORDER BY started_at DESC")
    if limit is not None:
        query.append("LIMIT ?")
        params.append(limit)
    with closing(_connect(settings.trades_db_path)) as connection:
        rows = connection.execute(" ".join(query), params).fetchall()
    return [_monitor_plan_payload(row) for row in rows]


def count_monitor_plans(*, active_only: bool = False) -> int:
    init_db()
    query = ["SELECT COUNT(*) AS count FROM monitor_plans WHERE 1=1"]
    if active_only:
        query.append("AND status IN ('active', 'paused')")
    with closing(_connect(settings.trades_db_path)) as connection:
        row = connection.execute(" ".join(query)).fetchone()
    return int(row["count"]) if row is not None else 0


def insert_monitor_sample(sample: MonitorSampleRow | dict[str, Any]) -> MonitorSampleRow:
    init_db()
    row = sample if isinstance(sample, MonitorSampleRow) else MonitorSampleRow.model_validate(sample)
    with closing(_connect(settings.trades_db_path)) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO monitor_samples (
                id, monitor_plan_id, symbol, datapoint_name, sampled_at, payload
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                row.id,
                row.monitor_plan_id,
                row.symbol.upper(),
                row.datapoint_name,
                row.sampled_at.isoformat(),
                json.dumps(row.payload, default=_json_default),
            ),
        )
        connection.commit()
    return row


def _monitor_sample_payload(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "monitor_plan_id": row["monitor_plan_id"],
        "symbol": row["symbol"],
        "datapoint_name": row["datapoint_name"],
        "sampled_at": row["sampled_at"],
        "payload": json.loads(row["payload"]),
    }


def list_monitor_samples(
    *,
    monitor_plan_id: str | None = None,
    symbol: str | None = None,
    datapoint_name: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    init_db()
    query = ["SELECT * FROM monitor_samples WHERE 1=1"]
    params: list[Any] = []
    if monitor_plan_id is not None:
        query.append("AND monitor_plan_id = ?")
        params.append(monitor_plan_id)
    if symbol is not None:
        query.append("AND symbol = ?")
        params.append(symbol.upper())
    if datapoint_name is not None:
        query.append("AND datapoint_name = ?")
        params.append(datapoint_name)
    query.append("ORDER BY sampled_at DESC")
    if limit is not None:
        query.append("LIMIT ?")
        params.append(limit)
    with closing(_connect(settings.trades_db_path)) as connection:
        rows = connection.execute(" ".join(query), params).fetchall()
    return [_monitor_sample_payload(row) for row in rows]


def count_rows(table: str) -> int:
    init_db()
    database = _db_path_for_table(table)
    with closing(_connect(database)) as connection:
        row = connection.execute(f"SELECT COUNT(*) AS count FROM {table}").fetchone()
    return int(row["count"])


__all__ = [
    "IST",
    "MONITOR_PLAN_TERMINAL_STATUSES",
    "NEWS_TABLES",
    "PENDING_ACTION_TERMINAL_STATUSES",
    "TRADES_TABLES",
    "MonitorPlanRow",
    "MonitorSampleRow",
    "NewsAnalysisRunRow",
    "PendingActionRow",
    "PortfolioSnapshotRow",
    "ServiceHeartbeatRow",
    "SignalSnapshotRow",
    "SystemEventRow",
    "count_monitor_plans",
    "count_pending_actions",
    "count_debates_for_day",
    "count_rows",
    "delete_position",
    "fetch_debate",
    "fetch_last_trade",
    "fetch_latest_signal_snapshot",
    "fetch_monitor_plan",
    "fetch_news_brief",
    "fetch_news_briefs",
    "fetch_active_monitor_plan",
    "fetch_pending_action",
    "fetch_pending_action_by_origin",
    "fetch_pending_headlines",
    "fetch_raw_headline",
    "init_db",
    "insert_news_analysis_run",
    "insert_news_brief",
    "insert_monitor_sample",
    "insert_portfolio_snapshot",
    "insert_raw_headlines",
    "insert_system_event",
    "insert_tool_call",
    "insert_trade",
    "list_monitor_plans",
    "list_monitor_samples",
    "list_news_analysis_runs",
    "list_news_briefs",
    "list_portfolio_snapshots",
    "list_positions",
    "list_pending_actions",
    "list_raw_headlines",
    "list_service_heartbeats",
    "list_signal_snapshots",
    "list_system_events",
    "list_tool_calls",
    "list_trades",
    "mark_headline_processed",
    "table_exists",
    "upsert_debate",
    "upsert_monitor_plan",
    "upsert_pending_action",
    "upsert_position",
    "upsert_service_heartbeat",
    "upsert_signal_snapshot",
]
