from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from src.config import settings
from src.journal.sqlite_store import (
    insert_portfolio_snapshot,
    insert_system_event,
    upsert_service_heartbeat,
    upsert_signal_snapshot,
)
from src.signals import fetch_fundamentals, score_sentiment, score_technical
from src.signals.technical import _load_live_candles

if TYPE_CHECKING:
    from src.execution import PortfolioSnapshot


class SnapshotRefresher:
    def __init__(
        self,
        broker: Any,
        *,
        watchlist: list[str] | None = None,
        technical_loader: Any = _load_live_candles,
        technical_scorer: Any = score_technical,
        sentiment_scorer: Any = score_sentiment,
        fundamentals_fetcher: Any = fetch_fundamentals,
        now_provider: Any | None = None,
    ) -> None:
        self.broker = broker
        self.watchlist = watchlist or settings.watchlist_symbols
        self.technical_loader = technical_loader
        self.technical_scorer = technical_scorer
        self.sentiment_scorer = sentiment_scorer
        self.fundamentals_fetcher = fundamentals_fetcher
        self.now_provider = now_provider or (lambda: datetime.now(UTC))

    def _now(self) -> datetime:
        return self.now_provider()

    def _record_event(self, event_type: str, *, level: str = "info", symbol: str | None = None, payload: dict[str, Any] | None = None) -> None:
        insert_system_event(
            {
                "source": "signal_refresh",
                "event_type": event_type,
                "level": level,
                "symbol": symbol,
                "payload": payload or {},
            }
        )

    def _record_heartbeat(self, *, status: str, payload: dict[str, Any] | None = None) -> None:
        heartbeat_payload = {"fresh_for_seconds": settings.DASHBOARD_SNAPSHOT_INTERVAL_SECONDS * 2}
        if payload:
            heartbeat_payload.update(payload)
        upsert_service_heartbeat(
            {
                "service": "dashboard_refresh",
                "status": status,
                "last_seen_at": self._now(),
                "payload": heartbeat_payload,
            }
        )
        self._record_event("heartbeat", level="warning" if status != "ok" else "info", payload={"service": "dashboard_refresh", **heartbeat_payload})

    def _portfolio_row(self, snapshot: PortfolioSnapshot, *, reason: str) -> dict[str, Any]:
        net_exposure = round(sum(position.market_value() for position in snapshot.positions), 6)
        gross_exposure = round(sum(abs(position.market_value()) for position in snapshot.positions), 6)
        return {
            "timestamp": self._now().isoformat(),
            "cash": snapshot.cash,
            "equity": snapshot.current_equity,
            "realized_pnl": snapshot.realized_pnl_day,
            "unrealized_pnl": snapshot.unrealized_pnl,
            "day_pnl": snapshot.current_equity - snapshot.start_of_day_equity,
            "open_positions": snapshot.open_positions_count(),
            "gross_exposure": gross_exposure,
            "net_exposure": net_exposure,
            "payload": {
                "reason": reason,
                "halt_new_entries": snapshot.halt_new_entries,
                "halted_reason": snapshot.halted_reason,
                "positions": [position.model_dump(mode="json") for position in snapshot.positions],
            },
        }

    def refresh_portfolio(self, *, reason: str = "manual") -> dict[str, Any]:
        snapshot = self.broker.snapshot()
        row = self._portfolio_row(snapshot, reason=reason)
        insert_portfolio_snapshot(row)
        self._record_heartbeat(status="ok", payload={"reason": reason, "open_positions": row["open_positions"]})
        return row

    def touch(self, *, reason: str = "cycle", payload: dict[str, Any] | None = None) -> None:
        snapshot = self.broker.snapshot()
        heartbeat_payload = {
            "reason": reason,
            "open_positions": snapshot.open_positions_count(),
        }
        if payload:
            heartbeat_payload.update(payload)
        self._record_heartbeat(status="ok", payload=heartbeat_payload)

    def refresh_symbol(
        self,
        symbol: str,
        *,
        event_type: str | None = None,
        last_brief_id: str | None = None,
        last_debate_id: str | None = None,
        trigger_state: str | None = None,
    ) -> dict[str, Any]:
        normalized = symbol.upper()
        now = self._now()
        snapshot = self.broker.snapshot()
        position = snapshot.find_position(normalized)
        candles = self.technical_loader(normalized, "1d", 120)
        technical = self.technical_scorer(normalized, candles)
        sentiment = self.sentiment_scorer(normalized, now=now, window_minutes=240)
        fundamentals = self.fundamentals_fetcher(normalized)
        row = {
            "symbol": normalized,
            "generated_at": now.isoformat(),
            "technical": technical.model_dump(mode="json"),
            "sentiment": sentiment.model_dump(mode="json"),
            "fundamentals": fundamentals.model_dump(mode="json"),
            "event_type": event_type,
            "last_price": position.last_price if position is not None else fundamentals.day_high or fundamentals.day_low,
            "position_qty": position.signed_quantity() if position is not None else 0,
            "last_brief_id": last_brief_id or sentiment.most_recent_brief_id,
            "last_debate_id": last_debate_id,
            "trigger_state": trigger_state,
            "payload": {
                "snapshot_at": now.isoformat(),
                "halt_new_entries": snapshot.halt_new_entries,
                "halted_reason": snapshot.halted_reason,
            },
        }
        upsert_signal_snapshot(row)
        self._record_heartbeat(status="ok", payload={"reason": "refresh_symbol", "symbol": normalized})
        return row

    def refresh_all(self, *, reason: str = "cycle") -> dict[str, Any]:
        signals = [self.refresh_symbol(symbol, event_type=reason, trigger_state=reason) for symbol in self.watchlist]
        portfolio = self.refresh_portfolio(reason=reason)
        return {"signals": signals, "portfolio": portfolio}
