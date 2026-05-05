from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import inspect
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.agents import run_debate
from src.agents.graph import DebateBudgetExceeded
from src.agents.state import (
    DebateInput,
    DebateState,
    FiiDiiSnapshot,
    GlobalCue,
    GlobalCues,
    MonitorCondition,
    MonitorDatapointName,
    MonitorDatapointRequest,
    MonitorEvidencePoint,
    MonitorEvidenceSummary,
    MonitorPlan,
    PortfolioContext,
    TradeDecision,
)
from src.config import settings
from src.data.upstox_auth import resolve_live_access_token_source
from src.data.upstox_client import Position, UpstoxAuthError, UpstoxClient, UpstoxError
from src.journal.sqlite_store import (
    MONITOR_PLAN_TERMINAL_STATUSES,
    MonitorPlanRow,
    MonitorSampleRow,
    PENDING_ACTION_TERMINAL_STATUSES,
    PendingActionRow,
    count_monitor_plans,
    count_pending_actions,
    ServiceHeartbeatRow,
    SystemEventRow,
    count_debates_for_day,
    list_debates,
    fetch_active_monitor_plan,
    fetch_news_brief,
    fetch_news_briefs,
    fetch_pending_action_by_origin,
    insert_portfolio_snapshot,
    insert_system_event,
    insert_monitor_sample,
    fetch_debate,
    list_system_events,
    list_monitor_plans,
    list_monitor_samples,
    list_pending_actions,
    upsert_debate,
    upsert_monitor_plan,
    upsert_pending_action,
    upsert_service_heartbeat,
)
from src.notifications.telegram import TelegramNotifier
from src.runtime_settings import get_debate_daily_limit
from src.signals import fetch_fundamentals, score_sentiment, score_technical
from src.signals.technical import _load_live_candles
from src.tools.macro import economic_calendar, global_cues
from src.tools.memory import upsert as memory_upsert
from src.tools.nse import corporate_actions, delivery_percentage, fii_dii_flows, india_vix, options_chain, put_call_ratio

from . import Fill, PortfolioSnapshot, RiskVeto, is_entry_action, is_exit_action
from .live_supervisor import LiveMarketSupervisor
from .market_session import MarketSessionClock, MarketSessionStatus
from .paper import PaperBroker
from .risk import RiskEngine
from .upstox_live import UpstoxBroker

IST = ZoneInfo("Asia/Kolkata")
DETERMINISTIC_ATR_TRAIL_MULTIPLIER = 3.0
STALE_DEBATE_AFTER = timedelta(minutes=15)
DEBATE_RUN_TIMEOUT_SECONDS = 120.0
MEMORY_SYNC_MAX_ATTEMPTS = 5

PENDING_ACTION_TTL_BY_SENSITIVITY: dict[str, timedelta] = {
    "immediate": timedelta(hours=24),
    "intraday": timedelta(hours=48),
    "multi_day": timedelta(days=7),
    "slow": timedelta(days=14),
}
PENDING_ACTION_TTL_BY_MODE: dict[str, timedelta] = {
    "retry_decision": timedelta(hours=24),
    "recheck_trigger": timedelta(hours=24),
}
LOGGER = logging.getLogger(__name__)
UPSTOX_INCIDENT_FAILURE_KINDS = frozenset({"auth", "network_dns", "network_transport"})
UPSTOX_INCIDENT_HALT_REASONS = frozenset({"upstox_connection_degraded", "upstox_auth_invalid"})
MEMORY_SYNC_BASE_BACKOFF_SECONDS = 60


class Trigger(BaseModel):
    kind: Literal["news", "indicator", "risk_check", "manual", "monitor"]
    symbol: str
    headline_id: str | None = None
    headline_ids: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)
    triggered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ExecutionResult(BaseModel):
    status: Literal["filled", "hold", "vetoed", "debate_limit", "no_decision", "exit_filled", "queued", "monitoring"]
    trigger: Trigger
    debate_state: DebateState | None = None
    decision: TradeDecision | None = None
    risk_veto: RiskVeto | None = None
    fill: Fill | None = None
    note: str | None = None
    pending_action_id: str | None = None
    monitor_plan_id: str | None = None


def _request_id_from_payload(payload: dict[str, Any] | None) -> str | None:
    if not isinstance(payload, dict):
        return None
    direct = payload.get("request_id")
    if direct:
        return str(direct)
    for key in ("details", "trigger_details"):
        nested = payload.get(key)
        if isinstance(nested, dict) and nested.get("request_id"):
            return str(nested["request_id"])
    debate_input = payload.get("debate_input")
    if isinstance(debate_input, dict):
        trigger_context = debate_input.get("trigger_context")
        if isinstance(trigger_context, dict):
            direct = trigger_context.get("request_id")
            if direct:
                return str(direct)
            nested = trigger_context.get("details")
            if isinstance(nested, dict) and nested.get("request_id"):
                return str(nested["request_id"])
    trigger_payload = payload.get("trigger")
    if isinstance(trigger_payload, dict):
        nested = trigger_payload.get("details")
        if isinstance(nested, dict) and nested.get("request_id"):
            return str(nested["request_id"])
    return None


def _trigger_request_id(trigger: Trigger | None) -> str | None:
    if trigger is None:
        return None
    request_id = trigger.details.get("request_id")
    return str(request_id) if request_id else None


def _trade_day(now: datetime) -> datetime.date:
    return now.astimezone(IST).date()


def _fingerprint_payload(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:12]


MONITOR_MIN_CADENCE_SECONDS: dict[MonitorDatapointName, int] = {
    "quote": 15,
    "technical_1m": 30,
    "technical_5m": 60,
    "sentiment": 60,
    "fundamentals": 900,
    "india_vix": 60,
    "put_call_ratio": 180,
    "options_chain_snapshot": 180,
    "delivery_percentage": 86400,
    "fii_dii_flows": 86400,
    "economic_calendar": 300,
    "corporate_actions": 900,
    "news_delta": 30,
}


def _field_path_get(payload: Any, field_path: str | None) -> Any:
    if field_path in {None, ""}:
        return payload
    current = payload
    for part in str(field_path).split("."):
        if isinstance(current, dict):
            current = current.get(part)
            continue
        return None
    return current


def _parse_iso_datetime(value: Any) -> datetime | None:
    if value in {None, ""}:
        return None
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _normalized_brief_symbols(brief: dict[str, Any]) -> list[str]:
    symbol_mappings = brief.get("symbol_mappings")
    symbols: list[str] = []
    seen: set[str] = set()
    if isinstance(symbol_mappings, list):
        for mapping in symbol_mappings:
            if isinstance(mapping, dict):
                candidate = mapping.get("symbol")
            else:
                candidate = getattr(mapping, "symbol", None)
            normalized = str(candidate or "").strip().upper()
            if not normalized or normalized in seen:
                continue
            symbols.append(normalized)
            seen.add(normalized)
        if symbols:
            return symbols
    for ticker in brief.get("tickers", []):
        normalized = str(ticker or "").strip().upper()
        if not normalized or normalized in seen:
            continue
        symbols.append(normalized)
        seen.add(normalized)
    return symbols


def _upstox_error_kind(error: Exception) -> str:
    if isinstance(error, UpstoxAuthError):
        return "auth"
    kind = getattr(error, "upstox_error_kind", None)
    return str(kind) if kind else "other"


def _upstox_auth_source(error: Exception) -> str:
    source = getattr(error, "upstox_auth_source", None)
    return str(source) if source else resolve_live_access_token_source()


def _upstox_endpoint(error: Exception, fallback: str) -> str:
    endpoint = getattr(error, "upstox_endpoint", None)
    return str(endpoint) if endpoint else fallback


def _upstox_retryable(error: Exception) -> bool:
    return bool(getattr(error, "upstox_retryable", False))


def _is_upstox_related_error(error: Exception) -> bool:
    return isinstance(error, (UpstoxError, UpstoxAuthError)) or bool(getattr(error, "upstox_error_kind", None))


def _upstox_incident_halt_reason(kind: str) -> str:
    return "upstox_auth_invalid" if kind == "auth" else "upstox_connection_degraded"


def _coerce_global_cues(raw: dict[str, Any]) -> GlobalCues:
    return GlobalCues(
        cues={
            ticker: GlobalCue.model_validate(value)
            for ticker, value in raw.items()
            if isinstance(value, dict)
        }
    )


def _as_debate_positions(portfolio: PortfolioSnapshot) -> list[Position]:
    rows: list[Position] = []
    for position in portfolio.positions:
        pnl = round(position.realized_pnl + position.unrealized_pnl, 6)
        rows.append(
            Position(
                symbol=position.symbol,
                quantity=position.signed_quantity(),
                average_price=position.average_price,
                last_price=position.last_price,
                pnl=pnl,
                raw=position.payload,
            )
        )
    return rows


def _build_portfolio_context(portfolio: PortfolioSnapshot, max_positions: int = 5) -> PortfolioContext:
    equity = portfolio.current_equity or max(portfolio.cash, 1.0)
    gross_exposure = sum(abs(p.market_value()) for p in portfolio.positions)
    concentrations: dict[str, float] = {}
    for p in portfolio.positions:
        concentrations[p.symbol] = round(abs(p.market_value()) / equity, 4) if equity > 0 else 0.0
    return PortfolioContext(
        total_equity=round(equity, 2),
        start_of_day_equity=round(portfolio.start_of_day_equity, 2),
        day_pnl=round(portfolio.realized_pnl_day + portfolio.unrealized_pnl, 2),
        gross_exposure=round(gross_exposure, 2),
        gross_exposure_pct=round(gross_exposure / equity, 4) if equity > 0 else 0.0,
        cash_pct=round(portfolio.cash / equity, 4) if equity > 0 else 1.0,
        open_positions=portfolio.open_positions_count(),
        max_positions=max_positions,
        position_concentrations=concentrations,
    )


def build_debate_input(
    symbol: str,
    *,
    triggered_by: Literal["news", "indicator", "risk_check", "manual", "monitor"],
    portfolio: PortfolioSnapshot,
    now: datetime | None = None,
    technical_loader: Any = _load_live_candles,
    technical_scorer: Any = score_technical,
    sentiment_scorer: Any = score_sentiment,
    fundamentals_fetcher: Any = fetch_fundamentals,
    global_cues_fetcher: Any = global_cues,
    vix_fetcher: Any = india_vix,
    fii_fetcher: Any = fii_dii_flows,
    trigger: Trigger | None = None,
    trigger_context: dict[str, Any] | None = None,
    news_brief_fetcher: Any = fetch_news_brief,
    max_positions: int = 5,
) -> DebateInput:
    current_time = now or datetime.now(UTC)
    normalized = symbol.upper()
    merged_trigger_context = dict(trigger_context or {})
    sentiment_window_minutes = 240
    if trigger is not None:
        merged_trigger_context.setdefault("trigger_kind", trigger.kind)
        merged_trigger_context.setdefault("triggered_at", trigger.triggered_at.isoformat())
        merged_trigger_context.setdefault("details", dict(trigger.details))
        all_headline_ids = list(trigger.headline_ids) if trigger.headline_ids else []
        if trigger.headline_id and trigger.headline_id not in all_headline_ids:
            all_headline_ids.insert(0, trigger.headline_id)
        if all_headline_ids:
            merged_trigger_context.setdefault("headline_id", all_headline_ids[0])
            merged_trigger_context.setdefault("headline_ids", all_headline_ids)
            news_briefs: list[dict[str, Any]] = []
            for hid in all_headline_ids:
                fetched_brief = news_brief_fetcher(hid)
                if fetched_brief is not None:
                    news_briefs.append(fetched_brief)
            if news_briefs:
                merged_trigger_context.setdefault("news_brief", news_briefs[0])
                merged_trigger_context.setdefault("news_briefs", news_briefs)
                merged_trigger_context.setdefault("cluster_size", len(news_briefs))
            age_minutes = max(0, int((current_time - trigger.triggered_at).total_seconds() / 60))
            sentiment_window_minutes = max(240, min(age_minutes + 15, 72 * 60))
    candles = technical_loader(normalized, "1d", 120)
    technical = technical_scorer(normalized, candles)
    sentiment = sentiment_scorer(normalized, now=current_time, window_minutes=sentiment_window_minutes)
    fundamentals = fundamentals_fetcher(normalized)
    cues = global_cues_fetcher()
    vix_result = vix_fetcher()
    fii_result = fii_fetcher()
    return DebateInput(
        symbol=normalized,
        technical=technical,
        sentiment=sentiment,
        fundamentals=fundamentals,
        positions=_as_debate_positions(portfolio),
        cash=portfolio.cash,
        vix=float(vix_result.value.get("vix", 0.0) or 0.0),
        fii_dii_today=FiiDiiSnapshot(
            trade_date=str(fii_result.value.get("trade_date", "")),
            records=list(fii_result.value.get("records", [])),
        ),
        global_cues=_coerce_global_cues(dict(cues.value)),
        triggered_by=triggered_by,
        trigger_context=merged_trigger_context,
        portfolio_context=_build_portfolio_context(portfolio, max_positions),
    )


def _default_last_price(symbol: str) -> float:
    # Tier 1: live WS tick cache (populated by LiveMarketSupervisor during live trading).
    # No network, no quota cost. Runs on every position-monitor tick.
    from src.data.providers import get_tick_cache

    tick = get_tick_cache().get(symbol, max_age_seconds=settings.TICK_CACHE_MAX_AGE_SECONDS)
    if tick is not None:
        return float(tick.last_price)

    # Tier 2: Upstox REST (existing fallback; kept for when WS is down or stale).
    client = UpstoxClient()
    try:
        row = client.get_full_market_quote(symbol)
        ltpc = row.get("ltpc", {}) if isinstance(row.get("ltpc"), dict) else {}
        candidates = [
            row.get("last_price"),
            row.get("lastPrice"),
            ltpc.get("ltp"),
            row.get("last_trade_price"),
            row.get("close"),
        ]
        for value in candidates:
            if value is None:
                continue
            return float(value)
        ohlc = client.get_ohlc_quote(symbol)
        close_value = (ohlc.get("ohlc", {}) or {}).get("close") if isinstance(ohlc.get("ohlc"), dict) else None
        if close_value is not None:
            return float(close_value)
    finally:
        client.close()
    raise RuntimeError(f"Could not resolve a last price for {symbol}.")


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


class ExecutionOrchestrator:
    def __init__(
        self,
        broker: PaperBroker | UpstoxBroker,
        *,
        notifier: Any | None = None,
        risk_engine: RiskEngine | None = None,
        debate_runner: Any = run_debate,
        debate_input_builder: Any = None,
        news_fetcher: Any = fetch_news_briefs,
        technical_loader: Any = _load_live_candles,
        technical_scorer: Any = score_technical,
        sentiment_scorer: Any = score_sentiment,
        fundamentals_fetcher: Any = fetch_fundamentals,
        vix_fetcher: Any = india_vix,
        fii_fetcher: Any = fii_dii_flows,
        options_chain_fetcher: Any = options_chain,
        put_call_ratio_fetcher: Any = put_call_ratio,
        delivery_percentage_fetcher: Any = delivery_percentage,
        economic_calendar_fetcher: Any = economic_calendar,
        corporate_actions_fetcher: Any = corporate_actions,
        quote_provider: Any = _default_last_price,
        now_provider: Any = None,
        count_debates_fn: Any = count_debates_for_day,
        watchlist: list[str] | None = None,
        snapshot_refresher: Any | None = None,
        tick_stream_factory: Any | None = None,
    ) -> None:
        if settings.LIVE and not settings.CANARY:
            raise RuntimeError("LIVE=true requires CANARY=true before the orchestrator can start.")

        self.broker = broker
        self.notifier = notifier or TelegramNotifier()
        self.risk_engine = risk_engine or RiskEngine()
        self.debate_runner = debate_runner
        self.debate_input_builder = debate_input_builder or (
            lambda symbol, trigger_kind, portfolio, **kwargs: build_debate_input(
                symbol,
                triggered_by=trigger_kind,
                portfolio=portfolio,
                now=self._now(),
                technical_loader=technical_loader,
                technical_scorer=technical_scorer,
                sentiment_scorer=sentiment_scorer,
                fundamentals_fetcher=fundamentals_fetcher,
                vix_fetcher=vix_fetcher,
                fii_fetcher=fii_fetcher,
                trigger=kwargs.get("trigger"),
                trigger_context=kwargs.get("trigger_context"),
                max_positions=self.risk_engine.max_positions,
            )
        )
        self.news_fetcher = news_fetcher
        self.technical_loader = technical_loader
        self.technical_scorer = technical_scorer
        self.sentiment_scorer = sentiment_scorer
        self.fundamentals_fetcher = fundamentals_fetcher
        self.vix_fetcher = vix_fetcher
        self.fii_fetcher = fii_fetcher
        self.options_chain_fetcher = options_chain_fetcher
        self.put_call_ratio_fetcher = put_call_ratio_fetcher
        self.delivery_percentage_fetcher = delivery_percentage_fetcher
        self.economic_calendar_fetcher = economic_calendar_fetcher
        self.corporate_actions_fetcher = corporate_actions_fetcher
        self.quote_provider = quote_provider
        self.now_provider = now_provider or (lambda: datetime.now(UTC))
        self.count_debates_fn = count_debates_fn
        self.watchlist = watchlist or settings.watchlist_symbols
        self.snapshot_refresher = snapshot_refresher
        self.tick_stream_factory = tick_stream_factory
        self.session_clock = MarketSessionClock(now_provider=self._now)
        self._seen_headline_ids: set[str] = set()
        self._indicator_state: dict[str, tuple[str, str]] = {}
        self._using_default_quote_provider = quote_provider is _default_last_price
        self._using_default_technical_loader = technical_loader is _load_live_candles
        self._using_default_fundamentals_fetcher = fundamentals_fetcher is fetch_fundamentals
        self._alert_cooldowns: dict[str, datetime] = {}
        self._upstox_degraded_mode = False
        self._upstox_failure_streak = 0
        self._upstox_failure_kind: str | None = None
        self._upstox_recovery_successes = 0
        self._upstox_suppressed_failures = 0
        self._upstox_last_error: str | None = None
        self._upstox_last_failure_at: datetime | None = None
        self._upstox_last_success_at: datetime | None = None
        self._upstox_last_endpoint: str | None = None
        self._upstox_last_transport: str | None = None
        self._upstox_last_heartbeat_update: datetime | None = None
        self._recent_error_keys: dict[tuple[str | None, str], datetime] = {}

    def _now(self) -> datetime:
        return self.now_provider()

    def _market_session_status(self, when: datetime | None = None) -> MarketSessionStatus:
        return self.session_clock.session_status(when or self._now())

    def _market_session_queue_reason(self, session_status: MarketSessionStatus) -> str:
        return "unknown_market_status" if session_status.status == "unknown" else "market_closed"

    def _market_session_payload(self, session_status: MarketSessionStatus) -> dict[str, Any]:
        return {
            "market_session_status": session_status.status,
            "market_session_reason": session_status.reason,
            "market_session_holiday": session_status.holiday_name,
            "market_session_provider": session_status.provider,
            "market_session_next_regular_open": session_status.next_regular_open.isoformat(),
        }

    def _market_session_next_check_at(
        self,
        session_status: MarketSessionStatus,
        *,
        current_time: datetime,
        attempt_count: int,
    ) -> datetime:
        if session_status.status == "unknown":
            return current_time + timedelta(seconds=self._pending_backoff_seconds(max(1, attempt_count)))
        return session_status.next_regular_open

    def _market_session_note(self, session_status: MarketSessionStatus) -> str:
        if session_status.status == "unknown":
            return "Queued because NSE cash market status could not be confirmed."
        return f"Queued until the next market open. {session_status.reason}"

    def _pending_backoff_seconds(self, attempt_count: int) -> int:
        base = max(5, int(settings.PENDING_ACTION_POLL_INTERVAL_SECONDS))
        exponent = max(0, attempt_count - 1)
        return min(base * (2**exponent), 300)

    def _recent_news_trigger_claims(self, *, limit: int = 1000) -> dict[str, set[str]]:
        claims: dict[str, set[str]] = {}

        def remember(headline_id: str | None, symbol: str | None) -> None:
            normalized_headline_id = str(headline_id or "").strip()
            normalized_symbol = str(symbol or "").strip().upper()
            if not normalized_headline_id or not normalized_symbol:
                return
            claims.setdefault(normalized_headline_id, set()).add(normalized_symbol)

        for event in list_system_events(source="orchestrator", event_type="trigger", limit=limit):
            payload = event.get("payload") or {}
            if str(payload.get("kind") or "").lower() != "news":
                continue
            event_symbol = event.get("symbol")
            remember(payload.get("headline_id"), event_symbol)
            for hid in payload.get("headline_ids") or []:
                remember(hid, event_symbol)

        for row in list_pending_actions(unresolved_only=True, limit=limit):
            if str(row.get("trigger_kind") or "").lower() != "news":
                continue
            row_symbol = row.get("symbol")
            remember(row.get("headline_id"), row_symbol)
            trigger_payload = (row.get("payload") or {}).get("trigger") or {}
            for hid in trigger_payload.get("headline_ids") or []:
                remember(hid, row_symbol)

        recent_window_start = self._now() - timedelta(days=7)
        for payload in list_debates(created_after=recent_window_start, limit=limit):
            trigger_context = payload.get("trigger_context") if isinstance(payload, dict) else None
            if not isinstance(trigger_context, dict):
                continue
            trigger_kind = str(trigger_context.get("trigger_kind") or payload.get("triggered_by") or "").lower()
            if trigger_kind != "news":
                continue
            debate_symbol = payload.get("symbol")
            remember(trigger_context.get("headline_id"), debate_symbol)
            for hid in trigger_context.get("headline_ids") or []:
                remember(hid, debate_symbol)

        return claims

    async def _process_trigger_batch(
        self,
        triggers: list[Trigger],
        *,
        batch_name: str,
    ) -> list[ExecutionResult]:
        results: list[ExecutionResult] = []
        for trigger in triggers:
            try:
                results.append(await self.process_trigger(trigger))
            except Exception as error:
                current_time = self._now()
                self._record_event(
                    "error",
                    level="error",
                    symbol=trigger.symbol,
                    payload={
                        "reason": "trigger_processing_failed",
                        "batch": batch_name,
                        "kind": trigger.kind,
                        "headline_id": trigger.headline_id,
                        "message": str(error),
                        "details": trigger.details,
                    },
                    now=current_time,
                )
                self._record_heartbeat(
                    status="degraded",
                    snapshot=self.broker.snapshot(),
                    now=current_time,
                    payload={
                        "last_decision_status": "error",
                        "last_error": str(error),
                        "last_trigger_symbol": trigger.symbol,
                    },
                )
                self._refresh_snapshots(
                    trigger.symbol,
                    event_type=trigger.kind,
                    last_brief_id=trigger.headline_id,
                    trigger_state="error",
                    reason="trigger_processing_failed",
                )
        return results

    def _build_debate_input_for_trigger(
        self,
        trigger: Trigger,
        snapshot: PortfolioSnapshot,
        *,
        pending_action: PendingActionRow | None = None,
    ) -> DebateInput:
        trigger_context = {
            "headline_id": trigger.headline_id,
            "headline_ids": trigger.headline_ids,
            "cluster_size": len(trigger.headline_ids) if trigger.headline_ids else (1 if trigger.headline_id else 0),
            "original_triggered_at": trigger.triggered_at.isoformat(),
            "details": dict(trigger.details),
        }
        if trigger.kind == "monitor":
            for key in ("monitor_plan_id", "monitor_objective", "monitor_evidence", "triggered_condition", "reason"):
                if key in trigger.details:
                    trigger_context[key] = trigger.details[key]
        if pending_action is not None:
            trigger_context.update(
                {
                    "pending_action_id": pending_action.id,
                    "pending_action_mode": pending_action.action_mode,
                    "pending_action_status": pending_action.status,
                    "queued_at": pending_action.created_at.isoformat(),
                }
            )
        try:
            return self.debate_input_builder(
                trigger.symbol.upper(),
                trigger.kind,
                snapshot,
                trigger=trigger,
                trigger_context=trigger_context,
                pending_action=pending_action,
            )
        except TypeError:
            return self.debate_input_builder(trigger.symbol.upper(), trigger.kind, snapshot)

    def _pending_origin_key(
        self,
        *,
        action_mode: Literal["recheck_trigger", "retry_decision"],
        trigger: Trigger,
        decision: TradeDecision | None = None,
    ) -> str:
        if action_mode == "recheck_trigger":
            if trigger.kind == "news" and trigger.headline_id:
                return f"recheck_trigger:news:{trigger.symbol.upper()}:{trigger.headline_id}"
            if trigger.kind == "manual":
                return f"recheck_trigger:manual:{trigger.symbol.upper()}:{trigger.triggered_at.isoformat()}"
            return (
                f"recheck_trigger:{trigger.kind}:{trigger.symbol.upper()}:"
                f"{_fingerprint_payload(trigger.details)}"
            )
        if decision is None:
            raise ValueError("retry_decision origin keys require a TradeDecision.")
        return (
            f"retry_decision:{decision.debate_id}:{decision.action}:{decision.symbol.upper()}:"
            f"{decision.quantity}:{round(decision.entry_price, 6)}"
        )

    def _record_pending_action_event(
        self,
        row: PendingActionRow,
        *,
        reason: str,
        now: datetime | None = None,
        extra_payload: dict[str, Any] | None = None,
    ) -> None:
        payload = {
            "pending_action_id": row.id,
            "origin_key": row.origin_key,
            "action_mode": row.action_mode,
            "status": row.status,
            "reason": reason,
            "trigger_kind": row.trigger_kind,
            "headline_id": row.headline_id,
            "next_check_at": row.next_check_at.isoformat() if row.next_check_at is not None else None,
            "attempt_count": row.attempt_count,
            "last_error": row.last_error,
        }
        for key in (
            "market_session_status",
            "market_session_reason",
            "market_session_holiday",
            "market_session_provider",
            "market_session_next_regular_open",
        ):
            if row.payload.get(key) is not None:
                payload[key] = row.payload[key]
        request_id = _request_id_from_payload(row.payload)
        if request_id:
            payload["request_id"] = request_id
        if extra_payload:
            payload.update(extra_payload)
        self._record_event(
            "pending_action",
            symbol=row.symbol,
            debate_id=row.debate_id,
            trade_id=row.trade_id,
            payload=payload,
            now=now or self._now(),
        )

    def _upsert_pending_action(self, row: PendingActionRow, *, reason: str) -> PendingActionRow:
        saved = upsert_pending_action(row)
        self._record_pending_action_event(saved, reason=reason, now=saved.updated_at)
        return saved

    def _queue_trigger_for_open(
        self,
        trigger: Trigger,
        *,
        reason: str,
        snapshot: PortfolioSnapshot,
        session_status: MarketSessionStatus | None = None,
    ) -> PendingActionRow:
        current_time = self._now()
        session_status = session_status or self._market_session_status(current_time)
        origin_key = self._pending_origin_key(action_mode="recheck_trigger", trigger=trigger)
        existing_payload = fetch_pending_action_by_origin(origin_key)
        if existing_payload is not None:
            existing = PendingActionRow.model_validate(existing_payload)
            if existing.status not in PENDING_ACTION_TERMINAL_STATUSES:
                return existing
        row = PendingActionRow(
            origin_key=origin_key,
            symbol=trigger.symbol.upper(),
            action_mode="recheck_trigger",
            status="queued",
            trigger_kind=trigger.kind,
            headline_id=trigger.headline_id,
            next_check_at=self._market_session_next_check_at(
                session_status,
                current_time=current_time,
                attempt_count=1,
            ),
            attempt_count=0,
            created_at=current_time,
            updated_at=current_time,
            payload={
                "trigger": trigger.model_dump(mode="json"),
                "queue_reason": reason,
                "snapshot": snapshot.model_dump(mode="json"),
                **self._market_session_payload(session_status),
            },
        )
        return self._upsert_pending_action(row, reason=reason)

    def _queue_retry_trigger(
        self,
        trigger: Trigger,
        *,
        reason: str,
        snapshot: PortfolioSnapshot,
        error: str | None = None,
        pending_action: PendingActionRow | None = None,
    ) -> PendingActionRow:
        current_time = self._now()
        session_status = self._market_session_status(current_time)
        existing = pending_action
        if existing is None:
            existing_payload = fetch_pending_action_by_origin(
                self._pending_origin_key(action_mode="recheck_trigger", trigger=trigger)
            )
            if existing_payload is not None:
                existing = PendingActionRow.model_validate(existing_payload)
        next_attempt = (existing.attempt_count if existing else 0) + 1
        next_check_at = (
            self._market_session_next_check_at(
                session_status,
                current_time=current_time,
                attempt_count=next_attempt,
            )
            if not session_status.is_open
            else current_time + timedelta(seconds=self._pending_backoff_seconds(next_attempt))
        )
        row = PendingActionRow(
            id=existing.id if existing is not None else str(uuid4()),
            origin_key=self._pending_origin_key(action_mode="recheck_trigger", trigger=trigger),
            symbol=trigger.symbol.upper(),
            action_mode="recheck_trigger",
            status="queued",
            trigger_kind=trigger.kind,
            headline_id=trigger.headline_id,
            debate_id=existing.debate_id if existing is not None else None,
            trade_id=existing.trade_id if existing is not None else None,
            next_check_at=next_check_at,
            attempt_count=next_attempt,
            last_error=error,
            created_at=existing.created_at if existing is not None else current_time,
            updated_at=current_time,
            resolved_at=None,
            payload={
                **(existing.payload if existing is not None else {}),
                "trigger": trigger.model_dump(mode="json"),
                "queue_reason": reason,
                "snapshot": snapshot.model_dump(mode="json"),
                "last_error": error,
                **(self._market_session_payload(session_status) if not session_status.is_open else {}),
            },
        )
        return self._upsert_pending_action(row, reason=reason)

    def _queue_retry_decision(
        self,
        *,
        trigger: Trigger,
        decision: TradeDecision,
        reason: str,
        error: str | None = None,
        pending_action: PendingActionRow | None = None,
    ) -> PendingActionRow:
        current_time = self._now()
        session_status = self._market_session_status(current_time)
        existing = pending_action
        if existing is None:
            existing_payload = fetch_pending_action_by_origin(
                self._pending_origin_key(action_mode="retry_decision", trigger=trigger, decision=decision)
            )
            if existing_payload is not None:
                existing = PendingActionRow.model_validate(existing_payload)
        if existing is not None and existing.status not in PENDING_ACTION_TERMINAL_STATUSES and not session_status.is_open:
            return existing
        next_attempt = (existing.attempt_count if existing else 0) + 1
        next_check_at = (
            self._market_session_next_check_at(
                session_status,
                current_time=current_time,
                attempt_count=next_attempt,
            )
            if not session_status.is_open
            else current_time + timedelta(seconds=self._pending_backoff_seconds(next_attempt))
        )
        status = "queued" if not session_status.is_open else "retrying"
        row = PendingActionRow(
            id=existing.id if existing is not None else str(uuid4()),
            origin_key=self._pending_origin_key(action_mode="retry_decision", trigger=trigger, decision=decision),
            symbol=decision.symbol.upper(),
            action_mode="retry_decision",
            status=status,
            trigger_kind=trigger.kind,
            headline_id=trigger.headline_id,
            debate_id=decision.debate_id,
            trade_id=existing.trade_id if existing is not None else None,
            next_check_at=next_check_at,
            attempt_count=next_attempt,
            last_error=error,
            created_at=existing.created_at if existing is not None else current_time,
            updated_at=current_time,
            resolved_at=None,
            payload={
                **(existing.payload if existing is not None else {}),
                "trigger": trigger.model_dump(mode="json"),
                "decision": decision.model_dump(mode="json"),
                "queue_reason": reason,
                "last_error": error,
                **(self._market_session_payload(session_status) if not session_status.is_open else {}),
            },
        )
        return self._upsert_pending_action(row, reason=reason)

    def _reschedule_pending_action(
        self,
        row: PendingActionRow,
        *,
        reason: str,
        error: str | None = None,
        next_check_at: datetime | None = None,
        status: str = "queued",
        extra_payload: dict[str, Any] | None = None,
    ) -> PendingActionRow:
        current_time = self._now()
        session_status = self._market_session_status(current_time)
        updated_attempt_count = row.attempt_count + 1
        updated = row.model_copy(
            update={
                "status": status,
                "next_check_at": next_check_at
                or (
                    self._market_session_next_check_at(
                        session_status,
                        current_time=current_time,
                        attempt_count=updated_attempt_count,
                    )
                    if not session_status.is_open
                    else current_time + timedelta(seconds=self._pending_backoff_seconds(updated_attempt_count))
                ),
                "attempt_count": updated_attempt_count,
                "last_error": error,
                "updated_at": current_time,
                "payload": {
                    **row.payload,
                    "queue_reason": reason,
                    "last_error": error,
                    **(self._market_session_payload(session_status) if not session_status.is_open else {}),
                    **(extra_payload or {}),
                },
            }
        )
        return self._upsert_pending_action(updated, reason=reason)

    def _requeue_entry_decision_for_market_session(
        self,
        *,
        trigger: Trigger,
        decision: TradeDecision,
        snapshot: PortfolioSnapshot,
        session_status: MarketSessionStatus,
        pending_action: PendingActionRow | None = None,
    ) -> PendingActionRow:
        reason = self._market_session_queue_reason(session_status)
        if pending_action is None or pending_action.action_mode == "recheck_trigger":
            return self._queue_trigger_for_open(
                trigger,
                reason=reason,
                snapshot=snapshot,
                session_status=session_status,
            )

        current_time = self._now()
        origin_key = self._pending_origin_key(action_mode="recheck_trigger", trigger=trigger)
        existing_payload = fetch_pending_action_by_origin(origin_key)
        if existing_payload is not None:
            existing = PendingActionRow.model_validate(existing_payload)
            if existing.id != pending_action.id and existing.status not in PENDING_ACTION_TERMINAL_STATUSES:
                self._resolve_pending_action(
                    pending_action,
                    status="cancelled",
                    reason="superseded_by_trigger_recheck",
                    extra_payload={"replacement_pending_action_id": existing.id},
                )
                return existing

        updated_attempt_count = pending_action.attempt_count + 1
        updated = pending_action.model_copy(
            update={
                "origin_key": origin_key,
                "action_mode": "recheck_trigger",
                "status": "queued",
                "trigger_kind": trigger.kind,
                "headline_id": trigger.headline_id,
                "next_check_at": self._market_session_next_check_at(
                    session_status,
                    current_time=current_time,
                    attempt_count=updated_attempt_count,
                ),
                "attempt_count": updated_attempt_count,
                "last_error": pending_action.last_error,
                "updated_at": current_time,
                "payload": {
                    **pending_action.payload,
                    "trigger": trigger.model_dump(mode="json"),
                    "stale_decision": decision.model_dump(mode="json"),
                    "snapshot": snapshot.model_dump(mode="json"),
                    "queue_reason": reason,
                    **self._market_session_payload(session_status),
                },
            }
        )
        return self._upsert_pending_action(updated, reason=reason)

    def _pending_action_time_sensitivity(self, row: PendingActionRow) -> str | None:
        trigger_payload = row.payload.get("trigger") if isinstance(row.payload, dict) else None
        if isinstance(trigger_payload, dict):
            details = trigger_payload.get("details")
            if isinstance(details, dict):
                sensitivity = details.get("time_sensitivity")
                if isinstance(sensitivity, str) and sensitivity:
                    return sensitivity.lower()
            brief = trigger_payload.get("brief")
            if isinstance(brief, dict):
                sensitivity = brief.get("time_sensitivity")
                if isinstance(sensitivity, str) and sensitivity:
                    return sensitivity.lower()
        headline_id = row.headline_id
        if not headline_id and isinstance(trigger_payload, dict):
            headline_id = trigger_payload.get("headline_id")
        if headline_id:
            try:
                brief = fetch_news_brief(headline_id)
            except Exception:
                brief = None
            if isinstance(brief, dict):
                sensitivity = brief.get("time_sensitivity")
                if isinstance(sensitivity, str) and sensitivity:
                    return sensitivity.lower()
        return None

    def _pending_action_ttl_deadline(self, row: PendingActionRow) -> datetime | None:
        sensitivity = self._pending_action_time_sensitivity(row)
        if sensitivity and sensitivity in PENDING_ACTION_TTL_BY_SENSITIVITY:
            return row.created_at + PENDING_ACTION_TTL_BY_SENSITIVITY[sensitivity]
        fallback = PENDING_ACTION_TTL_BY_MODE.get(row.action_mode)
        if fallback is None:
            return None
        return row.created_at + fallback

    def _resolve_pending_action(
        self,
        row: PendingActionRow,
        *,
        status: str,
        reason: str,
        trade_id: str | None = None,
        extra_payload: dict[str, Any] | None = None,
    ) -> PendingActionRow:
        current_time = self._now()
        updated = row.model_copy(
            update={
                "status": status,
                "trade_id": trade_id or row.trade_id,
                "next_check_at": None,
                "resolved_at": current_time,
                "updated_at": current_time,
                "payload": {
                    **row.payload,
                    "resolution_reason": reason,
                    **(extra_payload or {}),
                },
            }
        )
        return self._upsert_pending_action(updated, reason=reason)

    def _is_recoverable_place_error(self, error: Exception) -> bool:
        if isinstance(error, UpstoxAuthError):
            return False
        if isinstance(error, UpstoxError):
            return True
        message = str(error).lower()
        recoverable_keywords = {
            "temporarily",
            "timeout",
            "connection",
            "network",
            "market",
            "session",
            "closed",
            "not open",
            "retry",
            "unavailable",
        }
        return any(keyword in message for keyword in recoverable_keywords)

    def _is_recoverable_debate_error(self, error: Exception) -> bool:
        if isinstance(error, (asyncio.TimeoutError, TimeoutError)):
            return True
        if isinstance(error, ValidationError):
            return True
        message = str(error).lower()
        recoverable_keywords = {
            "temporarily",
            "timeout",
            "timed out",
            "connection",
            "network",
            "retry",
            "unavailable",
            "overloaded",
            "server disconnected",
            "without sending a response",
            "rate limit",
            "could not be parsed",
            "unable to locate a valid json",
            "invalid json",
            "json decode",
            "validation error",
        }
        return any(keyword in message for keyword in recoverable_keywords)

    def _default_monitor_plan(self, symbol: str) -> MonitorPlan:
        return MonitorPlan(
            objective=f"Monitor {symbol.upper()} for follow-through before reopening the debate.",
            duration_minutes=settings.MONITOR_DEFAULT_DURATION_MINUTES,
            base_cadence_seconds=settings.MONITOR_DEFAULT_CADENCE_SECONDS,
            datapoints=[
                MonitorDatapointRequest(name="quote"),
                MonitorDatapointRequest(name="technical_1m"),
                MonitorDatapointRequest(name="sentiment"),
                MonitorDatapointRequest(name="news_delta"),
            ],
        )

    def _normalize_monitor_plan(self, symbol: str, plan: MonitorPlan | None) -> MonitorPlan:
        candidate = plan or self._default_monitor_plan(symbol)
        base_cadence = int(candidate.base_cadence_seconds or settings.MONITOR_DEFAULT_CADENCE_SECONDS)
        duration_minutes = int(candidate.duration_minutes or settings.MONITOR_DEFAULT_DURATION_MINUTES)
        deduped: list[MonitorDatapointRequest] = []
        seen: set[str] = set()
        requests = list(candidate.datapoints) if candidate.datapoints else list(self._default_monitor_plan(symbol).datapoints)
        for request in requests:
            if request.name in seen:
                continue
            seen.add(request.name)
            deduped.append(request)
        return MonitorPlan(
            objective=(candidate.objective or self._default_monitor_plan(symbol).objective).strip(),
            duration_minutes=duration_minutes,
            base_cadence_seconds=base_cadence,
            datapoints=deduped,
            conditions=list(candidate.conditions),
            note=candidate.note,
        )

    def _monitor_datapoint_interval_seconds(self, request: MonitorDatapointRequest, base_cadence_seconds: int) -> int:
        return max(base_cadence_seconds, MONITOR_MIN_CADENCE_SECONDS[request.name], int(request.cadence_seconds or 0))

    def _monitor_numeric_observation(self, value: Any) -> float | None:
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, dict):
            for key in ("price", "put_call_ratio", "vix", "count", "score"):
                candidate = value.get(key)
                if isinstance(candidate, (int, float)):
                    return float(candidate)
        return None

    def _active_pending_action_for_symbol(self, symbol: str) -> PendingActionRow | None:
        return self._other_active_pending_action_for_symbol(symbol)

    def _other_active_pending_action_for_symbol(
        self,
        symbol: str,
        *,
        exclude_pending_action_id: str | None = None,
    ) -> PendingActionRow | None:
        rows = list_pending_actions(symbol=symbol, unresolved_only=True, limit=10)
        for row in rows:
            if exclude_pending_action_id is not None and row.get("id") == exclude_pending_action_id:
                continue
            return PendingActionRow.model_validate(row)
        return None

    def _record_monitor_plan_event(
        self,
        row: MonitorPlanRow,
        *,
        reason: str,
        now: datetime | None = None,
        extra_payload: dict[str, Any] | None = None,
    ) -> None:
        payload = {
            "monitor_plan_id": row.id,
            "status": row.status,
            "objective": row.objective,
            "symbol": row.symbol,
            "trigger_kind": row.trigger_kind,
            "headline_id": row.headline_id,
            "source_debate_id": row.source_debate_id,
            "follow_up_debate_id": row.follow_up_debate_id,
            "next_check_at": row.next_check_at.isoformat() if row.next_check_at is not None else None,
            "expires_at": row.expires_at.isoformat(),
            "reason": reason,
        }
        if extra_payload:
            payload.update(extra_payload)
        self._record_event(
            "monitor_plan",
            symbol=row.symbol,
            debate_id=row.source_debate_id or row.follow_up_debate_id,
            payload=payload,
            now=now or self._now(),
        )

    def _record_monitor_sample_event(self, row: MonitorSampleRow) -> None:
        self._record_event(
            "monitor_sample",
            symbol=row.symbol,
            payload={
                "monitor_plan_id": row.monitor_plan_id,
                "datapoint_name": row.datapoint_name,
            },
            now=row.sampled_at,
        )

    def _save_monitor_plan(
        self,
        row: MonitorPlanRow,
        *,
        reason: str | None = None,
        emit_event: bool = True,
    ) -> MonitorPlanRow:
        saved = upsert_monitor_plan(row)
        if emit_event and reason is not None:
            self._record_monitor_plan_event(saved, reason=reason, now=saved.last_polled_at or saved.started_at)
        return saved

    def _replace_active_monitor_plan(self, symbol: str, *, reason: str) -> MonitorPlanRow | None:
        existing_payload = fetch_active_monitor_plan(symbol)
        if existing_payload is None:
            return None
        existing = MonitorPlanRow.model_validate(existing_payload)
        if existing.status not in {"active", "paused"}:
            return None
        replaced = existing.model_copy(
            update={
                "status": "replaced",
                "reason": reason,
                "next_check_at": None,
                "triggered_at": self._now(),
            }
        )
        return self._save_monitor_plan(replaced, reason=reason)

    def _start_monitor_plan(
        self,
        *,
        trigger: Trigger,
        debate_state: DebateState,
        decision: TradeDecision,
        pending_action: PendingActionRow | None = None,
    ) -> tuple[MonitorPlanRow | None, PendingActionRow | None]:
        active_pending = self._other_active_pending_action_for_symbol(
            decision.symbol,
            exclude_pending_action_id=pending_action.id if pending_action is not None else None,
        )
        if active_pending is not None:
            return None, active_pending
        plan = self._normalize_monitor_plan(decision.symbol, decision.monitor_plan)
        self._replace_active_monitor_plan(decision.symbol, reason="replaced_by_new_monitor")
        current_time = self._now()
        row = MonitorPlanRow(
            symbol=decision.symbol.upper(),
            objective=plan.objective,
            status="active",
            trigger_kind=trigger.kind,
            headline_id=trigger.headline_id,
            source_debate_id=debate_state.debate_id,
            base_cadence_seconds=plan.base_cadence_seconds,
            started_at=current_time,
            expires_at=current_time + timedelta(minutes=plan.duration_minutes),
            next_check_at=current_time,
            payload={
                "monitor_plan": plan.model_dump(mode="json"),
                "source_trigger": trigger.model_dump(mode="json"),
                "source_decision": decision.model_dump(mode="json"),
                "datapoint_state": {},
            },
        )
        saved = self._save_monitor_plan(row, reason="created")
        self._refresh_snapshots(
            decision.symbol,
            event_type=trigger.kind,
            last_brief_id=trigger.headline_id,
            last_debate_id=debate_state.debate_id,
            trigger_state="monitoring",
            reason="monitoring",
        )
        self._record_heartbeat(
            snapshot=self.broker.snapshot(),
            payload={"last_decision_status": "monitoring", "monitor_plan_id": saved.id},
        )
        return saved, None

    def _next_monitor_check_at(
        self,
        row: MonitorPlanRow,
        plan: MonitorPlan,
        datapoint_state: dict[str, Any],
        *,
        now: datetime,
    ) -> datetime:
        due_times: list[datetime] = []
        for request in plan.datapoints:
            state = datapoint_state.get(request.name, {}) if isinstance(datapoint_state.get(request.name), dict) else {}
            last_sampled_at = _parse_iso_datetime(state.get("last_sampled_at"))
            interval_seconds = self._monitor_datapoint_interval_seconds(request, plan.base_cadence_seconds)
            if last_sampled_at is None:
                due_times.append(now)
            else:
                due_times.append(last_sampled_at + timedelta(seconds=interval_seconds))
        if not due_times:
            return min(now + timedelta(seconds=plan.base_cadence_seconds), row.expires_at)
        return min(min(due_times), row.expires_at)

    def _collect_monitor_datapoint(
        self,
        symbol: str,
        request: MonitorDatapointRequest,
        *,
        started_at: datetime,
        last_sampled_at: datetime | None,
        now: datetime,
    ) -> Any:
        if request.name == "quote":
            value = {"price": float(self.quote_provider(symbol))}
            if self._using_default_quote_provider:
                self._record_upstox_success(endpoint="/v2/market-quote/quotes", transport="rest", now=now)
            return value
        if request.name == "technical_1m":
            candles = self.technical_loader(symbol, "1m", 5)
            if self._using_default_technical_loader:
                self._record_upstox_success(endpoint="historical_candle", transport="rest", now=now)
            return self.technical_scorer(symbol, candles).model_dump(mode="json")
        if request.name == "technical_5m":
            candles = self.technical_loader(symbol, "5m", 10)
            if self._using_default_technical_loader:
                self._record_upstox_success(endpoint="historical_candle", transport="rest", now=now)
            return self.technical_scorer(symbol, candles).model_dump(mode="json")
        if request.name == "sentiment":
            return self.sentiment_scorer(symbol, now=now, window_minutes=240).model_dump(mode="json")
        if request.name == "fundamentals":
            return self.fundamentals_fetcher(symbol).model_dump(mode="json")
        if request.name == "india_vix":
            return dict(self.vix_fetcher().value)
        if request.name == "put_call_ratio":
            return dict(self.put_call_ratio_fetcher(symbol).value)
        if request.name == "options_chain_snapshot":
            return dict(self.options_chain_fetcher(symbol).value)
        if request.name == "delivery_percentage":
            return dict(self.delivery_percentage_fetcher(symbol).value)
        if request.name == "fii_dii_flows":
            return dict(self.fii_fetcher().value)
        if request.name == "economic_calendar":
            return dict(self.economic_calendar_fetcher(days_ahead=1).value)
        if request.name == "corporate_actions":
            return dict(self.corporate_actions_fetcher(watchlist=[symbol]).value)
        if request.name == "news_delta":
            briefs = fetch_news_briefs(symbol=symbol, start_at=last_sampled_at or started_at, end_at=now)
            headline_ids = [str(item.get("headline_id") or "") for item in briefs if item.get("headline_id")]
            return {"count": len(headline_ids), "headline_ids": headline_ids}
        raise ValueError(f"Unsupported monitor datapoint {request.name!r}.")

    def _build_monitor_evidence_summary(
        self,
        row: MonitorPlanRow,
        plan: MonitorPlan,
        *,
        ended_at: datetime,
        status: Literal["condition_hit", "timeout", "cancelled", "replaced", "manual"],
        triggered_condition: MonitorCondition | None = None,
    ) -> MonitorEvidenceSummary:
        samples = list(reversed(list_monitor_samples(monitor_plan_id=row.id, limit=500)))
        datapoints: dict[str, MonitorEvidencePoint] = {}
        new_headline_ids: list[str] = []
        for sample in samples:
            name = str(sample["datapoint_name"])
            value = sample["payload"].get("value")
            sampled_at = _parse_iso_datetime(sample.get("sampled_at"))
            point = datapoints.get(name)
            if point is None:
                point = MonitorEvidencePoint(latest=value, first=value, sample_count=0, last_sampled_at=sampled_at)
                datapoints[name] = point
            point.latest = value
            point.sample_count += 1
            point.last_sampled_at = sampled_at
            numeric = self._monitor_numeric_observation(value)
            if numeric is not None:
                point.min_value = numeric if point.min_value is None else min(point.min_value, numeric)
                point.max_value = numeric if point.max_value is None else max(point.max_value, numeric)
            if name == "news_delta" and isinstance(value, dict):
                for headline_id in value.get("headline_ids", []):
                    if headline_id and headline_id not in new_headline_ids:
                        new_headline_ids.append(str(headline_id))
        return MonitorEvidenceSummary(
            monitor_plan_id=row.id,
            objective=plan.objective,
            started_at=row.started_at,
            ended_at=ended_at,
            status=status,
            triggered_condition=triggered_condition,
            datapoints=datapoints,
            new_headline_ids=new_headline_ids,
            total_samples=len(samples),
        )

    def _evaluate_monitor_conditions(
        self,
        plan: MonitorPlan,
        summary: MonitorEvidenceSummary,
    ) -> MonitorCondition | None:
        for condition in plan.conditions:
            point = summary.datapoints.get(condition.datapoint)
            if point is None:
                continue
            latest = point.latest
            if condition.kind == "new_brief":
                if isinstance(latest, dict) and int(latest.get("count") or 0) > 0:
                    return condition
                continue
            observed = _field_path_get(latest, condition.field_path)
            if condition.kind == "numeric_gte":
                try:
                    if observed is not None and float(observed) >= float(condition.value):
                        return condition
                except (TypeError, ValueError):
                    continue
            elif condition.kind == "numeric_lte":
                try:
                    if observed is not None and float(observed) <= float(condition.value):
                        return condition
                except (TypeError, ValueError):
                    continue
            elif condition.kind == "field_equals" and observed == condition.value:
                return condition
            elif condition.kind == "field_not_equals" and observed is not None and observed != condition.value:
                return condition
        return None

    async def process_monitor_plans_once(self, *, limit: int = 50) -> list[ExecutionResult]:
        if self._upstox_degraded_mode:
            return []
        current_time = self._now()
        rows = [
            MonitorPlanRow.model_validate(item)
            for item in list_monitor_plans(due_before=current_time, limit=limit)
        ]
        results: list[ExecutionResult] = []
        for row in rows:
            current_time = self._now()
            plan_payload = row.payload.get("monitor_plan") if isinstance(row.payload.get("monitor_plan"), dict) else None
            if plan_payload is None:
                failed = row.model_copy(update={"status": "failed", "reason": "missing_monitor_plan", "next_check_at": None})
                self._save_monitor_plan(failed, reason="failed")
                continue
            plan = MonitorPlan.model_validate(plan_payload)
            payload = dict(row.payload)
            datapoint_state = dict(payload.get("datapoint_state") or {})
            due_requests: list[MonitorDatapointRequest] = []
            for request in plan.datapoints:
                state = datapoint_state.get(request.name, {}) if isinstance(datapoint_state.get(request.name), dict) else {}
                last_sampled_at = _parse_iso_datetime(state.get("last_sampled_at"))
                interval_seconds = self._monitor_datapoint_interval_seconds(request, plan.base_cadence_seconds)
                if last_sampled_at is None or current_time >= last_sampled_at + timedelta(seconds=interval_seconds):
                    due_requests.append(request)
            collection_failed = False
            for request in due_requests:
                state = datapoint_state.get(request.name, {}) if isinstance(datapoint_state.get(request.name), dict) else {}
                last_sampled_at = _parse_iso_datetime(state.get("last_sampled_at"))
                try:
                    value = self._collect_monitor_datapoint(
                        row.symbol,
                        request,
                        started_at=row.started_at,
                        last_sampled_at=last_sampled_at,
                        now=current_time,
                    )
                except Exception as error:
                    suppress_error = False
                    if self._using_default_quote_provider or self._using_default_technical_loader or _is_upstox_related_error(error):
                        suppress_error = self._handle_upstox_failure(
                            error,
                            context=f"monitor:{request.name}",
                            symbol=row.symbol,
                            snapshot=self.broker.snapshot(),
                            now=current_time,
                        )
                    payload["datapoint_state"] = datapoint_state
                    updated = row.model_copy(
                        update={
                            "last_polled_at": current_time,
                            "next_check_at": current_time + timedelta(seconds=plan.base_cadence_seconds),
                            "reason": f"sample_error:{request.name}",
                            "payload": payload,
                        }
                    )
                    self._save_monitor_plan(updated, reason="sample_error")
                    if not suppress_error:
                        self._record_event(
                            "error",
                            level="error",
                            symbol=row.symbol,
                            debate_id=row.source_debate_id,
                            payload={
                                "reason": "monitor_sample_failed",
                                "datapoint": request.name,
                                "message": str(error),
                                "error_kind": _upstox_error_kind(error),
                                "endpoint": _upstox_endpoint(error, f"monitor:{request.name}"),
                            },
                        )
                    collection_failed = True
                    break
                sample_row = insert_monitor_sample(
                    MonitorSampleRow(
                        monitor_plan_id=row.id,
                        symbol=row.symbol,
                        datapoint_name=request.name,
                        sampled_at=current_time,
                        payload={"value": value},
                    )
                )
                self._record_monitor_sample_event(sample_row)
                datapoint_state[request.name] = {"last_sampled_at": current_time.isoformat(), "last_value": value}
            if collection_failed:
                if self._upstox_degraded_mode:
                    break
                continue
            payload["datapoint_state"] = datapoint_state
            updated_row = row.model_copy(update={"last_polled_at": current_time, "payload": payload})
            timed_out = current_time >= row.expires_at
            summary = self._build_monitor_evidence_summary(
                updated_row,
                plan,
                ended_at=current_time,
                status="timeout" if timed_out else "manual",
            )
            condition = self._evaluate_monitor_conditions(plan, summary)
            if condition is not None or timed_out:
                terminal_status = "triggered" if condition is not None else "expired"
                terminal_reason = "condition_hit" if condition is not None else "timeout"
                terminal_row = updated_row.model_copy(
                    update={
                        "status": terminal_status,
                        "triggered_at": current_time,
                        "next_check_at": None,
                        "reason": terminal_reason,
                        "payload": {
                            **payload,
                            "last_evidence": summary.model_dump(mode="json"),
                            "triggered_condition": condition.model_dump(mode="json") if condition is not None else None,
                        },
                    }
                )
                saved_terminal = self._save_monitor_plan(terminal_row, reason=terminal_reason)
                trigger = Trigger(
                    kind="monitor",
                    symbol=row.symbol,
                    headline_id=row.headline_id,
                    details={
                        "monitor_plan_id": row.id,
                        "reason": terminal_reason,
                        "monitor_objective": row.objective,
                        "monitor_evidence": summary.model_dump(mode="json"),
                        "triggered_condition": condition.model_dump(mode="json") if condition is not None else None,
                    },
                    triggered_at=current_time,
                )
                try:
                    result = await self.process_trigger(trigger)
                except Exception as error:
                    reactivated = saved_terminal.model_copy(
                        update={
                            "status": "active",
                            "next_check_at": current_time + timedelta(seconds=plan.base_cadence_seconds),
                            "reason": str(error),
                        }
                    )
                    self._save_monitor_plan(reactivated, reason="reopen_failed")
                    self._record_event(
                        "error",
                        level="error",
                        symbol=row.symbol,
                        debate_id=row.source_debate_id,
                        payload={"reason": "monitor_reopen_failed", "message": str(error)},
                    )
                    continue
                results.append(result)
                if result.status == "debate_limit":
                    reactivated = saved_terminal.model_copy(
                        update={
                            "status": "active",
                            "next_check_at": current_time + timedelta(seconds=plan.base_cadence_seconds),
                            "reason": "debate_limit",
                            "payload": {**saved_terminal.payload, "last_reopen_result": result.model_dump(mode="json")},
                        }
                    )
                    self._save_monitor_plan(reactivated, reason="debate_limit")
                else:
                    completed = saved_terminal.model_copy(
                        update={
                            "status": "completed",
                            "follow_up_debate_id": result.debate_state.debate_id if result.debate_state is not None else None,
                            "reason": result.status,
                            "payload": {**saved_terminal.payload, "last_reopen_result": result.model_dump(mode="json")},
                        }
                    )
                    self._save_monitor_plan(completed, reason="completed")
                continue
            next_check_at = self._next_monitor_check_at(updated_row, plan, datapoint_state, now=current_time)
            steady_row = updated_row.model_copy(update={"next_check_at": next_check_at, "reason": None})
            self._save_monitor_plan(steady_row, emit_event=False)
        if rows:
            self._record_heartbeat(
                snapshot=self.broker.snapshot(),
                payload={"cycle": "process_monitor_plans_once", "processed": len(rows)},
            )
        return results

    def list_active_monitor_plans(self) -> list[MonitorPlanRow]:
        return [MonitorPlanRow.model_validate(item) for item in list_monitor_plans(active_only=True, limit=50)]

    def extend_monitor(self, symbol: str, *, minutes: int, source: str = "telegram") -> MonitorPlanRow:
        payload = fetch_active_monitor_plan(symbol)
        if payload is None:
            raise RuntimeError(f"No active monitor exists for {symbol.upper()}.")
        row = MonitorPlanRow.model_validate(payload)
        updated = row.model_copy(update={"expires_at": row.expires_at + timedelta(minutes=max(1, int(minutes))), "reason": f"extended_by_{source}"})
        return self._save_monitor_plan(updated, reason="extended")

    def set_monitor_cadence(self, symbol: str, *, cadence_seconds: int, source: str = "telegram") -> MonitorPlanRow:
        payload = fetch_active_monitor_plan(symbol)
        if payload is None:
            raise RuntimeError(f"No active monitor exists for {symbol.upper()}.")
        row = MonitorPlanRow.model_validate(payload)
        plan_payload = row.payload.get("monitor_plan") if isinstance(row.payload.get("monitor_plan"), dict) else {}
        plan = self._normalize_monitor_plan(row.symbol, MonitorPlan.model_validate(plan_payload) if plan_payload else None)
        plan = plan.model_copy(update={"base_cadence_seconds": max(15, int(cadence_seconds))})
        updated = row.model_copy(
            update={
                "base_cadence_seconds": plan.base_cadence_seconds,
                "next_check_at": self._now() + timedelta(seconds=plan.base_cadence_seconds),
                "reason": f"cadence_updated_by_{source}",
                "payload": {**row.payload, "monitor_plan": plan.model_dump(mode="json")},
            }
        )
        return self._save_monitor_plan(updated, reason="cadence_updated")

    def pause_monitor(self, symbol: str, *, source: str = "telegram") -> MonitorPlanRow:
        payload = fetch_active_monitor_plan(symbol)
        if payload is None:
            raise RuntimeError(f"No active monitor exists for {symbol.upper()}.")
        row = MonitorPlanRow.model_validate(payload)
        updated = row.model_copy(update={"status": "paused", "next_check_at": None, "reason": f"paused_by_{source}"})
        return self._save_monitor_plan(updated, reason="paused")

    def resume_monitor_plan(self, symbol: str, *, source: str = "telegram") -> MonitorPlanRow:
        payload = fetch_active_monitor_plan(symbol)
        if payload is None:
            raise RuntimeError(f"No active monitor exists for {symbol.upper()}.")
        row = MonitorPlanRow.model_validate(payload)
        if row.status != "paused":
            return row
        updated = row.model_copy(update={"status": "active", "next_check_at": self._now(), "reason": f"resumed_by_{source}"})
        return self._save_monitor_plan(updated, reason="resumed")

    def cancel_monitor(self, symbol: str, *, source: str = "telegram") -> MonitorPlanRow:
        payload = fetch_active_monitor_plan(symbol)
        if payload is None:
            raise RuntimeError(f"No active monitor exists for {symbol.upper()}.")
        row = MonitorPlanRow.model_validate(payload)
        updated = row.model_copy(update={"status": "cancelled", "next_check_at": None, "triggered_at": self._now(), "reason": f"cancelled_by_{source}"})
        return self._save_monitor_plan(updated, reason="cancelled")

    async def _notify_fill(self, fill: Fill, decision: TradeDecision) -> None:
        if hasattr(self.notifier, "post_fill"):
            await _maybe_await(self.notifier.post_fill(fill, decision))

    async def _notify_alert(self, text: str) -> None:
        if hasattr(self.notifier, "post_alert"):
            await _maybe_await(self.notifier.post_alert(text))

    def _schedule_alert_deduped(self, key: str, text: str, *, now: datetime | None = None) -> None:
        current_time = now or self._now()
        cooldown_until = self._alert_cooldowns.get(key)
        if cooldown_until is not None and current_time < cooldown_until:
            return
        self._alert_cooldowns[key] = current_time + timedelta(seconds=max(60, settings.ERROR_ALERT_COOLDOWN_SECONDS))
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            LOGGER.warning("Skipped alert outside a running event loop: %s", text)
            return
        loop.create_task(self._notify_alert(text))

    def _upsert_upstox_connection_heartbeat(
        self,
        *,
        status: str,
        connected: bool,
        now: datetime | None = None,
        transport: str | None = None,
        endpoint: str | None = None,
        failure_kind: str | None = None,
        message: str | None = None,
        retryable: bool | None = None,
        auth_source: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        current_time = now or self._now()
        heartbeat_payload = {
            "fresh_for_seconds": max(120, settings.PENDING_ACTION_POLL_INTERVAL_SECONDS * 2),
            "connected": connected,
            "transport": transport,
            "endpoint": endpoint,
            "failure_kind": failure_kind,
            "message": message,
            "retryable": retryable,
            "auth_source": auth_source or resolve_live_access_token_source(),
            "degraded_mode": self._upstox_degraded_mode,
            "suppressed_failures": self._upstox_suppressed_failures,
            "last_checked_at": current_time.isoformat(),
            "last_success_at": self._upstox_last_success_at.isoformat() if self._upstox_last_success_at else None,
            "last_failure_at": self._upstox_last_failure_at.isoformat() if self._upstox_last_failure_at else None,
            "last_endpoint": self._upstox_last_endpoint,
            "last_transport": self._upstox_last_transport,
        }
        if payload:
            heartbeat_payload.update(payload)
        upsert_service_heartbeat(
            {
                "service": "upstox_connection",
                "status": status,
                "last_seen_at": current_time,
                "payload": heartbeat_payload,
            }
        )
        self._upstox_last_heartbeat_update = current_time

    def _should_probe_upstox_connection_on_startup(self) -> bool:
        return (
            getattr(self.broker, "mode", None) == "live"
            or self._using_default_quote_provider
            or self._using_default_technical_loader
            or self._using_default_fundamentals_fetcher
        )

    def _upstox_connection_probe_due(self, *, now: datetime | None = None) -> bool:
        if not self._should_probe_upstox_connection_on_startup():
            return False
        current_time = now or self._now()
        if self._upstox_last_heartbeat_update is None:
            return True
        freshness_window = max(120, settings.PENDING_ACTION_POLL_INTERVAL_SECONDS * 2)
        probe_after_seconds = max(30, freshness_window // 2)
        return (current_time - self._upstox_last_heartbeat_update).total_seconds() >= probe_after_seconds

    def _record_upstox_success(
        self,
        *,
        endpoint: str,
        transport: str,
        now: datetime | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        current_time = now or self._now()
        if self._upstox_degraded_mode:
            return
        if (
            self._upstox_last_heartbeat_update is not None
            and (current_time - self._upstox_last_heartbeat_update).total_seconds() < 15
            and self._upstox_last_endpoint == endpoint
            and self._upstox_last_transport == transport
        ):
            return
        self._upstox_failure_streak = 0
        self._upstox_failure_kind = None
        self._upstox_recovery_successes = 0
        self._upstox_suppressed_failures = 0
        self._upstox_last_error = None
        self._upstox_last_success_at = current_time
        self._upstox_last_endpoint = endpoint
        self._upstox_last_transport = transport
        self._upsert_upstox_connection_heartbeat(
            status="ok",
            connected=True,
            now=current_time,
            transport=transport,
            endpoint=endpoint,
            auth_source=resolve_live_access_token_source(),
            payload=payload,
        )

    def _handle_upstox_failure(
        self,
        error: Exception,
        *,
        context: str,
        snapshot: PortfolioSnapshot | None = None,
        symbol: str | None = None,
        now: datetime | None = None,
        transport: str = "rest",
        degrade_immediately: bool = False,
    ) -> bool:
        current_time = now or self._now()
        current_snapshot = snapshot or self.broker.snapshot()
        failure_kind = _upstox_error_kind(error)
        endpoint = _upstox_endpoint(error, context)
        auth_source = _upstox_auth_source(error)
        retryable = _upstox_retryable(error)
        message = str(error)
        self._upstox_last_error = message
        self._upstox_last_failure_at = current_time
        self._upstox_last_endpoint = endpoint
        self._upstox_last_transport = transport
        if failure_kind in UPSTOX_INCIDENT_FAILURE_KINDS:
            if self._upstox_failure_kind == failure_kind:
                self._upstox_failure_streak += 1
            else:
                self._upstox_failure_kind = failure_kind
                self._upstox_failure_streak = 1
                self._upstox_suppressed_failures = 0
                self._upstox_recovery_successes = 0
            threshold = (
                1
                if degrade_immediately and failure_kind == "auth"
                else max(1, settings.UPSTOX_NETWORK_DEGRADE_THRESHOLD)
            )
            self._upsert_upstox_connection_heartbeat(
                status="degraded",
                connected=False,
                now=current_time,
                transport=transport,
                endpoint=endpoint,
                failure_kind=failure_kind,
                message=message,
                retryable=retryable,
                auth_source=auth_source,
                payload={"context": context, "failure_streak": self._upstox_failure_streak},
            )
            if self._upstox_degraded_mode and self._upstox_failure_streak < threshold:
                self._upstox_suppressed_failures += 1
                self._upsert_upstox_connection_heartbeat(
                    status="degraded",
                    connected=False,
                    now=current_time,
                    transport=transport,
                    endpoint=endpoint,
                    failure_kind=failure_kind,
                    message=message,
                    retryable=retryable,
                    auth_source=auth_source,
                    payload={
                        "context": context,
                        "failure_streak": self._upstox_failure_streak,
                        "suppressed_failures": self._upstox_suppressed_failures,
                    },
                )
                return True
            if self._upstox_failure_streak >= threshold:
                if not self._upstox_degraded_mode:
                    self._upstox_degraded_mode = True
                    self._upstox_recovery_successes = 0
                    halt_reason = _upstox_incident_halt_reason(failure_kind)
                    if (not current_snapshot.halt_new_entries) or current_snapshot.halted_reason in UPSTOX_INCIDENT_HALT_REASONS:
                        self.broker.set_halt_new_entries(True, halt_reason)
                    degraded_snapshot = self.broker.snapshot()
                    self._record_event(
                        "fallback",
                        level="warning",
                        symbol=symbol,
                        payload={
                            "kind": "upstox_connection_degraded",
                            "failure_kind": failure_kind,
                            "message": message,
                            "endpoint": endpoint,
                            "transport": transport,
                            "auth_source": auth_source,
                        },
                        now=current_time,
                    )
                    self._record_heartbeat(
                        status="degraded",
                        snapshot=degraded_snapshot,
                        now=current_time,
                        payload={
                            "upstox_connection_status": "degraded",
                            "upstox_failure_kind": failure_kind,
                            "upstox_message": message,
                            "upstox_endpoint": endpoint,
                        },
                    )
                    alert_subject = "authentication" if failure_kind == "auth" else "network connectivity"
                    self._schedule_alert_deduped(
                        f"upstox-incident:{failure_kind}",
                        (
                            f"Upstox {alert_subject} degraded at {endpoint}. "
                            "New debate-driven entries are paused until recovery."
                        ),
                        now=current_time,
                    )
                else:
                    self._upstox_suppressed_failures += 1
                self._upsert_upstox_connection_heartbeat(
                    status="degraded",
                    connected=False,
                    now=current_time,
                    transport=transport,
                    endpoint=endpoint,
                    failure_kind=failure_kind,
                    message=message,
                    retryable=retryable,
                    auth_source=auth_source,
                    payload={
                        "context": context,
                        "failure_streak": self._upstox_failure_streak,
                        "suppressed_failures": self._upstox_suppressed_failures,
                    },
                )
                return True
            return False
        self._upsert_upstox_connection_heartbeat(
            status="degraded",
            connected=False,
            now=current_time,
            transport=transport,
            endpoint=endpoint,
            failure_kind=failure_kind,
            message=message,
            retryable=retryable,
            auth_source=auth_source,
            payload={"context": context},
        )
        return False

    def _probe_upstox_connection_on_startup(self) -> None:
        if not self._upstox_connection_probe_due():
            return
        current_time = self._now()
        client = UpstoxClient()
        try:
            profile = client.get_profile()
        except Exception as error:
            self._handle_upstox_failure(
                error,
                context="/v2/user/profile",
                snapshot=self.broker.snapshot(),
                now=current_time,
                transport="probe",
                degrade_immediately=True,
            )
            return
        finally:
            client.close()
        self._record_upstox_success(
            endpoint="/v2/user/profile",
            transport="probe",
            now=current_time,
            payload={"probe": "startup", "user_id": profile.get("user_id")},
        )

    def _probe_upstox_connection_if_due(self) -> None:
        if self._upstox_degraded_mode:
            return
        if not self._upstox_connection_probe_due():
            return
        current_time = self._now()
        client = UpstoxClient()
        try:
            profile = client.get_profile()
        except Exception as error:
            self._handle_upstox_failure(
                error,
                context="/v2/user/profile",
                snapshot=self.broker.snapshot(),
                now=current_time,
                transport="probe",
                degrade_immediately=True,
            )
            return
        finally:
            client.close()
        self._record_upstox_success(
            endpoint="/v2/user/profile",
            transport="probe",
            now=current_time,
            payload={"probe": "periodic", "user_id": profile.get("user_id")},
        )

    async def _probe_upstox_recovery_if_needed(self) -> None:
        if not self._upstox_degraded_mode:
            return
        current_time = self._now()
        client = UpstoxClient()
        try:
            profile = client.get_profile()
        except Exception as error:
            self._handle_upstox_failure(
                error,
                context="/v2/user/profile",
                snapshot=self.broker.snapshot(),
                now=current_time,
                transport="probe",
            )
            return
        finally:
            client.close()

        self._upstox_last_success_at = current_time
        self._upstox_last_endpoint = "/v2/user/profile"
        self._upstox_last_transport = "probe"
        self._upstox_recovery_successes += 1
        threshold = max(1, settings.UPSTOX_NETWORK_RECOVERY_SUCCESS_THRESHOLD)
        if self._upstox_recovery_successes < threshold:
            self._upsert_upstox_connection_heartbeat(
                status="degraded",
                connected=True,
                now=current_time,
                transport="probe",
                endpoint="/v2/user/profile",
                auth_source=resolve_live_access_token_source(),
                message="Recovery probe succeeded; waiting for confirmation.",
                payload={
                    "recovery_successes": self._upstox_recovery_successes,
                    "required_recovery_successes": threshold,
                    "user_id": profile.get("user_id"),
                },
            )
            return

        self._upstox_degraded_mode = False
        self._upstox_failure_streak = 0
        self._upstox_failure_kind = None
        self._upstox_recovery_successes = 0
        self._upstox_suppressed_failures = 0
        self._upstox_last_error = None
        if self.broker.snapshot().halted_reason in UPSTOX_INCIDENT_HALT_REASONS:
            self.broker.set_halt_new_entries(False, None)
        recovered_snapshot = self.broker.snapshot()
        self._record_event(
            "fallback",
            level="info",
            payload={
                "kind": "upstox_connection_recovered",
                "endpoint": "/v2/user/profile",
                "transport": "probe",
                "auth_source": resolve_live_access_token_source(),
            },
            now=current_time,
        )
        self._record_heartbeat(
            status="ok",
            snapshot=recovered_snapshot,
            now=current_time,
            payload={"upstox_connection_status": "ok", "upstox_recovered": True},
        )
        self._upsert_upstox_connection_heartbeat(
            status="ok",
            connected=True,
            now=current_time,
            transport="probe",
            endpoint="/v2/user/profile",
            auth_source=resolve_live_access_token_source(),
            message="Recovery probe succeeded.",
            payload={"user_id": profile.get("user_id")},
        )
        self._schedule_alert_deduped(
            "upstox-incident:recovered",
            "Upstox connectivity recovered. Debate-driven entries can resume.",
            now=current_time,
        )

    def _portfolio_exposure(self, snapshot: PortfolioSnapshot | None = None) -> tuple[float, float]:
        current = snapshot or self.broker.snapshot()
        values = [position.market_value() for position in current.positions]
        gross = round(sum(abs(value) for value in values), 6)
        net = round(sum(values), 6)
        return gross, net

    def _record_portfolio_snapshot(
        self,
        snapshot: PortfolioSnapshot | None = None,
        *,
        reason: str,
        now: datetime | None = None,
    ) -> None:
        current = snapshot or self.broker.snapshot()
        gross, net = self._portfolio_exposure(current)
        insert_portfolio_snapshot(
            {
                "timestamp": (now or self._now()).isoformat(),
                "cash": current.cash,
                "equity": current.current_equity,
                "realized_pnl": current.realized_pnl_day,
                "unrealized_pnl": current.unrealized_pnl,
                "day_pnl": current.current_equity - current.start_of_day_equity,
                "open_positions": current.open_positions_count(),
                "gross_exposure": gross,
                "net_exposure": net,
                "payload": {
                    "reason": reason,
                    "halt_new_entries": current.halt_new_entries,
                    "halted_reason": current.halted_reason,
                    "positions": [position.model_dump(mode="json") for position in current.positions],
                },
            }
        )

    _ERROR_DEDUPE_TTL = timedelta(minutes=5)

    def _apply_error_dedupe(
        self,
        *,
        event_type: Any,
        level: Any,
        symbol: str | None,
        payload: dict[str, Any] | None,
        now: datetime,
    ) -> Any:
        if event_type != "error" or level != "error":
            return level
        reason = (payload or {}).get("reason")
        if not isinstance(reason, str) or not reason:
            return level
        key = (symbol, reason)
        cutoff = now - self._ERROR_DEDUPE_TTL
        stale = [k for k, v in self._recent_error_keys.items() if v < cutoff]
        for k in stale:
            self._recent_error_keys.pop(k, None)
        last_seen = self._recent_error_keys.get(key)
        self._recent_error_keys[key] = now
        if last_seen is not None and last_seen >= cutoff:
            return "warning"
        return level

    def _record_event(
        self,
        event_type: SystemEventRow.model_fields["event_type"].annotation,
        *,
        level: SystemEventRow.model_fields["level"].annotation = "info",
        symbol: str | None = None,
        debate_id: str | None = None,
        trade_id: str | None = None,
        payload: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> None:
        current_time = now or self._now()
        effective_level = self._apply_error_dedupe(
            event_type=event_type,
            level=level,
            symbol=symbol,
            payload=payload,
            now=current_time,
        )
        insert_system_event(
            {
                "source": "orchestrator",
                "event_type": event_type,
                "level": effective_level,
                "symbol": symbol,
                "debate_id": debate_id,
                "trade_id": trade_id,
                "created_at": current_time,
                "payload": payload or {},
            }
        )

    def _record_heartbeat(
        self,
        *,
        status: ServiceHeartbeatRow.model_fields["status"].annotation = "ok",
        snapshot: PortfolioSnapshot | None = None,
        now: datetime | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        current = snapshot or self.broker.snapshot()
        current_time = now or self._now()
        heartbeat_payload = {
            "fresh_for_seconds": max(120, settings.NEWS_POLL_INTERVAL_SECONDS * 2),
            "watchlist_size": len(self.watchlist),
            "debates_used_today": self.count_debates_fn(_trade_day(current_time)),
            "pending_actions": count_pending_actions(unresolved_only=True),
            "active_monitors": count_monitor_plans(active_only=True),
            "halt_new_entries": current.halt_new_entries,
            "halted_reason": current.halted_reason,
            "paused": current.halted_reason == "paused_by_operator",
            "manual_kill_active": current.halted_reason == "manual_kill",
            "open_positions": current.open_positions_count(),
            "equity": current.current_equity,
            "last_run_at": current_time.isoformat(),
        }
        if payload:
            heartbeat_payload.update(payload)
        upsert_service_heartbeat(
            {
                "service": "orchestrator",
                "status": status,
                "last_seen_at": current_time,
                "payload": heartbeat_payload,
            }
        )
        self._record_event(
            "heartbeat",
            level="warning" if status != "ok" else "info",
            payload={"service": "orchestrator", **heartbeat_payload},
            now=current_time,
        )

    def _halt_veto(self, snapshot: PortfolioSnapshot) -> RiskVeto:
        reason_map: dict[str, tuple[str, str]] = {
            "budget_exhausted": ("Monthly LLM budget kill-switch is active.", "budget_exhausted"),
            "max_daily_loss": ("Daily drawdown kill-switch is active.", "max_daily_loss"),
            "paused_by_operator": ("Operator pause is active. Resume before starting new debates.", "paused_by_operator"),
            "manual_kill": ("Manual kill-switch is active. Resume before starting new debates.", "manual_kill"),
            "upstox_connection_degraded": (
                "Upstox connectivity is degraded. New debate-driven entries remain paused until recovery.",
                "upstox_connection_degraded",
            ),
            "upstox_auth_invalid": (
                "Upstox authentication is invalid. Refresh the token before starting new debate-driven entries.",
                "upstox_auth_invalid",
            ),
        }
        reason, rule = reason_map.get(
            snapshot.halted_reason or "",
            ("Daily drawdown kill-switch is active.", "max_daily_loss"),
        )
        return RiskVeto(reason=reason, rule=rule)

    async def _run_debate(self, debate_input: DebateInput) -> DebateState:
        result = self.debate_runner(debate_input)
        if inspect.isawaitable(result):
            try:
                return await asyncio.wait_for(result, timeout=DEBATE_RUN_TIMEOUT_SECONDS)
            except asyncio.TimeoutError as error:
                raise RuntimeError(f"Debate timed out after {DEBATE_RUN_TIMEOUT_SECONDS:.1f}s.") from error
        return result

    def _debate_has_terminal_event(self, debate_id: str) -> bool:
        events = list_system_events(debate_id=debate_id, limit=20)
        return any(event["event_type"] in {"debate_completed", "error"} for event in events)

    def _persist_debate_state(self, state: DebateState) -> None:
        upsert_debate(
            debate_id=state.debate_id,
            symbol=state.symbol,
            created_at=state.created_at,
            payload=state.model_dump(mode="json"),
        )

    def _sync_debate_memory(self, state: DebateState) -> DebateState:
        sync_started_at = self._now()
        updated = state.model_copy(
            update={
                "memory_sync_last_attempt_at": sync_started_at,
                "memory_sync_attempts": state.memory_sync_attempts + 1,
            }
        )
        try:
            result = memory_upsert(
                "debate",
                updated.transcript_summary(),
                {
                    "debate_id": updated.debate_id,
                    "symbol": updated.symbol,
                    "decision": updated.decision.model_dump(mode="json") if updated.decision else None,
                },
            )
        except Exception as error:
            return updated.model_copy(update={"memory_sync_last_error": str(error)})
        synced_at = getattr(result, "timestamp", sync_started_at)
        return updated.model_copy(update={"memory_synced_at": synced_at, "memory_sync_last_error": None})

    def _memory_sync_retry_due(self, state: DebateState, *, now: datetime) -> bool:
        if state.status != "completed" or state.memory_synced_at is not None:
            return False
        if state.memory_sync_attempts >= MEMORY_SYNC_MAX_ATTEMPTS:
            return False
        if state.memory_sync_last_attempt_at is None:
            return True
        backoff_seconds = min(
            3600,
            MEMORY_SYNC_BASE_BACKOFF_SECONDS * (2 ** max(state.memory_sync_attempts - 1, 0)),
        )
        return now >= state.memory_sync_last_attempt_at + timedelta(seconds=backoff_seconds)

    def _retry_unsynced_completed_debates(self, *, limit: int = 20) -> int:
        retried = 0
        current_time = self._now()
        for payload in list_debates(status="completed", limit=200):
            state = DebateState.model_validate(payload)
            if not self._memory_sync_retry_due(state, now=current_time):
                continue
            updated = self._sync_debate_memory(state)
            self._persist_debate_state(updated)
            if updated.memory_synced_at is None and updated.memory_sync_last_error:
                insert_system_event(
                    {
                        "source": "debate_graph",
                        "event_type": "error",
                        "level": "warning",
                        "symbol": updated.symbol,
                        "debate_id": updated.debate_id,
                        "payload": {
                            "reason": "memory_sync_failed",
                            "message": updated.memory_sync_last_error,
                            "attempt": updated.memory_sync_attempts,
                        },
                    }
                )
            retried += 1
            if retried >= limit:
                break
        return retried

    def _reconcile_stale_running_debates(self, *, limit: int = 100) -> int:
        reconciled = 0
        stale_before = self._now() - STALE_DEBATE_AFTER
        for payload in list_debates(status="running", created_before=stale_before, limit=limit):
            state = DebateState.model_validate(payload)
            if self._debate_has_terminal_event(state.debate_id):
                continue
            reason = (
                f"stale_running_reconciled: no terminal debate event was recorded within "
                f"{int(STALE_DEBATE_AFTER.total_seconds() // 60)} minutes."
            )
            failed_state = state.model_copy(update={"status": "failed", "failure_reason": reason})
            self._persist_debate_state(failed_state)
            insert_system_event(
                {
                    "source": "debate_graph",
                    "event_type": "error",
                    "level": "warning",
                    "symbol": failed_state.symbol,
                    "debate_id": failed_state.debate_id,
                    "payload": {"reason": "stale_running_reconciled", "message": reason},
                }
            )
            reconciled += 1
        if reconciled >= 5:
            insert_system_event(
                {
                    "source": "orchestrator",
                    "event_type": "error",
                    "level": "error",
                    "payload": {
                        "reason": "stale_debate_burst",
                        "message": f"Reconciled {reconciled} stale running debates in a single cycle.",
                        "count": reconciled,
                    },
                }
            )
        return reconciled

    def _touch_dashboard_refresh(
        self,
        *,
        reason: str,
        snapshot: PortfolioSnapshot | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        current = snapshot or self.broker.snapshot()
        heartbeat_payload = {
            "reason": reason,
            "open_positions": current.open_positions_count(),
            "source": "orchestrator",
        }
        if payload:
            heartbeat_payload.update(payload)
        if self.snapshot_refresher is not None and hasattr(self.snapshot_refresher, "touch"):
            try:
                self.snapshot_refresher.touch(reason=reason, payload=heartbeat_payload)
                return
            except Exception as error:
                self._record_event(
                    "error",
                    level="error",
                    payload={"reason": "snapshot_touch_failed", "message": str(error)},
                )

        current_time = self._now()
        upsert_service_heartbeat(
            {
                "service": "dashboard_refresh",
                "status": "ok",
                "last_seen_at": current_time,
                "payload": {
                    "fresh_for_seconds": settings.DASHBOARD_SNAPSHOT_INTERVAL_SECONDS * 2,
                    **heartbeat_payload,
                },
            }
        )
        self._record_event(
            "heartbeat",
            payload={
                "service": "dashboard_refresh",
                "fresh_for_seconds": settings.DASHBOARD_SNAPSHOT_INTERVAL_SECONDS * 2,
                **heartbeat_payload,
            },
            now=current_time,
        )

    def _refresh_snapshots(
        self,
        symbol: str | None = None,
        *,
        event_type: str | None = None,
        last_brief_id: str | None = None,
        last_debate_id: str | None = None,
        trigger_state: str | None = None,
        reason: str = "runtime",
    ) -> None:
        if self.snapshot_refresher is None:
            self._touch_dashboard_refresh(
                reason=reason,
                payload={"symbol": symbol} if symbol is not None else None,
            )
            return
        try:
            if symbol is not None and hasattr(self.snapshot_refresher, "refresh_symbol"):
                self.snapshot_refresher.refresh_symbol(
                    symbol,
                    event_type=event_type,
                    last_brief_id=last_brief_id,
                    last_debate_id=last_debate_id,
                    trigger_state=trigger_state,
                )
            if hasattr(self.snapshot_refresher, "refresh_portfolio"):
                self.snapshot_refresher.refresh_portfolio(reason=reason)
        except Exception as error:
            self._record_event(
                "error",
                level="error",
                symbol=symbol,
                debate_id=last_debate_id,
                payload={"reason": "snapshot_refresh_failed", "message": str(error)},
            )

    def _debate_limit_reached(self, now: datetime) -> bool:
        return self.count_debates_fn(_trade_day(now)) >= get_debate_daily_limit()

    def _distance_to_stop_ratio(self, position, last_price: float) -> float | None:
        if position.stop_loss is None or position.stop_loss <= 0:
            return None
        if position.side == "LONG":
            total = position.average_price - position.stop_loss
            consumed = position.average_price - last_price
        else:
            total = position.stop_loss - position.average_price
            consumed = last_price - position.average_price
        if total <= 0:
            return None
        return consumed / total

    def _save_position_state(self, position) -> None:
        saver = getattr(self.broker, "save_position", None)
        if callable(saver):
            saver(position)

    def _target_crossed(self, position, last_price: float) -> bool:
        if position.target is None or position.target <= 0:
            return False
        if position.side == "LONG":
            return last_price >= position.target
        return last_price <= position.target

    def _active_trailing_stop_hit(self, position, last_price: float) -> bool:
        if position.active_trailing_stop is None or position.active_trailing_stop <= 0:
            return False
        if position.side == "LONG":
            return last_price <= position.active_trailing_stop
        return last_price >= position.active_trailing_stop

    def _position_age_minutes(self, position, *, now: datetime) -> float | None:
        opened_at = getattr(position, "opened_at", None)
        if opened_at is None:
            return None
        return max(0.0, round((now - opened_at).total_seconds() / 60, 2))

    def _refresh_active_trailing_stop(self, position) -> None:
        if position.trail_armed_at is None:
            return
        try:
            candles = self.technical_loader(position.symbol, "5m", 10)
            technical = self.technical_scorer(position.symbol, candles)
        except Exception:
            return
        generated_at = technical.generated_at.astimezone(UTC)
        if position.trailing_reference_at is not None and generated_at <= position.trailing_reference_at:
            return
        atr_14 = float(getattr(technical, "atr_14", 0.0) or 0.0)
        if atr_14 <= 0:
            position.trailing_reference_at = generated_at
            position.updated_at = self._now()
            self._save_position_state(position)
            return
        if position.side == "LONG":
            anchor = float(position.highest_price_since_entry or position.last_price or position.average_price)
            candidate = round(max(0.0, anchor - (DETERMINISTIC_ATR_TRAIL_MULTIPLIER * atr_14)), 6)
            if position.stop_loss is not None and position.stop_loss > 0:
                candidate = max(candidate, float(position.stop_loss))
            position.active_trailing_stop = (
                candidate if position.active_trailing_stop is None else max(float(position.active_trailing_stop), candidate)
            )
        else:
            anchor = float(position.lowest_price_since_entry or position.last_price or position.average_price)
            candidate = round(max(0.0, anchor + (DETERMINISTIC_ATR_TRAIL_MULTIPLIER * atr_14)), 6)
            if position.stop_loss is not None and position.stop_loss > 0:
                candidate = min(candidate, float(position.stop_loss))
            position.active_trailing_stop = (
                candidate if position.active_trailing_stop is None else min(float(position.active_trailing_stop), candidate)
            )
        position.trailing_reference_at = generated_at
        position.updated_at = self._now()
        self._save_position_state(position)

    def _deterministic_exit_hit(self, position, last_price: float, *, now: datetime) -> str | None:
        if position.side == "LONG":
            if position.stop_loss is not None and last_price <= position.stop_loss:
                return "stop_loss"
        else:
            if position.stop_loss is not None and last_price >= position.stop_loss:
                return "stop_loss"
        if position.exit_policy == "target_then_atr_trail":
            if position.trail_armed_at is None and self._target_crossed(position, last_price):
                position.trail_armed_at = now
                position.updated_at = now
                self._save_position_state(position)
            if position.trail_armed_at is not None:
                self._refresh_active_trailing_stop(position)
                if self._active_trailing_stop_hit(position, last_price):
                    return "atr_trailing_stop"
        elif self._target_crossed(position, last_price):
            return "target"
        age_minutes = self._position_age_minutes(position, now=now)
        if position.time_exit_minutes is not None and age_minutes is not None and age_minutes >= float(position.time_exit_minutes):
            return "time_exit"
        return None

    def _exit_decision(self, position, price: float, *, reason: str) -> TradeDecision:
        return TradeDecision(
            action="SELL" if position.side == "LONG" else "COVER",
            symbol=position.symbol,
            quantity=position.quantity,
            entry_price=price,
            stop_loss=position.stop_loss or 0.0,
            target=position.target or 0.0,
            confidence=1.0,
            reasoning=reason,
            dissenting_view="deterministic exit",
            debate_id=position.debate_id or "system",
        )

    async def enforce_kill_switch(self) -> bool:
        snapshot = self.broker.snapshot()
        drawdown = 0.0
        if snapshot.start_of_day_equity > 0:
            drawdown = (snapshot.start_of_day_equity - snapshot.current_equity) / snapshot.start_of_day_equity
        if drawdown >= self.risk_engine.max_daily_loss_pct and not snapshot.halt_new_entries:
            self.broker.set_halt_new_entries(True, "max_daily_loss")
            self._record_event(
                "kill_switch",
                level="warning",
                payload={"kind": "max_daily_loss", "drawdown": drawdown, "threshold": self.risk_engine.max_daily_loss_pct},
            )
            self._record_heartbeat(status="degraded", snapshot=self.broker.snapshot(), payload={"drawdown": drawdown})
            self._record_portfolio_snapshot(self.broker.snapshot(), reason="kill_switch_max_daily_loss")
            await self._notify_alert(
                f"Daily drawdown reached {drawdown:.2%}. New debate-driven entries are now halted."
            )
            return True
        spend = self.risk_engine.spend_provider()
        if spend > self.risk_engine.monthly_budget_inr and not snapshot.halt_new_entries:
            self.broker.set_halt_new_entries(True, "budget_exhausted")
            self._record_event(
                "kill_switch",
                level="warning",
                payload={
                    "kind": "budget_exhausted",
                    "estimated_spend_inr": spend,
                    "threshold_inr": self.risk_engine.monthly_budget_inr,
                },
            )
            self._record_heartbeat(status="degraded", snapshot=self.broker.snapshot(), payload={"estimated_spend_inr": spend})
            self._record_portfolio_snapshot(self.broker.snapshot(), reason="kill_switch_budget_exhausted")
            await self._notify_alert(
                f"Estimated LLM spend reached Rs {spend:.2f}. New debate-driven entries are now halted."
            )
            return True
        return False

    def poll_news_triggers(self) -> list[Trigger]:
        briefs = list(self.news_fetcher(limit=50))
        claims = self._recent_news_trigger_claims(limit=max(len(briefs) * 20, 500))

        # Phase 1: Collect unclaimed (headline_id, symbol) pairs grouped by symbol
        symbol_briefs: dict[str, list[dict[str, Any]]] = {}
        for brief in sorted(briefs, key=lambda row: str(row.get("generated_at", ""))):
            headline_id = str(brief.get("headline_id") or "")
            if not headline_id:
                continue
            if str(brief.get("time_sensitivity") or "").lower() not in {"immediate", "intraday"}:
                continue
            eligible_symbols = _normalized_brief_symbols(brief)
            if not eligible_symbols:
                continue
            claimed_symbols = claims.setdefault(headline_id, set())
            for symbol in eligible_symbols:
                if symbol not in claimed_symbols:
                    symbol_briefs.setdefault(symbol, []).append(brief)
                    claimed_symbols.add(symbol)

        # Phase 2: Build one clustered trigger per symbol
        max_cluster_size = 10
        triggers: list[Trigger] = []
        for symbol, briefs_for_symbol in symbol_briefs.items():
            if len(briefs_for_symbol) > max_cluster_size:
                briefs_for_symbol = sorted(
                    briefs_for_symbol,
                    key=lambda b: int(b.get("magnitude") or 0),
                    reverse=True,
                )[:max_cluster_size]
            headline_ids = [str(b["headline_id"]) for b in briefs_for_symbol]
            most_recent = max(briefs_for_symbol, key=lambda b: str(b.get("generated_at", "")))
            try:
                triggered_at = datetime.fromisoformat(str(most_recent["generated_at"]).replace("Z", "+00:00"))
            except (KeyError, ValueError):
                triggered_at = self._now()
            triggers.append(
                Trigger(
                    kind="news",
                    symbol=symbol,
                    headline_id=headline_ids[0],
                    headline_ids=headline_ids,
                    details={
                        "headline_id": headline_ids[0],
                        "headline_ids": headline_ids,
                        "cluster_size": len(headline_ids),
                    },
                    triggered_at=triggered_at,
                )
            )
        return triggers

    def poll_manual_triggers(self, *, limit: int = 50) -> list[Trigger]:
        dashboard_events = list_system_events(source="dashboard", event_type="trigger", limit=max(limit * 10, 100))
        claimed_request_ids = {
            request_id
            for event in list_system_events(source="orchestrator", event_type="trigger", limit=max(limit * 20, 200))
            if str((event.get("payload") or {}).get("kind") or "").lower() == "manual"
            for request_id in [_request_id_from_payload(event.get("payload"))]
            if request_id is not None
        }

        current_trade_day = _trade_day(self._now())
        triggers: list[Trigger] = []
        for event in reversed(dashboard_events):
            payload = event.get("payload") or {}
            if str(payload.get("kind") or "").lower() != "manual":
                continue
            request_id = str(payload.get("request_id") or event["id"])
            if request_id in claimed_request_ids:
                continue
            triggered_at = datetime.fromisoformat(str(event["created_at"]).replace("Z", "+00:00"))
            if _trade_day(triggered_at) != current_trade_day:
                continue
            symbol = str(event.get("symbol") or payload.get("symbol") or "").strip().upper()
            if not symbol:
                continue
            triggers.append(
                Trigger(
                    kind="manual",
                    symbol=symbol,
                    triggered_at=triggered_at,
                    details={
                        "request_id": request_id,
                        "requested_at": event["created_at"],
                        "requested_by": event.get("source"),
                    },
                )
            )
            if len(triggers) >= limit:
                break
        return triggers

    def poll_indicator_triggers(self, symbols: list[str] | None = None) -> list[Trigger]:
        if self._upstox_degraded_mode:
            return []
        symbols = symbols or self.watchlist
        triggers: list[Trigger] = []
        for symbol in symbols:
            normalized = symbol.upper()
            try:
                candles = self.technical_loader(normalized, "1d", 120)
                technical = self.technical_scorer(normalized, candles)
                if self._using_default_technical_loader:
                    self._record_upstox_success(endpoint="historical_candle", transport="rest")
            except Exception as error:
                current_time = self._now()
                current_snapshot = self.broker.snapshot()
                suppress_error = False
                if self._using_default_technical_loader or _is_upstox_related_error(error):
                    suppress_error = self._handle_upstox_failure(
                        error,
                        context="historical_candle",
                        symbol=normalized,
                        snapshot=current_snapshot,
                        now=current_time,
                    )
                if not suppress_error:
                    self._record_event(
                        "error",
                        level="error",
                        symbol=normalized,
                        payload={
                            "reason": "indicator_refresh_failed",
                            "message": str(error),
                            "error_kind": _upstox_error_kind(error),
                            "endpoint": _upstox_endpoint(error, "historical_candle"),
                        },
                        now=current_time,
                    )
                self._record_heartbeat(
                    status="degraded",
                    snapshot=current_snapshot,
                    now=current_time,
                    payload={
                        "indicator_symbol": normalized,
                        "indicator_error": str(error),
                        "upstox_failure_kind": _upstox_error_kind(error),
                    },
                )
                self._touch_dashboard_refresh(
                    reason="indicator_refresh_failed",
                    snapshot=current_snapshot,
                    payload={"symbol": normalized},
                )
                if self._upstox_degraded_mode:
                    break
                continue

            signature = (technical.macd_state, technical.vwap_status)
            previous = self._indicator_state.get(normalized)
            if previous is not None and previous != signature:
                triggers.append(
                    Trigger(
                        kind="indicator",
                        symbol=normalized,
                        details={"from": previous, "to": signature},
                        triggered_at=self._now(),
                    )
                )
            elif previous is None and technical.macd_cross_age_min is not None and technical.macd_cross_age_min <= 15:
                triggers.append(
                    Trigger(
                        kind="indicator",
                        symbol=normalized,
                        details={"to": signature},
                        triggered_at=self._now(),
                    )
                )
            self._indicator_state[normalized] = signature
        return triggers

    async def _execute_decision(
        self,
        decision: TradeDecision,
        trigger: Trigger,
        *,
        pending_action: PendingActionRow | None = None,
    ) -> ExecutionResult:
        session_status = self._market_session_status()
        if is_entry_action(decision.action) and not session_status.is_open:
            queued = self._requeue_entry_decision_for_market_session(
                trigger=trigger,
                decision=decision,
                snapshot=self.broker.snapshot(),
                session_status=session_status,
                pending_action=pending_action,
            )
            self._record_heartbeat(
                snapshot=self.broker.snapshot(),
                payload={
                    "last_decision_status": "queued",
                    "pending_action_id": queued.id,
                    "last_trigger_symbol": trigger.symbol,
                },
            )
            await self._notify_alert(f"{trigger.symbol} execution was queued. {session_status.reason}")
            return ExecutionResult(
                status="queued",
                trigger=trigger,
                decision=decision,
                note=self._market_session_note(session_status),
                pending_action_id=queued.id,
            )
        try:
            fill = self.broker.place(decision)
        except Exception as error:
            if self._is_recoverable_place_error(error):
                queued = self._queue_retry_decision(
                    trigger=trigger,
                    decision=decision,
                    reason="recoverable_place_error",
                    error=str(error),
                    pending_action=pending_action,
                )
                self._record_heartbeat(
                    status="degraded",
                    snapshot=self.broker.snapshot(),
                    payload={
                        "last_decision_status": "queued",
                        "pending_action_id": queued.id,
                        "last_error": str(error),
                    },
                )
                await self._notify_alert(
                    f"{decision.symbol} execution was queued for retry after broker error: {error}"
                )
                return ExecutionResult(
                    status="queued",
                    trigger=trigger,
                    decision=decision,
                    note=str(error),
                    pending_action_id=queued.id,
                )
            self._record_event(
                "error",
                level="error",
                symbol=decision.symbol,
                debate_id=decision.debate_id,
                payload={
                    "reason": "broker_place_failed",
                    "message": str(error),
                    "decision": decision.model_dump(mode="json"),
                },
            )
            raise

        self._record_event(
            "order_submitted",
            symbol=fill.symbol,
            debate_id=decision.debate_id,
            trade_id=fill.id,
            payload={"fill": fill.model_dump(mode="json"), "decision": decision.model_dump(mode="json")},
        )
        self._record_event(
            "fill",
            symbol=fill.symbol,
            debate_id=decision.debate_id,
            trade_id=fill.id,
            payload={"fill": fill.model_dump(mode="json")},
        )
        self._refresh_snapshots(
            fill.symbol,
            event_type=trigger.kind,
            last_brief_id=trigger.headline_id,
            last_debate_id=decision.debate_id,
            trigger_state="filled",
            reason="filled",
        )
        self._record_portfolio_snapshot(self.broker.snapshot(), reason="post_fill")
        self._record_heartbeat(
            snapshot=self.broker.snapshot(),
            payload={"last_decision_status": "filled", "last_trade_id": fill.id},
        )
        if pending_action is not None:
            self._resolve_pending_action(
                pending_action,
                status="filled",
                reason="filled",
                trade_id=fill.id,
                extra_payload={"fill": fill.model_dump(mode="json")},
            )
        await self._notify_fill(fill, decision)
        return ExecutionResult(
            status="filled",
            trigger=trigger,
            decision=decision,
            fill=fill,
            pending_action_id=pending_action.id if pending_action is not None else None,
        )

    async def process_trigger(
        self,
        trigger: Trigger,
        *,
        pending_action: PendingActionRow | None = None,
        emit_trigger_event: bool = True,
    ) -> ExecutionResult:
        request_id = _trigger_request_id(trigger)
        if emit_trigger_event:
            self._record_event(
                "trigger",
                symbol=trigger.symbol,
                payload={
                    "kind": trigger.kind,
                    "request_id": request_id,
                    "headline_id": trigger.headline_id,
                    "headline_ids": trigger.headline_ids,
                    "cluster_size": len(trigger.headline_ids) if trigger.headline_ids else 1,
                    "details": trigger.details,
                    "triggered_at": trigger.triggered_at.isoformat(),
                    "pending_action_id": pending_action.id if pending_action is not None else None,
                },
                now=trigger.triggered_at,
            )
        await self.enforce_kill_switch()
        snapshot = self.broker.snapshot()
        if snapshot.halt_new_entries and trigger.kind in {"news", "indicator", "manual", "monitor"}:
            veto = self._halt_veto(snapshot)
            self._record_event(
                "risk_veto",
                level="warning",
                symbol=trigger.symbol,
                payload={
                    "kind": trigger.kind,
                    "request_id": request_id,
                    "rule": veto.rule,
                    "reason": veto.reason,
                    "details": trigger.details,
                },
                now=trigger.triggered_at,
            )
            # Queue retry for transient halts (Upstox connectivity/auth) so the
            # trigger is re-processed once the incident clears, instead of being
            # permanently lost to deduplication.
            queued_id = pending_action.id if pending_action is not None else None
            if snapshot.halted_reason in UPSTOX_INCIDENT_HALT_REASONS and pending_action is None:
                queued = self._queue_retry_trigger(
                    trigger,
                    reason=f"Queued for retry after {snapshot.halted_reason} clears.",
                    snapshot=snapshot,
                )
                queued_id = queued.id
            return ExecutionResult(
                status="vetoed",
                trigger=trigger,
                risk_veto=veto,
                pending_action_id=queued_id,
            )
        session_status = self._market_session_status()
        if pending_action is None and not session_status.is_open:
            queue_reason = self._market_session_queue_reason(session_status)
            queued = self._queue_trigger_for_open(
                trigger,
                reason=queue_reason,
                snapshot=snapshot,
                session_status=session_status,
            )
            self._record_heartbeat(
                snapshot=snapshot,
                payload={
                    "last_decision_status": "queued",
                    "pending_action_id": queued.id,
                    "last_trigger_symbol": trigger.symbol,
                },
            )
            self._refresh_snapshots(
                trigger.symbol,
                event_type=trigger.kind,
                last_brief_id=trigger.headline_id,
                trigger_state="queued",
                reason="queued",
            )
            await self._notify_alert(
                f"{trigger.symbol} {trigger.kind} trigger was queued. {session_status.reason}"
            )
            return ExecutionResult(
                status="queued",
                trigger=trigger,
                note=self._market_session_note(session_status),
                pending_action_id=queued.id,
            )

        decision_time = self._now()
        debate_limit = get_debate_daily_limit()
        limit_note = f"Daily debate limit of {debate_limit} is already exhausted."
        if self._debate_limit_reached(decision_time):
            self._record_event(
                "alert",
                level="warning",
                symbol=trigger.symbol,
                payload={
                    "kind": trigger.kind,
                    "request_id": request_id,
                    "headline_id": trigger.headline_id,
                    "reason": "debate_limit",
                    "limit": debate_limit,
                    "message": limit_note,
                },
                now=decision_time,
            )
            return ExecutionResult(
                status="debate_limit",
                trigger=trigger,
                note=limit_note,
                pending_action_id=pending_action.id if pending_action is not None else None,
            )

        debate_input = self._build_debate_input_for_trigger(trigger, snapshot, pending_action=pending_action)
        self._record_event(
            "debate_started",
            symbol=trigger.symbol,
            debate_id=getattr(debate_input, "debate_id", None),
            payload={
                "kind": trigger.kind,
                "request_id": request_id,
                "headline_id": trigger.headline_id,
                "headline_ids": trigger.headline_ids,
                "cluster_size": len(trigger.headline_ids) if trigger.headline_ids else 1,
                "trigger_details": trigger.details,
                "portfolio": snapshot.model_dump(mode="json"),
                "debate_input": debate_input.model_dump(mode="json"),
            },
            now=decision_time,
        )
        self._record_heartbeat(
            snapshot=snapshot,
            now=decision_time,
            payload={
                "last_decision_status": "debating",
                "last_trigger_symbol": trigger.symbol,
                "request_id": request_id,
            },
        )
        try:
            debate_state = await self._run_debate(debate_input)
        except DebateBudgetExceeded as error:
            current_time = self._now()
            current_snapshot = self.broker.snapshot()
            self._record_event(
                "alert",
                level="warning",
                symbol=trigger.symbol,
                debate_id=getattr(debate_input, "debate_id", None),
                payload={
                    "kind": trigger.kind,
                    "request_id": request_id,
                    "headline_id": trigger.headline_id,
                    "reason": "debate_limit",
                    "limit": debate_limit,
                    "message": str(error),
                },
                now=current_time,
            )
            self._record_heartbeat(
                snapshot=current_snapshot,
                now=current_time,
                payload={"last_decision_status": "debate_limit"},
            )
            self._touch_dashboard_refresh(
                reason="debate_limit",
                snapshot=current_snapshot,
                payload={"symbol": trigger.symbol},
            )
            return ExecutionResult(
                status="debate_limit",
                trigger=trigger,
                note=str(error),
            )
        except Exception as error:
            current_time = self._now()
            current_snapshot = self.broker.snapshot()
            self._record_event(
                "error",
                level="error",
                symbol=trigger.symbol,
                payload={
                    "reason": "debate_failed",
                    "message": str(error),
                    "kind": trigger.kind,
                    "request_id": request_id,
                    "headline_id": trigger.headline_id,
                },
                now=current_time,
            )
            if self._is_recoverable_debate_error(error):
                queued = self._queue_retry_trigger(
                    trigger,
                    reason="recoverable_debate_error",
                    snapshot=current_snapshot,
                    error=str(error),
                    pending_action=pending_action,
                )
                self._record_heartbeat(
                    status="degraded",
                    snapshot=current_snapshot,
                    now=current_time,
                    payload={
                        "last_decision_status": "queued",
                        "pending_action_id": queued.id,
                        "last_error": str(error),
                    },
                )
                await self._notify_alert(
                    f"{trigger.symbol} debate was queued for retry after model error: {error}"
                )
                return ExecutionResult(
                    status="queued",
                    trigger=trigger,
                    note=str(error),
                    pending_action_id=queued.id,
                )
            self._record_heartbeat(
                status="degraded",
                snapshot=current_snapshot,
                now=current_time,
                payload={"last_decision_status": "error", "last_error": str(error)},
            )
            raise
        decision = debate_state.decision
        self._record_event(
            "debate_completed",
            symbol=trigger.symbol,
            debate_id=debate_state.debate_id,
            payload={
                "kind": trigger.kind,
                "request_id": request_id,
                "decision": decision.model_dump(mode="json") if decision is not None else None,
                "transcript_count": len(debate_state.transcript),
                "tool_calls": [tool_call.model_dump(mode="json") for tool_call in debate_state.tool_calls],
            },
            now=self._now(),
        )
        if decision is None:
            self._refresh_snapshots(trigger.symbol, event_type=trigger.kind, last_brief_id=trigger.headline_id, last_debate_id=debate_state.debate_id, trigger_state="no_decision", reason="no_decision")
            self._record_heartbeat(snapshot=self.broker.snapshot(), payload={"last_decision_status": "no_decision"})
            return ExecutionResult(
                status="no_decision",
                trigger=trigger,
                debate_state=debate_state,
                note="No TradeDecision.",
                pending_action_id=pending_action.id if pending_action is not None else None,
            )
        if decision.action == "HOLD" or decision.quantity <= 0:
            if decision.monitor_plan is not None:
                monitor_row, blocking_pending = self._start_monitor_plan(
                    trigger=trigger,
                    debate_state=debate_state,
                    decision=decision,
                    pending_action=pending_action,
                )
                if blocking_pending is not None:
                    self._record_heartbeat(
                        snapshot=self.broker.snapshot(),
                        payload={
                            "last_decision_status": "queued",
                            "pending_action_id": blocking_pending.id,
                            "monitor_blocked": True,
                        },
                    )
                    return ExecutionResult(
                        status="queued",
                        trigger=trigger,
                        debate_state=debate_state,
                        decision=decision,
                        note="Monitor plan was skipped because execution is already pending for this symbol.",
                        pending_action_id=blocking_pending.id,
                    )
                if monitor_row is not None:
                    await self._notify_alert(
                        f"{trigger.symbol} entered monitor mode: {monitor_row.objective}"
                    )
                    return ExecutionResult(
                        status="monitoring",
                        trigger=trigger,
                        debate_state=debate_state,
                        decision=decision,
                        note=monitor_row.objective,
                        monitor_plan_id=monitor_row.id,
                    )
            self._refresh_snapshots(trigger.symbol, event_type=trigger.kind, last_brief_id=trigger.headline_id, last_debate_id=debate_state.debate_id, trigger_state="hold", reason="hold")
            self._record_heartbeat(snapshot=self.broker.snapshot(), payload={"last_decision_status": "hold"})
            return ExecutionResult(
                status="hold",
                trigger=trigger,
                debate_state=debate_state,
                decision=decision,
                pending_action_id=pending_action.id if pending_action is not None else None,
            )

        veto = self.risk_engine.check(
            decision,
            snapshot,
            technical=debate_input.technical,
            now=decision_time,
            vix=debate_input.vix,
        )
        if veto is not None:
            if veto.rule in {"max_daily_loss", "budget_exhausted"}:
                self.broker.set_halt_new_entries(True, veto.rule)
            self._record_event(
                "risk_veto",
                level="warning",
                symbol=trigger.symbol,
                debate_id=debate_state.debate_id,
                payload={
                    "kind": trigger.kind,
                    "rule": veto.rule,
                    "reason": veto.reason,
                    "decision": decision.model_dump(mode="json"),
                },
            )
            self._record_heartbeat(
                status="degraded" if veto.rule in {"max_daily_loss", "budget_exhausted"} else "ok",
                snapshot=self.broker.snapshot(),
                payload={"last_decision_status": "vetoed", "last_veto_rule": veto.rule},
            )
            self._refresh_snapshots(
                trigger.symbol,
                event_type=trigger.kind,
                last_brief_id=trigger.headline_id,
                last_debate_id=debate_state.debate_id,
                trigger_state="vetoed",
                reason="vetoed",
            )
            return ExecutionResult(
                status="vetoed",
                trigger=trigger,
                debate_state=debate_state,
                decision=decision,
                risk_veto=veto,
                pending_action_id=pending_action.id if pending_action is not None else None,
            )

        result = await self._execute_decision(decision, trigger, pending_action=pending_action)
        return result.model_copy(update={"debate_state": debate_state})

    async def process_pending_actions_once(
        self,
        *,
        limit: int = 50,
        action_modes: tuple[str, ...] | None = None,
    ) -> list[ExecutionResult]:
        current_time = self._now()
        rows = [
            PendingActionRow.model_validate(item)
            for item in list_pending_actions(unresolved_only=True, due_before=current_time, limit=max(limit * 4, limit))
        ]
        if action_modes is not None:
            allowed = {mode.lower() for mode in action_modes}
            rows = [row for row in rows if row.action_mode.lower() in allowed]
        rows.sort(
            key=lambda row: (
                0 if row.action_mode == "retry_decision" else 1 if row.action_mode == "recheck_trigger" else 2,
                row.next_check_at or row.created_at,
                row.updated_at,
                row.created_at,
            )
        )
        rows = rows[:limit]
        results: list[ExecutionResult] = []
        for row in rows:
            current_time = self._now()
            ttl_deadline = self._pending_action_ttl_deadline(row)
            if ttl_deadline is not None and current_time >= ttl_deadline:
                self._resolve_pending_action(
                    row,
                    status="expired",
                    reason="ttl_expired_during_downtime",
                    extra_payload={
                        "ttl_deadline": ttl_deadline.isoformat(),
                        "time_sensitivity": self._pending_action_time_sensitivity(row),
                        "age_seconds": (current_time - row.created_at).total_seconds(),
                    },
                )
                continue
            session_status = self._market_session_status(current_time)
            if not session_status.is_open:
                if row.action_mode == "retry_decision":
                    decision_payload = row.payload.get("decision") if isinstance(row.payload.get("decision"), dict) else None
                    trigger_payload = row.payload.get("trigger") if isinstance(row.payload.get("trigger"), dict) else None
                    if decision_payload is not None and trigger_payload is not None:
                        decision = TradeDecision.model_validate(decision_payload)
                        if is_entry_action(decision.action):
                            trigger = Trigger.model_validate(trigger_payload)
                            self._requeue_entry_decision_for_market_session(
                                trigger=trigger,
                                decision=decision,
                                snapshot=self.broker.snapshot(),
                                session_status=session_status,
                                pending_action=row,
                            )
                            continue
                self._reschedule_pending_action(
                    row,
                    reason=self._market_session_queue_reason(session_status),
                    next_check_at=self._market_session_next_check_at(
                        session_status,
                        current_time=current_time,
                        attempt_count=row.attempt_count + 1,
                    ),
                    extra_payload=self._market_session_payload(session_status),
                )
                continue

            if row.action_mode == "recheck_trigger":
                trigger_payload = row.payload.get("trigger") if isinstance(row.payload.get("trigger"), dict) else None
                if trigger_payload is None:
                    self._resolve_pending_action(row, status="failed", reason="missing_trigger_payload")
                    continue
                trigger = Trigger.model_validate(trigger_payload)
                active = self._upsert_pending_action(
                    row.model_copy(
                        update={
                            "status": "rechecking",
                            "updated_at": current_time,
                            "payload": {
                                **row.payload,
                                "queue_reason": "rechecking",
                            },
                        }
                    ),
                    reason="rechecking",
                )
                try:
                    result = await self.process_trigger(trigger, pending_action=active, emit_trigger_event=False)
                except Exception as error:
                    self._reschedule_pending_action(active, reason="recheck_failed", error=str(error), status="queued")
                    self._record_heartbeat(
                        status="degraded",
                        snapshot=self.broker.snapshot(),
                        payload={"last_decision_status": "queued", "last_error": str(error)},
                    )
                    continue
                results.append(result)
                if result.status in {"hold", "vetoed", "no_decision"}:
                    reason = result.note or (result.risk_veto.reason if result.risk_veto is not None else result.status)
                    self._resolve_pending_action(active, status=result.status, reason=reason)
                    await self._notify_alert(f"{trigger.symbol} pending action resolved as {result.status}: {reason}")
                elif result.status == "monitoring":
                    self._resolve_pending_action(
                        active,
                        status="hold",
                        reason="monitoring_started",
                        extra_payload={
                            "monitor_plan_id": result.monitor_plan_id,
                            "monitor_objective": result.note,
                            "follow_up_debate_id": (
                                result.debate_state.debate_id if result.debate_state is not None else None
                            ),
                        },
                    )
                elif result.status == "debate_limit":
                    self._reschedule_pending_action(active, reason="debate_limit", status="queued")
                continue

            decision_payload = row.payload.get("decision") if isinstance(row.payload.get("decision"), dict) else None
            if decision_payload is None:
                self._resolve_pending_action(row, status="failed", reason="missing_decision_payload")
                continue
            trigger_payload = row.payload.get("trigger") if isinstance(row.payload.get("trigger"), dict) else {}
            trigger = Trigger.model_validate(
                {
                    "kind": row.trigger_kind or "manual",
                    "symbol": row.symbol,
                    "headline_id": row.headline_id,
                    "details": {
                        **(trigger_payload.get("details", {}) if isinstance(trigger_payload, dict) else {}),
                        "pending_action_id": row.id,
                    },
                    "triggered_at": trigger_payload.get("triggered_at") or row.created_at.isoformat(),
                }
            )
            decision = TradeDecision.model_validate(decision_payload)
            active = self._upsert_pending_action(
                row.model_copy(
                    update={
                        "status": "retrying",
                        "updated_at": current_time,
                        "payload": {
                            **row.payload,
                            "queue_reason": "retrying",
                        },
                    }
                ),
                reason="retrying",
            )
            try:
                result = await self._execute_decision(decision, trigger, pending_action=active)
            except Exception as error:
                self._reschedule_pending_action(active, reason="retry_failed", error=str(error), status="retrying")
                self._record_heartbeat(
                    status="degraded",
                    snapshot=self.broker.snapshot(),
                    payload={"last_decision_status": "queued", "last_error": str(error)},
                )
                continue
            results.append(result)
        if rows:
            self._record_heartbeat(
                snapshot=self.broker.snapshot(),
                payload={"cycle": "process_pending_actions_once", "processed": len(rows)},
            )
        return results

    async def process_manual(self, symbol: str) -> ExecutionResult:
        return await self.process_trigger(Trigger(kind="manual", symbol=symbol.upper(), triggered_at=self._now()))

    async def pause(self, *, source: str = "telegram", reason: str = "operator_pause") -> PortfolioSnapshot:
        self.broker.set_halt_new_entries(True, "paused_by_operator")
        snapshot = self.broker.snapshot()
        now = self._now()
        self._record_event(
            "command",
            level="warning",
            payload={"source": source, "action": "pause", "reason": reason},
            now=now,
        )
        self._refresh_snapshots(reason="pause")
        self._record_heartbeat(status="degraded", snapshot=snapshot, payload={"command": "pause", "reason": reason})
        self._record_portfolio_snapshot(snapshot, reason="operator_pause", now=now)
        return snapshot

    async def resume(self, *, source: str = "telegram", reason: str = "operator_resume") -> PortfolioSnapshot:
        snapshot = self.broker.snapshot()
        current_reason = snapshot.halted_reason
        cleared = current_reason in {"paused_by_operator", "manual_kill"}
        if cleared:
            self.broker.set_halt_new_entries(False, None)
            snapshot = self.broker.snapshot()
        now = self._now()
        self._record_event(
            "command",
            payload={
                "source": source,
                "action": "resume",
                "reason": reason,
                "cleared": cleared,
                "previous_halted_reason": current_reason,
            },
            now=now,
        )
        self._refresh_snapshots(reason="resume")
        self._record_heartbeat(
            status="ok" if cleared or not snapshot.halt_new_entries else "degraded",
            snapshot=snapshot,
            payload={"command": "resume", "cleared": cleared, "previous_halted_reason": current_reason},
        )
        self._record_portfolio_snapshot(snapshot, reason="operator_resume", now=now)
        return snapshot

    async def kill(self, *, source: str = "telegram", reason: str = "manual_kill") -> list[Fill]:
        self.broker.set_halt_new_entries(True, "manual_kill")
        fills = self.broker.flatten_all(reason=reason)
        now = self._now()
        self._record_event(
            "command",
            level="warning",
            payload={"source": source, "action": "kill", "reason": reason, "fills": len(fills)},
            now=now,
        )
        self._record_event(
            "kill_switch",
            level="warning",
            payload={"source": source, "action": "kill", "reason": reason, "fills": len(fills)},
            now=now,
        )
        for fill in fills:
            decision = TradeDecision(
                action=fill.side,
                symbol=fill.symbol,
                quantity=fill.quantity,
                entry_price=fill.price,
                stop_loss=0.0,
                target=0.0,
                confidence=1.0,
                reasoning=reason,
                dissenting_view="manual kill",
                debate_id=fill.debate_id,
            )
            self._record_event(
                "exit",
                symbol=fill.symbol,
                debate_id=fill.debate_id,
                trade_id=fill.id,
                payload={"fill": fill.model_dump(mode="json"), "reason": reason},
                now=fill.timestamp,
            )
            await self._notify_fill(fill, decision)
        snapshot = self.broker.snapshot()
        self._refresh_snapshots(reason="kill")
        self._record_portfolio_snapshot(snapshot, reason="manual_kill", now=now)
        self._record_heartbeat(status="degraded", snapshot=snapshot, payload={"command": "kill", "fills": len(fills)})
        return fills

    async def handle_market_data_partition(
        self,
        *,
        stale_for_seconds: float,
        source: str = "market_data_stream",
    ) -> list[Fill]:
        self._record_event(
            "fallback",
            level="warning",
            payload={
                "kind": "network_partition",
                "source": source,
                "stale_for_seconds": round(stale_for_seconds, 6),
            },
        )
        await self._notify_alert(
            (
                f"Upstox market-data stream was stale for {stale_for_seconds:.0f}s. "
                "Flattening positions via REST fallback and halting new entries."
            )
        )
        fills = await self.kill(source=source, reason="network_partition")
        self._record_heartbeat(
            status="degraded",
            snapshot=self.broker.snapshot(),
            payload={
                "fallback": "network_partition",
                "stale_for_seconds": round(stale_for_seconds, 6),
                "fills_flattened": len(fills),
            },
        )
        return fills

    async def monitor_market_data(
        self,
        *,
        symbols: list[str] | None = None,
        max_runtime_seconds: float | None = None,
    ):
        supervisor = LiveMarketSupervisor(
            self,
            symbols=symbols or self.watchlist,
            tick_stream_factory=self.tick_stream_factory,
            stale_after_seconds=settings.UPSTOX_STREAM_STALE_AFTER_SECONDS,
            idle_check_seconds=settings.UPSTOX_STREAM_IDLE_CHECK_SECONDS,
            now_provider=self._now,
        )
        return await supervisor.run(max_runtime_seconds=max_runtime_seconds)

    async def monitor_positions_once(self) -> list[ExecutionResult]:
        results: list[ExecutionResult] = []
        snapshot = self.broker.snapshot()
        current_time = self._now()
        session_open = self.session_clock.is_regular_session_open(current_time)
        for position in snapshot.positions:
            try:
                last_price = float(self.quote_provider(position.symbol))
                if self._using_default_quote_provider:
                    self._record_upstox_success(
                        endpoint="/v2/market-quote/quotes",
                        transport="rest",
                        now=current_time,
                    )
            except Exception as error:
                fallback_price = position.last_price if position.last_price is not None else position.average_price
                suppress_error = False
                if self._using_default_quote_provider or _is_upstox_related_error(error):
                    suppress_error = self._handle_upstox_failure(
                        error,
                        context="/v2/market-quote/quotes",
                        symbol=position.symbol,
                        snapshot=self.broker.snapshot(),
                        now=current_time,
                    )
                if not suppress_error:
                    self._record_event(
                        "error",
                        level="error",
                        symbol=position.symbol,
                        debate_id=position.debate_id,
                        payload={
                            "reason": "quote_refresh_failed",
                            "message": str(error),
                            "error_kind": _upstox_error_kind(error),
                            "endpoint": _upstox_endpoint(error, "/v2/market-quote/quotes"),
                        },
                    )
                self._record_heartbeat(
                    status="degraded",
                    snapshot=self.broker.snapshot(),
                    payload={
                        "last_decision_status": "quote_refresh_failed",
                        "last_error": str(error),
                        "upstox_failure_kind": _upstox_error_kind(error),
                    },
                )
                if fallback_price is None:
                    continue
                last_price = float(fallback_price)
            try:
                self.broker.mark_to_market(position.symbol, last_price)
                refreshed = self.broker.snapshot().find_position(position.symbol)
                if refreshed is None:
                    continue

                current_time = self._now()
                exit_reason = self._deterministic_exit_hit(refreshed, last_price, now=current_time)
                if exit_reason is not None:
                    decision = self._exit_decision(refreshed, last_price, reason=f"deterministic_{exit_reason}")
                    trigger = Trigger(
                        kind="risk_check",
                        symbol=refreshed.symbol,
                        details={
                            "exit_reason": exit_reason,
                            "position_debate_id": refreshed.debate_id,
                            "origin_key": f"{refreshed.debate_id or refreshed.symbol}:exit:{exit_reason}",
                        },
                        triggered_at=current_time,
                    )
                    if not session_open:
                        queued = self._queue_retry_decision(
                            trigger=trigger,
                            decision=decision,
                            reason=f"market_closed_{exit_reason}",
                        )
                        results.append(
                            ExecutionResult(
                                status="queued",
                                trigger=trigger,
                                decision=decision,
                                note=f"Queued deterministic {exit_reason} exit until market open.",
                                pending_action_id=queued.id,
                            )
                        )
                        continue
                    result = await self._execute_decision(decision, trigger)
                    if result.fill is not None:
                        self._record_event(
                            "exit",
                            symbol=result.fill.symbol,
                            debate_id=decision.debate_id,
                            trade_id=result.fill.id,
                            payload={"fill": result.fill.model_dump(mode="json"), "reason": exit_reason},
                        )
                        self._refresh_snapshots(
                            result.fill.symbol,
                            event_type="risk_check",
                            last_debate_id=decision.debate_id,
                            trigger_state=f"exit_{exit_reason}",
                            reason=f"exit_{exit_reason}",
                        )
                        self._record_portfolio_snapshot(self.broker.snapshot(), reason=f"deterministic_{exit_reason}")
                        self._record_heartbeat(
                            snapshot=self.broker.snapshot(),
                            payload={"last_decision_status": "exit_filled", "last_trade_id": result.fill.id},
                        )
                        results.append(result.model_copy(update={"status": "exit_filled"}))
                    continue

                ratio = self._distance_to_stop_ratio(refreshed, last_price)
                if ratio is not None and ratio >= 0.8:
                    results.append(
                        await self.process_trigger(
                            Trigger(
                                kind="risk_check",
                                symbol=refreshed.symbol,
                                details={
                                    "distance_to_stop_ratio": round(ratio, 6),
                                    "position_debate_id": refreshed.debate_id,
                                    "origin_key": f"{refreshed.debate_id or refreshed.symbol}:stop_buffer",
                                },
                                triggered_at=self._now(),
                            )
                        )
                    )
            except Exception as exc:
                LOGGER.exception("Error monitoring position %s", position.symbol)
                self._record_event(
                    "error",
                    level="error",
                    symbol=position.symbol,
                    debate_id=position.debate_id,
                    payload={
                        "reason": "position_monitor_error",
                        "message": str(exc),
                    },
                )

        await self.enforce_kill_switch()
        self._record_portfolio_snapshot(self.broker.snapshot(), reason="monitor_positions_once")
        self._record_heartbeat(snapshot=self.broker.snapshot(), payload={"cycle": "monitor_positions_once"})
        return results

    async def run_once(self, *, symbols: list[str] | None = None) -> list[ExecutionResult]:
        results: list[ExecutionResult] = []
        if isinstance(self.broker, PaperBroker):
            self.broker.sync_cash()
        await self._probe_upstox_recovery_if_needed()
        self._probe_upstox_connection_if_due()
        reconciled_stale_debates = self._reconcile_stale_running_debates()
        retried_memory_syncs = self._retry_unsynced_completed_debates()
        results.extend(await self._process_trigger_batch(self.poll_manual_triggers(), batch_name="manual"))
        results.extend(await self._process_trigger_batch(self.poll_news_triggers(), batch_name="news"))
        results.extend(await self.process_pending_actions_once(limit=25))
        results.extend(await self.process_monitor_plans_once())
        results.extend(await self._process_trigger_batch(self.poll_indicator_triggers(symbols), batch_name="indicator"))
        results.extend(await self.monitor_positions_once())
        snapshot = self.broker.snapshot()
        self._record_portfolio_snapshot(snapshot, reason="run_once")
        self._record_heartbeat(
            snapshot=snapshot,
            payload={
                "cycle": "run_once",
                "results": [result.status for result in results],
                "reconciled_stale_debates": reconciled_stale_debates,
                "retried_memory_syncs": retried_memory_syncs,
            },
        )
        self._touch_dashboard_refresh(
            reason="run_once",
            snapshot=snapshot,
            payload={
                "results": [result.status for result in results],
                "reconciled_stale_debates": reconciled_stale_debates,
                "retried_memory_syncs": retried_memory_syncs,
            },
        )
        return results

    async def run_forever(self, *, symbols: list[str] | None = None, poll_interval_seconds: int = 60) -> None:
        self._probe_upstox_connection_on_startup()
        market_data_task: asyncio.Task[Any] | None = None
        if getattr(self.broker, "mode", None) == "live":
            market_data_task = asyncio.create_task(self.monitor_market_data(symbols=symbols))
        try:
            while True:
                try:
                    await self.run_once(symbols=symbols)
                except Exception as exc:
                    LOGGER.exception("run_once failed, will retry next cycle")
                    self._record_event(
                        "error",
                        level="error",
                        payload={
                            "reason": "run_once_crash",
                            "message": str(exc),
                        },
                    )
                sleep_seconds = poll_interval_seconds
                if count_pending_actions(unresolved_only=True) > 0:
                    sleep_seconds = min(sleep_seconds, settings.PENDING_ACTION_POLL_INTERVAL_SECONDS)
                if count_monitor_plans(active_only=True) > 0:
                    sleep_seconds = min(sleep_seconds, settings.MONITOR_POLL_INTERVAL_SECONDS)
                await asyncio.sleep(sleep_seconds)
        finally:
            if market_data_task is not None:
                market_data_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await market_data_task


def _build_broker(name: str, *, start_cash: float) -> PaperBroker | UpstoxBroker:
    if name == "paper":
        return PaperBroker(start_cash=start_cash)
    if name == "sandbox":
        return UpstoxBroker(sandbox=True)
    if name == "live":
        return UpstoxBroker(sandbox=False)
    raise ValueError(f"Unsupported broker {name!r}.")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the Phase 05 execution orchestrator.")
    parser.add_argument("--broker", choices=["paper", "sandbox", "live"], default="paper")
    parser.add_argument("--symbol", action="append", default=[], help="Ticker symbol to trigger manually when used with --once.")
    parser.add_argument("--once", action="store_true", help="Run one iteration and exit.")
    parser.add_argument("--start-cash", type=float, default=100_000.0, help="Paper cash used only when broker=paper.")
    parser.add_argument("--poll-interval", type=int, default=60, help="Seconds between orchestrator polls.")
    return parser.parse_args()


async def _main_async() -> None:
    args = _parse_args()
    broker = _build_broker(args.broker, start_cash=args.start_cash)
    orchestrator = ExecutionOrchestrator(broker)
    try:
        if args.once and args.symbol:
            results = [await orchestrator.process_manual(symbol) for symbol in args.symbol]
            print(json.dumps([result.model_dump(mode="json") for result in results], indent=2))
            return
        if args.once:
            results = await orchestrator.run_once(symbols=args.symbol or None)
            print(json.dumps([result.model_dump(mode="json") for result in results], indent=2))
            return
        await orchestrator.run_forever(symbols=args.symbol or None, poll_interval_seconds=args.poll_interval)
    finally:
        close = getattr(broker, "close", None)
        if callable(close):
            close()


def _main() -> None:
    asyncio.run(_main_async())


if __name__ == "__main__":
    _main()
