from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path

import pytest

from src.agents.llm_router import run_node
from src.agents.state import DebateInput, DebateState, RiskVerdict, TradeDecision
from src.config import settings

FIXTURES = Path(__file__).with_name("fixtures")


class FakeMessage:
    def __init__(self, text: str) -> None:
        self.content = [type("FakeText", (), {"type": "text", "text": text})()]
        self.stop_reason = "end_turn"
        self.usage = type("Usage", (), {"input_tokens": 0, "output_tokens": 0})()


def _load_state() -> DebateState:
    payload = json.loads((FIXTURES / "state_pre_debate.json").read_text())
    state = DebateState.from_input(DebateInput.model_validate(payload))
    state.bull_case = "Bull case"
    state.bear_case = "Bear case"
    state.researcher_notes = "Research notes"
    state.risk_verdict = RiskVerdict(
        allowed=True,
        summary="Allowed",
        reasons=[],
        flagged_correlations=[],
        portfolio_risk_pct=0.0,
        suggested_size_pct=0.1,
    )
    return state


@pytest.mark.asyncio
async def test_decision_schema_uses_gemini_or_sonnet_repair_for_invalid_sonnet_output(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    repaired = {"called": False}

    def fake_sonnet_create(**kwargs: object) -> FakeMessage:
        return FakeMessage("BUY RELIANCE with confidence 0.7")

    def fake_gemini_generate(**kwargs: object):
        repaired["called"] = True
        content = (
            '{"action":"BUY","symbol":"RELIANCE","quantity":10,"entry_price":2850.0,"stop_loss":2830.0,'
            '"target":2890.0,"confidence":0.7,"reasoning":"repaired","dissenting_view":"bearish risk",'
            f'"debate_id":"{_load_state().debate_id}"' + "}"
        )
        return type("GeminiResponse", (), {"text": content})()

    result = await run_node(
        "portfolio_manager",
        _load_state(),
        [],
        sonnet_create=fake_sonnet_create,
        gemini_generate=fake_gemini_generate,
    )

    assert repaired["called"] is True
    assert isinstance(result.output, TradeDecision)
    assert result.output.action == "BUY"


def test_trade_decision_schema_accepts_optional_monitor_plan() -> None:
    decision = TradeDecision.model_validate(
        {
            "action": "HOLD",
            "symbol": "RELIANCE",
            "quantity": 0,
            "entry_price": 2850.0,
            "stop_loss": 2830.0,
            "target": 2890.0,
            "confidence": 0.4,
            "reasoning": "Wait for confirmation.",
            "dissenting_view": "Breakout may fail.",
            "debate_id": "debate-1",
            "monitor_plan": {
                "objective": "Watch for follow-through above resistance.",
                "duration_minutes": 20,
                "base_cadence_seconds": 30,
                "datapoints": [{"name": "quote"}],
                "conditions": [{"kind": "numeric_gte", "datapoint": "quote", "field_path": "price", "value": 2900.0}],
            },
        }
    )

    assert decision.action == "HOLD"
    assert decision.monitor_plan is not None
    assert decision.monitor_plan.datapoints[0].name == "quote"
