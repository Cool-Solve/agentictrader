from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.agents.state import TradeDecision
from src.execution import ExecutionPosition, PortfolioSnapshot
from src.execution.risk import RiskEngine
from src.signals.base import TechnicalView
from src.tools.base import ToolResult


def _decision(**updates: object) -> TradeDecision:
    payload = {
        "action": "BUY",
        "symbol": "RELIANCE",
        "quantity": 10,
        "entry_price": 100.0,
        "stop_loss": 98.0,
        "target": 105.0,
        "confidence": 0.7,
        "reasoning": "test",
        "dissenting_view": "test",
        "debate_id": "debate-risk",
    }
    payload.update(updates)
    return TradeDecision.model_validate(payload)


def _position(symbol: str) -> ExecutionPosition:
    return ExecutionPosition(
        symbol=symbol,
        side="LONG",
        quantity=10,
        average_price=100.0,
        last_price=100.0,
        stop_loss=98.0,
        target=105.0,
        debate_id=f"debate-{symbol}",
    )


def _portfolio(**updates: object) -> PortfolioSnapshot:
    payload = {
        "cash": 50_000.0,
        "positions": [],
        "current_equity": 100_000.0,
        "start_of_day_equity": 100_000.0,
        "realized_pnl_day": 0.0,
        "unrealized_pnl": 0.0,
        "halt_new_entries": False,
        "halted_reason": None,
        "monthly_anthropic_inr": 0.0,
    }
    payload.update(updates)
    return PortfolioSnapshot.model_validate(payload)


def _technical(**updates: object) -> TechnicalView:
    payload = {
        "symbol": "RELIANCE",
        "generated_at": datetime.now(UTC),
        "rsi_14": 48.0,
        "macd_state": "neutral",
        "macd_cross_age_min": None,
        "vwap_status": "at",
        "ema_stack": "mixed",
        "atr_14": 2.0,
        "support": 98.0,
        "resistance": 105.0,
        "score": 0.0,
    }
    payload.update(updates)
    return TechnicalView.model_validate(payload)


def _calendar_result(*records: dict[str, object]) -> ToolResult:
    return ToolResult(
        name="economic_calendar",
        value={"records": list(records)},
        evidence=["test"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=3600,
        provider="test",
    )


def test_risk_max_daily_loss_vetoes() -> None:
    engine = RiskEngine()
    veto = engine.check(_decision(), _portfolio(current_equity=97_000.0))
    assert veto is not None
    assert veto.rule == "max_daily_loss"


def test_risk_max_positions_vetoes() -> None:
    engine = RiskEngine()
    portfolio = _portfolio(positions=[_position(f"SYM{i}") for i in range(5)])
    veto = engine.check(_decision(), portfolio)
    assert veto is not None
    assert veto.rule == "max_positions"


def test_risk_requires_stop_loss() -> None:
    engine = RiskEngine()
    veto = engine.check(_decision(stop_loss=0.0), _portfolio())
    assert veto is not None
    assert veto.rule == "stop_loss_missing"


def test_risk_correlation_cap_vetoes() -> None:
    engine = RiskEngine(
        correlation_checker=lambda *args, **kwargs: ToolResult(
            name="correlation_check",
            value={"correlations": {"INFY": 0.92}},
            evidence=["test"],
            timestamp=datetime.now(UTC),
            fresh_for_seconds=300,
            provider="test",
        )
    )
    veto = engine.check(_decision(), _portfolio(positions=[_position("INFY")]))
    assert veto is not None
    assert veto.rule == "correlation_cap"


def test_risk_budget_exhausted_vetoes() -> None:
    engine = RiskEngine(spend_provider=lambda: 4_000.0)
    veto = engine.check(_decision(), _portfolio())
    assert veto is not None
    assert veto.rule == "budget_exhausted"


def test_risk_max_position_value_vetoes() -> None:
    engine = RiskEngine(max_position_inr=500.0)
    veto = engine.check(_decision(quantity=6, entry_price=100.0), _portfolio())
    assert veto is not None
    assert veto.rule == "max_position_value"


def test_risk_event_window_vetoes() -> None:
    now = datetime(2026, 4, 13, 9, 25, tzinfo=UTC)
    engine = RiskEngine(
        calendar_fetcher=lambda days_ahead=1: _calendar_result(
            {
                "event": "India CPI",
                "impact": "High",
                "scheduled_at": (now + timedelta(minutes=5)).isoformat(),
            }
        ),
        now_provider=lambda: now,
    )
    veto = engine.check(_decision(), _portfolio(), now=now)
    assert veto is not None
    assert veto.rule == "event_window"


def test_risk_vix_regime_vetoes_mean_reversion_entries() -> None:
    engine = RiskEngine()
    technical = _technical(rsi_14=30.0, ema_stack="mixed")
    veto = engine.check(_decision(), _portfolio(), technical=technical, vix=22.0)
    assert veto is not None
    assert veto.rule == "vix_regime"


def test_risk_passes_when_rules_do_not_trigger() -> None:
    engine = RiskEngine(
        correlation_checker=lambda *args, **kwargs: ToolResult(
            name="correlation_check",
            value={"correlations": {"INFY": 0.25}},
            evidence=["test"],
            timestamp=datetime.now(UTC),
            fresh_for_seconds=300,
            provider="test",
        ),
        calendar_fetcher=lambda days_ahead=1: _calendar_result(),
        spend_provider=lambda: 10.0,
    )
    veto = engine.check(_decision(), _portfolio(positions=[_position("INFY")]), technical=_technical(), vix=14.0)
    assert veto is None
