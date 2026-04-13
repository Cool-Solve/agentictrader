from __future__ import annotations

import time
from datetime import UTC, datetime

import pytest

from src.agents.state import DebateInput, DebateState, FiiDiiSnapshot, GlobalCues, TradeDecision
from src.config import settings
from src.execution.orchestrator import ExecutionOrchestrator
from src.execution.paper import PaperBroker
from src.notifications.telegram_commands import TelegramCommandService
from src.signals.base import FundamentalsView, SentimentView, TechnicalView


def _build_input(symbol: str, trigger_kind: str, portfolio) -> DebateInput:
    now = datetime.now(UTC)
    return DebateInput(
        symbol=symbol,
        technical=TechnicalView(
            symbol=symbol,
            generated_at=now,
            rsi_14=52.0,
            macd_state="bull_cross",
            macd_cross_age_min=5,
            vwap_status="above",
            ema_stack="bullish",
            atr_14=12.0,
            support=2480.0,
            resistance=2580.0,
            score=0.6,
        ),
        sentiment=SentimentView(
            symbol=symbol,
            generated_at=now,
            window_minutes=240,
            n_briefs=1,
            weighted_direction=0.5,
            dominant_event_type="earnings",
            max_magnitude=4,
            most_recent_brief_id="headline-rel-1",
            score=0.5,
        ),
        fundamentals=FundamentalsView(
            symbol=symbol,
            generated_at=now,
            market_cap=1_000_000.0,
            sector="Energy",
            day_high=2520.0,
            day_low=2488.0,
            day_change_pct=1.2,
        ),
        positions=[],
        cash=portfolio.cash,
        vix=14.0,
        fii_dii_today=FiiDiiSnapshot(trade_date=now.date().isoformat(), records=[]),
        global_cues=GlobalCues(cues={}),
        triggered_by=trigger_kind,
    )


async def _fake_runner(debate_input: DebateInput) -> DebateState:
    state = DebateState.from_input(debate_input)
    state.decision = TradeDecision(
        action="BUY",
        symbol=debate_input.symbol,
        quantity=1,
        entry_price=2510.0,
        stop_loss=2470.0,
        target=2575.0,
        confidence=0.7,
        reasoning="telegram command test",
        dissenting_view="none",
        debate_id=state.debate_id,
    )
    return state


@pytest.mark.asyncio
async def test_read_commands_return_quickly(seeded_dashboard_db) -> None:
    service = TelegramCommandService()

    for command in ["/status", "/positions", "/health"]:
        started = time.perf_counter()
        response = await service.dispatch(chat_id=settings.telegram_owner_chat_id, text=command)
        elapsed = time.perf_counter() - started
        assert response
        assert elapsed < 2.0


@pytest.mark.asyncio
async def test_unauthorized_chat_is_silently_dropped(seeded_dashboard_db) -> None:
    service = TelegramCommandService()

    response = await service.dispatch(chat_id="99999", text="/status")

    assert response is None


@pytest.mark.asyncio
async def test_pause_resume_and_kill_commands_control_orchestrator(seeded_dashboard_db) -> None:
    broker = PaperBroker(start_cash=100_000.0)
    orchestrator = ExecutionOrchestrator(
        broker,
        debate_runner=_fake_runner,
        debate_input_builder=_build_input,
    )
    service = TelegramCommandService(orchestrator=orchestrator)

    pause_response = await service.dispatch(chat_id=settings.telegram_owner_chat_id, text="/pause")
    paused = await orchestrator.process_manual("RELIANCE")
    resume_response = await service.dispatch(chat_id=settings.telegram_owner_chat_id, text="/resume")
    resumed = await orchestrator.process_manual("RELIANCE")
    kill_response = await service.dispatch(chat_id=settings.telegram_owner_chat_id, text="/kill")
    after_kill = await orchestrator.process_manual("RELIANCE")

    assert pause_response is not None and "Paused" in pause_response
    assert paused.risk_veto is not None
    assert paused.risk_veto.rule == "paused_by_operator"
    assert resume_response is not None and "Resumed" in resume_response
    assert resumed.risk_veto is None or resumed.risk_veto.rule != "paused_by_operator"
    assert kill_response is not None and "flattened" in kill_response
    assert after_kill.risk_veto is not None
    assert after_kill.risk_veto.rule == "manual_kill"
