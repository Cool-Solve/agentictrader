"""EventBus: polls SQLite tables for new rows and broadcasts SSE events to connected clients."""
from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from typing import Any

from src.dashboard.queries import connect


class EventBus:
    """Polls SQLite every `poll_seconds` and pushes new rows as SSE-ready dicts to subscriber queues."""

    def __init__(self, poll_seconds: float = 2.0, quote_poll_seconds: float = 5.0) -> None:
        self._poll_seconds = poll_seconds
        self._quote_poll_seconds = quote_poll_seconds
        self._subscribers: list[asyncio.Queue[dict[str, Any]]] = []
        self._task: asyncio.Task[None] | None = None
        self._quote_task: asyncio.Task[None] | None = None
        # High-water marks (ISO timestamp or rowid) per table.
        self._hwm_system_events: str = ""
        self._hwm_news_raw: str = ""
        self._hwm_news_analysis_runs: str = ""
        self._hwm_news_briefs: str = ""
        self._hwm_debates: dict[str, str] = {}  # debate_id -> payload hash
        self._hwm_portfolio_snapshots: str = ""
        self._hwm_signal_snapshots: dict[str, str] = {}  # symbol -> generated_at
        self._hwm_heartbeats: dict[str, str] = {}  # service -> last_seen_at
        self._hwm_quote_prices: dict[str, float] = {}  # symbol -> last_price

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self._subscribers.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers = [s for s in self._subscribers if s is not q]

    def _broadcast(self, event: dict[str, Any]) -> None:
        for q in self._subscribers:
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass  # drop if client is too slow

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._poll_loop())
        if self._quote_task is None or self._quote_task.done():
            self._quote_task = asyncio.create_task(self._quote_poll_loop())

    def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
        if self._quote_task and not self._quote_task.done():
            self._quote_task.cancel()

    async def _poll_loop(self) -> None:
        while True:
            try:
                self._poll_once()
            except Exception:
                pass  # don't crash the poll loop
            await asyncio.sleep(self._poll_seconds)

    async def _quote_poll_loop(self) -> None:
        while True:
            try:
                await self._poll_quotes()
            except Exception:
                pass
            await asyncio.sleep(self._quote_poll_seconds)

    async def _poll_quotes(self) -> None:
        from dashboard_v2.server.routers.quotes import fetch_quotes
        from dashboard_v2.server.routers.watchlist import get_effective_watchlist

        symbols = get_effective_watchlist()
        if not symbols:
            return
        with closing(connect()) as conn:
            quote_map = await fetch_quotes(symbols, conn)
        for symbol, quote in quote_map.items():
            last_price = quote.get("last_price")
            if last_price is None:
                continue
            try:
                last_price_f = float(last_price)
            except (TypeError, ValueError):
                continue
            prev = self._hwm_quote_prices.get(symbol)
            if prev is not None and abs(prev - last_price_f) < 1e-9:
                continue
            self._hwm_quote_prices[symbol] = last_price_f
            self._broadcast({
                "event": "quote_update",
                "data": {
                    "symbol": symbol,
                    "last_price": last_price_f,
                    "day_change_pct": quote.get("day_change_pct"),
                    "source": quote.get("source"),
                    "ts": quote.get("timestamp"),
                },
            })

    def broadcast_tool_cache(self, symbol: str, tool: str) -> None:
        self._broadcast({
            "event": "tool_cache_update",
            "data": {
                "symbol": symbol.upper(),
                "tool": tool,
                "ts": datetime.now(UTC).isoformat(),
            },
        })

    def _poll_once(self) -> None:
        with closing(connect()) as conn:
            self._poll_system_events(conn)
            self._poll_news_raw(conn)
            self._poll_news_analysis_runs(conn)
            self._poll_news_briefs(conn)
            self._poll_debates(conn)
            self._poll_portfolio_snapshots(conn)
            self._poll_signal_snapshots(conn)
            self._poll_heartbeats(conn)

    def _poll_system_events(self, conn: sqlite3.Connection) -> None:
        if self._hwm_system_events:
            rows = conn.execute(
                "SELECT * FROM system_events WHERE created_at > ? ORDER BY created_at ASC LIMIT 50",
                (self._hwm_system_events,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM system_events ORDER BY created_at DESC LIMIT 1"
            ).fetchall()
        for row in rows:
            self._hwm_system_events = row["created_at"]
            if self._hwm_system_events and rows == [rows[-1]]:
                break  # initial seed, don't broadcast
            self._broadcast({
                "event": "system_event",
                "data": {
                    "id": row["id"],
                    "source": row["source"],
                    "event_type": row["event_type"],
                    "level": row["level"],
                    "symbol": row["symbol"],
                    "debate_id": row["debate_id"],
                    "trade_id": row["trade_id"],
                    "created_at": row["created_at"],
                    "payload": _json_loads(row["payload"]),
                },
            })
        if rows:
            self._hwm_system_events = rows[-1]["created_at"]

    def _poll_news_raw(self, conn: sqlite3.Connection) -> None:
        if self._hwm_news_raw:
            rows = conn.execute(
                "SELECT id, payload FROM news_db.news_raw WHERE fetched_at > ? ORDER BY fetched_at ASC LIMIT 20",
                (self._hwm_news_raw,),
            ).fetchall()
        else:
            row = conn.execute("SELECT id, payload FROM news_db.news_raw ORDER BY fetched_at DESC LIMIT 1").fetchone()
            rows = [row] if row else []
        for row in rows:
            payload = _json_loads(row["payload"])
            fetched_at = payload.get("fetched_at", "")
            if not self._hwm_news_raw:
                self._hwm_news_raw = fetched_at
                break
            self._hwm_news_raw = fetched_at
            self._broadcast({"event": "news_raw", "data": payload})

    def _poll_news_analysis_runs(self, conn: sqlite3.Connection) -> None:
        if self._hwm_news_analysis_runs:
            rows = conn.execute(
                "SELECT * FROM news_db.news_analysis_runs WHERE created_at > ? ORDER BY created_at ASC LIMIT 20",
                (self._hwm_news_analysis_runs,),
            ).fetchall()
        else:
            row = conn.execute("SELECT * FROM news_db.news_analysis_runs ORDER BY created_at DESC LIMIT 1").fetchone()
            rows = [row] if row else []
        for row in rows:
            if not self._hwm_news_analysis_runs:
                self._hwm_news_analysis_runs = row["created_at"]
                break
            self._hwm_news_analysis_runs = row["created_at"]
            self._broadcast({
                "event": "news_analysis_run",
                "data": {
                    "id": row["id"],
                    "headline_id": row["headline_id"],
                    "stage": row["stage"],
                    "model": row["model"],
                    "status": row["status"],
                    "created_at": row["created_at"],
                    "latency_ms": row["latency_ms"],
                    "output_payload": _json_loads(row["output_payload"]),
                },
            })

    def _poll_news_briefs(self, conn: sqlite3.Connection) -> None:
        if self._hwm_news_briefs:
            rows = conn.execute(
                "SELECT headline_id, payload FROM news_db.news_briefs WHERE generated_at > ? ORDER BY generated_at ASC LIMIT 20",
                (self._hwm_news_briefs,),
            ).fetchall()
        else:
            row = conn.execute("SELECT headline_id, payload FROM news_db.news_briefs ORDER BY generated_at DESC LIMIT 1").fetchone()
            rows = [row] if row else []
        for row in rows:
            payload = _json_loads(row["payload"])
            gen_at = payload.get("generated_at", "")
            if not self._hwm_news_briefs:
                self._hwm_news_briefs = gen_at
                break
            self._hwm_news_briefs = gen_at
            self._broadcast({"event": "news_brief", "data": payload})

    def _poll_debates(self, conn: sqlite3.Connection) -> None:
        rows = conn.execute("SELECT id, symbol, created_at, payload FROM debates ORDER BY created_at DESC LIMIT 10").fetchall()
        for row in rows:
            debate_id = row["id"]
            payload_raw = row["payload"] or ""
            payload_hash = hashlib.md5(payload_raw.encode() if isinstance(payload_raw, str) else str(payload_raw).encode()).hexdigest()[:8]
            prev = self._hwm_debates.get(debate_id)
            self._hwm_debates[debate_id] = payload_hash
            if prev is None:
                continue  # first seed, don't broadcast
            if prev != payload_hash:
                payload = _json_loads(row["payload"])
                transcript = payload.get("transcript", []) if isinstance(payload, dict) else []
                self._broadcast({
                    "event": "debate_update",
                    "data": {
                        "debate_id": debate_id,
                        "symbol": row["symbol"],
                        "created_at": row["created_at"],
                        "transcript_count": len(transcript),
                        "payload": payload,
                    },
                })

    def _poll_portfolio_snapshots(self, conn: sqlite3.Connection) -> None:
        if self._hwm_portfolio_snapshots:
            rows = conn.execute(
                "SELECT * FROM portfolio_snapshots WHERE timestamp > ? ORDER BY timestamp ASC LIMIT 10",
                (self._hwm_portfolio_snapshots,),
            ).fetchall()
        else:
            row = conn.execute("SELECT * FROM portfolio_snapshots ORDER BY timestamp DESC LIMIT 1").fetchone()
            rows = [row] if row else []
        for row in rows:
            if not self._hwm_portfolio_snapshots:
                self._hwm_portfolio_snapshots = row["timestamp"]
                break
            self._hwm_portfolio_snapshots = row["timestamp"]
            self._broadcast({
                "event": "portfolio_snapshot",
                "data": {
                    "timestamp": row["timestamp"],
                    "equity": row["equity"],
                    "day_pnl": row["day_pnl"],
                    "cash": row["cash"],
                    "open_positions": row["open_positions"],
                },
            })

    def _poll_signal_snapshots(self, conn: sqlite3.Connection) -> None:
        rows = conn.execute("SELECT symbol, generated_at, technical, sentiment, fundamentals, last_price FROM signal_snapshots ORDER BY generated_at DESC LIMIT 50").fetchall()
        for row in rows:
            symbol = row["symbol"]
            gen_at = row["generated_at"]
            prev = self._hwm_signal_snapshots.get(symbol)
            self._hwm_signal_snapshots[symbol] = gen_at
            if prev is None:
                continue
            if prev != gen_at:
                self._broadcast({
                    "event": "signal_update",
                    "data": {
                        "symbol": symbol,
                        "generated_at": gen_at,
                        "technical": _json_loads(row["technical"]),
                        "sentiment": _json_loads(row["sentiment"]),
                        "fundamentals": _json_loads(row["fundamentals"]),
                        "last_price": row["last_price"],
                    },
                })

    def _poll_heartbeats(self, conn: sqlite3.Connection) -> None:
        rows = conn.execute("SELECT * FROM service_heartbeats ORDER BY service ASC").fetchall()
        for row in rows:
            service = row["service"]
            last_seen = row["last_seen_at"]
            prev = self._hwm_heartbeats.get(service)
            self._hwm_heartbeats[service] = last_seen
            if prev is None:
                continue
            if prev != last_seen:
                self._broadcast({
                    "event": "heartbeat",
                    "data": {
                        "service": service,
                        "status": row["status"],
                        "last_seen_at": last_seen,
                        "payload": _json_loads(row["payload"]),
                    },
                })


def _json_loads(value: Any) -> Any:
    if value in {None, ""}:
        return None
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return None
