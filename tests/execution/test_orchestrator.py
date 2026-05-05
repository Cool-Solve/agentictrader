from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from src.agents.graph import DebateBudgetExceeded
from src.agents.state import (
    DebateInput,
    DebateState,
    FiiDiiSnapshot,
    GlobalCues,
    MonitorCondition,
    MonitorDatapointRequest,
    MonitorPlan,
    TradeDecision,
)
from src.config import settings
from src.data.upstox_client import UpstoxError
from src.dashboard.queries import connect, load_health
from src.execution.orchestrator import ExecutionOrchestrator, Trigger, build_debate_input
from src.execution.paper import PaperBroker
from src.journal.sqlite_store import (
    count_rows,
    insert_news_brief,
    list_monitor_plans,
    list_monitor_samples,
    list_pending_actions,
    upsert_debate,
)
from src.signals.base import FundamentalsView, SentimentView, TechnicalView


class _Notifier:
    def __init__(self) -> None:
        self.fills: list[tuple[str, str]] = []
        self.alerts: list[str] = []

    async def post_fill(self, fill, decision) -> bool:
        self.fills.append((fill.symbol, decision.debate_id))
        return True

    async def post_alert(self, text: str) -> bool:
        self.alerts.append(text)
        return True


def _build_input(symbol: str, trigger_kind: str, portfolio) -> DebateInput:
    now = datetime.now(UTC)
    return DebateInput(
        symbol=symbol,
        technical=TechnicalView(
            symbol=symbol,
            generated_at=now,
            rsi_14=45.0,
            macd_state="neutral",
            macd_cross_age_min=None,
            vwap_status="at",
            ema_stack="mixed",
            atr_14=2.0,
            support=98.0,
            resistance=105.0,
            score=0.0,
        ),
        sentiment=SentimentView(
            symbol=symbol,
            generated_at=now,
            window_minutes=240,
            n_briefs=1,
            weighted_direction=0.4,
            dominant_event_type="earnings",
            max_magnitude=3,
            most_recent_brief_id="headline-1",
            score=0.4,
        ),
        fundamentals=FundamentalsView(
            symbol=symbol,
            generated_at=now,
            market_cap=1_000_000.0,
            sector="Energy",
            day_high=102.0,
            day_low=98.0,
            day_change_pct=0.0,
        ),
        positions=[],
        cash=portfolio.cash,
        vix=14.0,
        fii_dii_today=FiiDiiSnapshot(trade_date=now.date().isoformat(), records=[]),
        global_cues=GlobalCues(cues={}),
        triggered_by=trigger_kind,
    )


async def _fake_runner(debate_input: DebateInput, calls: dict[str, int]) -> DebateState:
    calls["debates"] += 1
    state = DebateState.from_input(debate_input)
    state.decision = TradeDecision(
        action="BUY",
        symbol=debate_input.symbol,
        quantity=10,
        entry_price=100.0,
        stop_loss=98.0,
        target=104.0,
        confidence=0.7,
        reasoning="test",
        dissenting_view="test",
        debate_id=state.debate_id,
    )
    return state


async def _monitor_runner(debate_input: DebateInput, calls: dict[str, int]) -> DebateState:
    calls["debates"] += 1
    state = DebateState.from_input(debate_input)
    if debate_input.triggered_by == "monitor":
        state.decision = TradeDecision(
            action="BUY",
            symbol=debate_input.symbol,
            quantity=5,
            entry_price=101.0,
            stop_loss=98.0,
            target=106.0,
            confidence=0.72,
            reasoning="Monitor evidence confirmed follow-through.",
            dissenting_view="Late breakout could fade.",
            debate_id=state.debate_id,
        )
        return state
    state.decision = TradeDecision(
        action="HOLD",
        symbol=debate_input.symbol,
        quantity=0,
        entry_price=100.0,
        stop_loss=98.0,
        target=104.0,
        confidence=0.45,
        reasoning="Needs confirmation.",
        dissenting_view="Acting now risks chasing noise.",
        debate_id=state.debate_id,
        monitor_plan=MonitorPlan(
            objective=f"Watch {debate_input.symbol} for follow-through above resistance.",
            duration_minutes=30,
            base_cadence_seconds=30,
            datapoints=[
                MonitorDatapointRequest(name="quote"),
                MonitorDatapointRequest(name="sentiment"),
            ],
            conditions=[
                MonitorCondition(kind="numeric_gte", datapoint="quote", field_path="price", value=101.0),
            ],
        ),
    )
    return state


class _Result:
    def __init__(self, value: dict[str, object]) -> None:
        self.value = value


class _FlakyPaperBroker(PaperBroker):
    def __init__(self, *args, failures: int = 1, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.failures_left = failures

    def place(self, decision: TradeDecision):
        if self.failures_left > 0:
            self.failures_left -= 1
            raise UpstoxError("market temporarily unavailable")
        return super().place(decision)


@pytest.mark.asyncio
async def test_news_trigger_runs_one_debate_and_one_paper_fill(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    open_now = datetime(2026, 4, 13, 4, 0, tzinfo=UTC)
    insert_news_brief(
        {
            "headline_id": "headline-1",
            "tickers": ["RELIANCE"],
            "event_type": "earnings",
            "direction": "bullish",
            "magnitude": 3,
            "time_sensitivity": "immediate",
            "rationale": "beat",
            "counter_considerations": "valuation",
            "generated_at": open_now.isoformat(),
        }
    )

    broker = PaperBroker(start_cash=100_000.0)
    notifier = _Notifier()
    calls = {"debates": 0}
    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=notifier,
        debate_runner=lambda debate_input: _fake_runner(debate_input, calls),
        debate_input_builder=_build_input,
        technical_loader=lambda symbol, interval, lookback_days: None,
        technical_scorer=lambda symbol, candles: _build_input(symbol, "news", broker.snapshot()).technical,
        now_provider=lambda: open_now,
    )

    triggers = orchestrator.poll_news_triggers()
    result = await orchestrator.process_trigger(triggers[0])

    assert len(triggers) == 1
    assert calls["debates"] == 1
    assert result.status == "filled"
    assert result.fill is not None
    assert count_rows("trades") == 1
    assert notifier.fills == [("RELIANCE", result.decision.debate_id)]


@pytest.mark.asyncio
async def test_after_hours_news_trigger_is_queued_until_next_open(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    closed_now = datetime(2026, 4, 13, 14, 45, tzinfo=UTC)
    insert_news_brief(
        {
            "headline_id": "headline-after-hours",
            "tickers": ["RELIANCE"],
            "event_type": "earnings",
            "direction": "bullish",
            "magnitude": 3,
            "time_sensitivity": "immediate",
            "rationale": "beat",
            "counter_considerations": "valuation",
            "generated_at": closed_now.isoformat(),
        }
    )

    broker = PaperBroker(start_cash=100_000.0)
    calls = {"debates": 0}
    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=_Notifier(),
        debate_runner=lambda debate_input: _fake_runner(debate_input, calls),
        debate_input_builder=_build_input,
        now_provider=lambda: closed_now,
    )

    triggers = orchestrator.poll_news_triggers()
    result = await orchestrator.process_trigger(triggers[0])

    pending = list_pending_actions()
    assert len(triggers) == 1
    assert result.status == "queued"
    assert calls["debates"] == 0
    assert count_rows("trades") == 0
    assert count_rows("pending_actions") == 1
    assert pending[0]["action_mode"] == "recheck_trigger"
    assert pending[0]["status"] == "queued"
    assert pending[0]["headline_id"] == "headline-after-hours"


def test_build_debate_input_preserves_overnight_news_context(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    closed_now = datetime(2026, 4, 13, 14, 45, tzinfo=UTC)
    open_now = datetime(2026, 4, 14, 3, 50, tzinfo=UTC)
    insert_news_brief(
        {
            "headline_id": "headline-overnight",
            "tickers": ["RELIANCE"],
            "event_type": "earnings",
            "direction": "bullish",
            "magnitude": 3,
            "time_sensitivity": "immediate",
            "rationale": "beat",
            "counter_considerations": "valuation",
            "generated_at": closed_now.isoformat(),
        }
    )
    broker = PaperBroker(start_cash=100_000.0)
    seed_input = _build_input("RELIANCE", "news", broker.snapshot())
    debate_input = build_debate_input(
        "RELIANCE",
        triggered_by="news",
        portfolio=broker.snapshot(),
        now=open_now,
        technical_loader=lambda symbol, interval, lookback_days: [],
        technical_scorer=lambda symbol, candles: seed_input.technical,
        fundamentals_fetcher=lambda symbol: seed_input.fundamentals,
        global_cues_fetcher=lambda: _Result({}),
        vix_fetcher=lambda: _Result({"vix": 14.0}),
        fii_fetcher=lambda: _Result({"trade_date": open_now.date().isoformat(), "records": []}),
        trigger=Trigger(
            kind="news",
            symbol="RELIANCE",
            headline_id="headline-overnight",
            details={"headline_id": "headline-overnight"},
            triggered_at=closed_now,
        ),
    )

    assert debate_input.sentiment.n_briefs == 1
    assert debate_input.trigger_context["headline_id"] == "headline-overnight"
    assert debate_input.trigger_context["news_brief"]["headline_id"] == "headline-overnight"


@pytest.mark.asyncio
async def test_pending_after_hours_trigger_executes_on_open(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    current_time = [datetime(2026, 4, 13, 14, 45, tzinfo=UTC)]
    open_time = datetime(2026, 4, 14, 3, 50, tzinfo=UTC)
    insert_news_brief(
        {
            "headline_id": "headline-open-recheck",
            "tickers": ["RELIANCE"],
            "event_type": "earnings",
            "direction": "bullish",
            "magnitude": 3,
            "time_sensitivity": "immediate",
            "rationale": "beat",
            "counter_considerations": "valuation",
            "generated_at": current_time[0].isoformat(),
        }
    )

    broker = PaperBroker(start_cash=100_000.0)
    notifier = _Notifier()
    calls = {"debates": 0}
    captured_context: dict[str, object] = {}

    def _context_builder(symbol: str, trigger_kind: str, portfolio, **kwargs) -> DebateInput:
        captured_context.update(kwargs["trigger_context"])
        return _build_input(symbol, trigger_kind, portfolio).model_copy(update={"trigger_context": dict(kwargs["trigger_context"])})

    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=notifier,
        debate_runner=lambda debate_input: _fake_runner(debate_input, calls),
        debate_input_builder=_context_builder,
        now_provider=lambda: current_time[0],
    )

    queued = await orchestrator.process_trigger(orchestrator.poll_news_triggers()[0])
    current_time[0] = open_time
    results = await orchestrator.process_pending_actions_once()
    pending = list_pending_actions()

    assert queued.status == "queued"
    assert results[0].status == "filled"
    assert calls["debates"] == 1
    assert count_rows("trades") == 1
    assert pending[0]["status"] == "filled"
    assert pending[0]["resolved_at"] is not None
    assert captured_context["headline_id"] == "headline-open-recheck"
    assert captured_context["pending_action_id"]


@pytest.mark.asyncio
async def test_recoverable_place_error_creates_retry_pending_action(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    current_time = [datetime(2026, 4, 13, 4, 0, tzinfo=UTC)]
    broker = _FlakyPaperBroker(start_cash=100_000.0, failures=1)
    calls = {"debates": 0}
    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=_Notifier(),
        debate_runner=lambda debate_input: _fake_runner(debate_input, calls),
        debate_input_builder=_build_input,
        now_provider=lambda: current_time[0],
        news_fetcher=lambda limit=50: [],
        technical_loader=lambda symbol, interval, lookback_days: [],
        technical_scorer=lambda symbol, candles: _build_input(symbol, "indicator", broker.snapshot()).technical,
    )

    queued = await orchestrator.process_trigger(Trigger(kind="manual", symbol="RELIANCE", triggered_at=current_time[0]))
    current_time[0] = current_time[0] + timedelta(seconds=30)
    results = await orchestrator.process_pending_actions_once()
    pending = list_pending_actions()

    assert queued.status == "queued"
    assert queued.decision is not None
    assert count_rows("trades") == 1
    assert any(result.status == "filled" for result in results)
    assert pending[0]["action_mode"] == "retry_decision"
    assert pending[0]["status"] == "filled"


@pytest.mark.asyncio
async def test_hold_with_monitor_plan_creates_active_monitor(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    open_now = datetime(2026, 4, 13, 4, 0, tzinfo=UTC)
    broker = PaperBroker(start_cash=100_000.0)
    calls = {"debates": 0}
    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=_Notifier(),
        debate_runner=lambda debate_input: _monitor_runner(debate_input, calls),
        debate_input_builder=_build_input,
        now_provider=lambda: open_now,
        news_fetcher=lambda limit=50: [],
        technical_loader=lambda symbol, interval, lookback_days: [],
        technical_scorer=lambda symbol, candles: _build_input(symbol, "indicator", broker.snapshot()).technical,
        sentiment_scorer=lambda symbol, now, window_minutes: _build_input(symbol, "indicator", broker.snapshot()).sentiment,
        fundamentals_fetcher=lambda symbol: _build_input(symbol, "indicator", broker.snapshot()).fundamentals,
    )

    result = await orchestrator.process_trigger(Trigger(kind="manual", symbol="RELIANCE", triggered_at=open_now))
    monitors = list_monitor_plans(active_only=True)

    assert result.status == "monitoring"
    assert result.monitor_plan_id is not None
    assert calls["debates"] == 1
    assert count_rows("trades") == 0
    assert len(monitors) == 1
    assert monitors[0]["status"] == "active"
    assert monitors[0]["objective"].startswith("Watch RELIANCE")


@pytest.mark.asyncio
async def test_monitor_plan_reopens_debate_when_condition_hits(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    current_time = [datetime(2026, 4, 13, 4, 0, tzinfo=UTC)]
    current_price = [100.0]
    broker = PaperBroker(start_cash=100_000.0)
    notifier = _Notifier()
    calls = {"debates": 0}
    captured_context: dict[str, object] = {}

    def _context_builder(symbol: str, trigger_kind: str, portfolio, **kwargs) -> DebateInput:
        captured_context.update(kwargs.get("trigger_context", {}))
        return _build_input(symbol, trigger_kind, portfolio).model_copy(update={"trigger_context": dict(kwargs.get("trigger_context", {}))})

    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=notifier,
        debate_runner=lambda debate_input: _monitor_runner(debate_input, calls),
        debate_input_builder=_context_builder,
        now_provider=lambda: current_time[0],
        quote_provider=lambda symbol: current_price[0],
        news_fetcher=lambda limit=50: [],
        technical_loader=lambda symbol, interval, lookback_days: [],
        technical_scorer=lambda symbol, candles: _build_input(symbol, "indicator", broker.snapshot()).technical,
        sentiment_scorer=lambda symbol, now, window_minutes: _build_input(symbol, "indicator", broker.snapshot()).sentiment,
        fundamentals_fetcher=lambda symbol: _build_input(symbol, "indicator", broker.snapshot()).fundamentals,
    )

    initial = await orchestrator.process_trigger(Trigger(kind="manual", symbol="RELIANCE", triggered_at=current_time[0]))
    current_time[0] = current_time[0] + timedelta(seconds=30)
    current_price[0] = 101.2
    results = await orchestrator.process_monitor_plans_once()
    monitors = list_monitor_plans()
    samples = list_monitor_samples()

    assert initial.status == "monitoring"
    assert any(result.status == "filled" for result in results)
    assert calls["debates"] == 2
    assert count_rows("trades") == 1
    assert samples
    assert monitors[0]["status"] == "completed"
    assert captured_context["monitor_plan_id"] == initial.monitor_plan_id
    assert captured_context["monitor_objective"].startswith("Watch RELIANCE")


@pytest.mark.asyncio
async def test_new_monitor_replaces_existing_same_symbol_plan(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    current_time = [datetime(2026, 4, 13, 4, 0, tzinfo=UTC)]
    broker = PaperBroker(start_cash=100_000.0)
    objectives: list[str] = []

    async def _replace_runner(debate_input: DebateInput) -> DebateState:
        state = DebateState.from_input(debate_input)
        objective = f"Plan {len(objectives) + 1} for {debate_input.symbol}"
        objectives.append(objective)
        state.decision = TradeDecision(
            action="HOLD",
            symbol=debate_input.symbol,
            quantity=0,
            entry_price=100.0,
            stop_loss=98.0,
            target=104.0,
            confidence=0.4,
            reasoning="Need another check.",
            dissenting_view="Signal still weak.",
            debate_id=state.debate_id,
            monitor_plan=MonitorPlan(
                objective=objective,
                duration_minutes=20,
                base_cadence_seconds=30,
                datapoints=[MonitorDatapointRequest(name="quote")],
            ),
        )
        return state

    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=_Notifier(),
        debate_runner=_replace_runner,
        debate_input_builder=_build_input,
        now_provider=lambda: current_time[0],
        news_fetcher=lambda limit=50: [],
        technical_loader=lambda symbol, interval, lookback_days: [],
        technical_scorer=lambda symbol, candles: _build_input(symbol, "indicator", broker.snapshot()).technical,
    )

    first = await orchestrator.process_trigger(Trigger(kind="manual", symbol="RELIANCE", triggered_at=current_time[0]))
    current_time[0] = current_time[0] + timedelta(minutes=1)
    second = await orchestrator.process_trigger(Trigger(kind="manual", symbol="RELIANCE", triggered_at=current_time[0]))
    monitors = list_monitor_plans(limit=10)

    assert first.status == "monitoring"
    assert second.status == "monitoring"
    assert len(monitors) >= 2
    assert monitors[0]["status"] == "active"
    assert monitors[0]["objective"] == objectives[-1]
    assert any(item["status"] == "replaced" for item in monitors)


@pytest.mark.asyncio
async def test_monitor_controls_extend_pause_resume_and_cancel(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    current_time = [datetime(2026, 4, 13, 4, 0, tzinfo=UTC)]
    broker = PaperBroker(start_cash=100_000.0)
    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=_Notifier(),
        debate_runner=lambda debate_input: _monitor_runner(debate_input, {"debates": 0}),
        debate_input_builder=_build_input,
        now_provider=lambda: current_time[0],
        news_fetcher=lambda limit=50: [],
        technical_loader=lambda symbol, interval, lookback_days: [],
        technical_scorer=lambda symbol, candles: _build_input(symbol, "indicator", broker.snapshot()).technical,
        sentiment_scorer=lambda symbol, now, window_minutes: _build_input(symbol, "indicator", broker.snapshot()).sentiment,
        fundamentals_fetcher=lambda symbol: _build_input(symbol, "indicator", broker.snapshot()).fundamentals,
    )
    created = await orchestrator.process_trigger(Trigger(kind="manual", symbol="RELIANCE", triggered_at=current_time[0]))
    monitor_id = created.monitor_plan_id

    extended = orchestrator.extend_monitor("RELIANCE", minutes=10)
    paused = orchestrator.pause_monitor("RELIANCE")
    resumed = orchestrator.resume_monitor_plan("RELIANCE")
    updated_cadence = orchestrator.set_monitor_cadence("RELIANCE", cadence_seconds=45)
    cancelled = orchestrator.cancel_monitor("RELIANCE")
    monitors = list_monitor_plans(limit=5)

    assert monitor_id is not None
    assert extended.expires_at > current_time[0] + timedelta(minutes=30)
    assert paused.status == "paused"
    assert resumed.status == "active"
    assert updated_cadence.base_cadence_seconds == 45
    assert cancelled.status == "cancelled"
    assert monitors[0]["id"] == monitor_id
    assert monitors[0]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_orchestrator_refuses_debate_once_daily_limit_is_reached(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    now = datetime(2026, 4, 13, 9, 30, tzinfo=UTC)
    for index in range(settings.DEBATE_DAILY_LIMIT):
        upsert_debate(
            debate_id=f"debate-{index}",
            symbol="RELIANCE",
            created_at=now,
            payload={"index": index},
        )

    broker = PaperBroker(start_cash=100_000.0)
    calls = {"debates": 0}
    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=_Notifier(),
        debate_runner=lambda debate_input: _fake_runner(debate_input, calls),
        debate_input_builder=_build_input,
        now_provider=lambda: now,
    )

    result = await orchestrator.process_trigger(Trigger(kind="manual", symbol="RELIANCE", triggered_at=now))

    assert result.status == "debate_limit"
    assert calls["debates"] == 0
    assert count_rows("trades") == 0


@pytest.mark.asyncio
async def test_orchestrator_records_headline_linked_debate_limit_alert(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    now = datetime(2026, 4, 13, 9, 30, tzinfo=UTC)
    headline_id = "headline-limit-1"
    for index in range(settings.DEBATE_DAILY_LIMIT):
        upsert_debate(
            debate_id=f"debate-{index}",
            symbol="RELIANCE",
            created_at=now,
            payload={"index": index},
        )

    broker = PaperBroker(start_cash=100_000.0)
    calls = {"debates": 0}
    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=_Notifier(),
        debate_runner=lambda debate_input: _fake_runner(debate_input, calls),
        debate_input_builder=_build_input,
        now_provider=lambda: now,
    )

    result = await orchestrator.process_trigger(
        Trigger(
            kind="news",
            symbol="RELIANCE",
            headline_id=headline_id,
            details={"headline_id": headline_id},
            triggered_at=now,
        )
    )

    assert result.status == "debate_limit"

    with connect() as connection:
        row = connection.execute(
            "SELECT payload FROM system_events WHERE event_type = 'alert' ORDER BY created_at DESC LIMIT 1"
        ).fetchone()

    assert row is not None
    payload = json.loads(row["payload"])
    assert payload["headline_id"] == headline_id
    assert payload["reason"] == "debate_limit"
    assert payload["limit"] == settings.DEBATE_DAILY_LIMIT


@pytest.mark.asyncio
async def test_orchestrator_exits_positions_deterministically_without_debate(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    open_now = datetime(2026, 4, 13, 4, 0, tzinfo=UTC)
    broker = PaperBroker(start_cash=100_000.0)
    entry = TradeDecision(
        action="BUY",
        symbol="RELIANCE",
        quantity=10,
        entry_price=100.0,
        stop_loss=98.0,
        target=104.0,
        confidence=0.7,
        reasoning="entry",
        dissenting_view="entry",
        debate_id="debate-entry",
    )
    broker.place(entry)

    calls = {"debates": 0}
    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=_Notifier(),
        debate_runner=lambda debate_input: _fake_runner(debate_input, calls),
        debate_input_builder=_build_input,
        quote_provider=lambda symbol: 97.0,
        now_provider=lambda: open_now,
    )

    results = await orchestrator.monitor_positions_once()

    assert calls["debates"] == 0
    assert any(result.status == "exit_filled" for result in results)
    assert broker.snapshot().open_positions_count() == 0


@pytest.mark.asyncio
async def test_run_once_keeps_dashboard_refresh_heartbeat_fresh_without_snapshot_refresher(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    broker = PaperBroker(start_cash=100_000.0)
    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=_Notifier(),
        debate_runner=lambda debate_input: DebateState.from_input(debate_input),
        debate_input_builder=_build_input,
        news_fetcher=lambda limit=50: [],
        technical_loader=lambda symbol, interval, lookback_days: [],
        technical_scorer=lambda symbol, candles: _build_input(symbol, "indicator", broker.snapshot()).technical,
        snapshot_refresher=None,
    )

    await orchestrator.run_once(symbols=["RELIANCE"])

    with connect() as connection:
        health = load_health(connection)

    dashboard_refresh = next(item for item in health["heartbeats"] if item["service"] == "dashboard_refresh")
    assert dashboard_refresh["stale"] is False
    assert dashboard_refresh["payload"]["reason"] == "run_once"
    assert dashboard_refresh["payload"]["source"] == "orchestrator"


@pytest.mark.asyncio
async def test_orchestrator_treats_runtime_budget_exhaustion_as_debate_limit(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    open_now = datetime.now(UTC)
    broker = PaperBroker(start_cash=100_000.0)
    headline_id = "headline-runtime-limit-1"

    async def _budget_runner(_debate_input: DebateInput) -> DebateState:
        raise DebateBudgetExceeded(
            f"Debate budget exhausted for 2026-04-13: "
            f"{settings.DEBATE_DAILY_LIMIT}/{settings.DEBATE_DAILY_LIMIT} debates already recorded."
        )

    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=_Notifier(),
        debate_runner=_budget_runner,
        debate_input_builder=_build_input,
        news_fetcher=lambda limit=50: [],
        technical_loader=lambda symbol, interval, lookback_days: [],
        technical_scorer=lambda symbol, candles: _build_input(symbol, "indicator", broker.snapshot()).technical,
        now_provider=lambda: open_now,
    )
    monkeypatch.setattr(orchestrator.session_clock, "is_regular_session_open", lambda when=None: True)

    result = await orchestrator.process_trigger(
        Trigger(
            kind="news",
            symbol="RELIANCE",
            headline_id=headline_id,
            details={"headline_id": headline_id},
            triggered_at=open_now,
        )
    )

    assert result.status == "debate_limit"
    assert result.note is not None
    assert "Debate budget exhausted" in result.note

    with connect() as connection:
        health = load_health(connection)
        row = connection.execute(
            "SELECT payload FROM system_events WHERE event_type = 'alert' ORDER BY created_at DESC LIMIT 1"
        ).fetchone()

    orchestrator_heartbeat = next(item for item in health["heartbeats"] if item["service"] == "orchestrator")
    assert orchestrator_heartbeat["stale"] is False
    assert orchestrator_heartbeat["payload"]["last_decision_status"] == "debate_limit"
    assert row is not None
    payload = json.loads(row["payload"])
    assert payload["headline_id"] == headline_id
    assert payload["reason"] == "debate_limit"


@pytest.mark.asyncio
async def test_indicator_refresh_failure_does_not_crash_orchestrator(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    broker = PaperBroker(start_cash=100_000.0)

    def _technical_loader(symbol: str, interval: str, lookback_days: int):
        if symbol == "LTIM":
            raise RuntimeError("Client error '400 Bad Request' for LTIM")
        return []

    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=_Notifier(),
        debate_runner=lambda debate_input: DebateState.from_input(debate_input),
        debate_input_builder=_build_input,
        news_fetcher=lambda limit=50: [],
        technical_loader=_technical_loader,
        technical_scorer=lambda symbol, candles: _build_input(symbol, "indicator", broker.snapshot()).technical,
    )

    results = await orchestrator.run_once(symbols=["LTIM", "RELIANCE"])

    assert results == []

    with connect() as connection:
        health = load_health(connection)
        indicator_errors = [
            event
            for event in health["errors"]
            if event["payload"].get("reason") == "indicator_refresh_failed" and event["symbol"] == "LTIM"
        ]

    assert indicator_errors
    dashboard_refresh = next(item for item in health["heartbeats"] if item["service"] == "dashboard_refresh")
    assert dashboard_refresh["stale"] is False


def test_drawdown_drill_cli(tmp_path) -> None:
    env = os.environ.copy()
    env["DATA_DIR"] = str(tmp_path)
    completed = subprocess.run(
        [sys.executable, "-m", "src.execution.drill", "--drawdown", "0.02"],
        cwd="/Users/bala/agentic-trader",
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )

    payload = json.loads(completed.stdout)
    assert payload["kill_switch_fired"] is True
    assert payload["result"]["status"] == "vetoed"


def test_budget_drill_cli(tmp_path) -> None:
    env = os.environ.copy()
    env["DATA_DIR"] = str(tmp_path)
    completed = subprocess.run(
        [sys.executable, "-m", "src.execution.drill", "--mode", "budget", "--estimated-spend-inr", "4000"],
        cwd="/Users/bala/agentic-trader",
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )

    payload = json.loads(completed.stdout)
    assert payload["mode"] == "budget"
    assert payload["kill_switch_fired"] is True
    assert payload["result"]["risk_veto"]["rule"] == "budget_exhausted"


def test_network_partition_drill_cli(tmp_path) -> None:
    env = os.environ.copy()
    env["DATA_DIR"] = str(tmp_path)
    completed = subprocess.run(
        [sys.executable, "-m", "src.execution.drill", "--mode", "network_partition", "--stale-after-seconds", "1"],
        cwd="/Users/bala/agentic-trader",
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )

    payload = json.loads(completed.stdout)
    assert payload["mode"] == "network_partition"
    assert payload["result"]["stale_triggered"] is True
    assert payload["result"]["fills_flattened"] >= 1


@pytest.mark.asyncio
async def test_pending_action_expires_when_ttl_passed_during_downtime(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    closed_now = datetime(2026, 4, 13, 14, 45, tzinfo=UTC)
    wake_time = datetime(2026, 4, 16, 5, 0, tzinfo=UTC)  # ~2.5 days later, market open
    insert_news_brief(
        {
            "headline_id": "headline-ttl",
            "tickers": ["RELIANCE"],
            "event_type": "earnings",
            "direction": "bullish",
            "magnitude": 3,
            "time_sensitivity": "immediate",
            "rationale": "beat",
            "counter_considerations": "valuation",
            "generated_at": closed_now.isoformat(),
        }
    )
    current_time = [closed_now]
    broker = PaperBroker(start_cash=100_000.0)
    calls = {"debates": 0}
    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=_Notifier(),
        debate_runner=lambda debate_input: _fake_runner(debate_input, calls),
        debate_input_builder=_build_input,
        now_provider=lambda: current_time[0],
    )

    triggers = orchestrator.poll_news_triggers()
    queued = await orchestrator.process_trigger(triggers[0])
    assert queued.status == "queued"
    assert count_rows("pending_actions") == 1

    current_time[0] = wake_time
    results = await orchestrator.process_pending_actions_once()
    pending = list_pending_actions()

    assert calls["debates"] == 0
    assert count_rows("trades") == 0
    assert all(result.status != "filled" for result in results)
    assert pending[0]["status"] == "expired"
    assert pending[0]["resolved_at"] is not None
    payload = pending[0]["payload"] or {}
    assert payload.get("resolution_reason") == "ttl_expired_during_downtime"
    assert payload.get("time_sensitivity") == "immediate"


def test_orchestrator_refuses_live_without_canary(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "LIVE", True)
    monkeypatch.setattr(settings, "CANARY", False)
    broker = PaperBroker(start_cash=100_000.0)

    with pytest.raises(RuntimeError):
        ExecutionOrchestrator(broker, debate_input_builder=_build_input)
