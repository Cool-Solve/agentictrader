from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from src.agents import graph as graph_module
from src.agents.graph import build_live_input, run_debate
from src.config import settings
from src.journal.sqlite_store import count_debates_for_day

IST = ZoneInfo("Asia/Kolkata")


def _require_settings(*names: str) -> None:
    missing = [name for name in names if not getattr(settings, name)]
    if missing:
        pytest.skip(f"Missing required env vars: {', '.join(missing)}")


def _require_active_llm() -> None:
    if not settings.llm_api_key:
        pytest.skip(f"Missing required env var: {settings.llm_api_key_name}")


@pytest.mark.asyncio
@pytest.mark.network
async def test_live_graph_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    _require_active_llm()
    _require_settings("UPSTOX_ACCESS_TOKEN")
    monkeypatch.setattr(
        graph_module,
        "NODE_ALLOWED_TOOLS",
        {
        "analyst_bull": ["put_call_ratio"],
        "analyst_bear": ["delivery_percentage"],
        "researcher": [],
        "risk_manager": [],
        "portfolio_manager": [],
        },
    )
    before = count_debates_for_day(datetime.now(IST).date())
    debate_input = build_live_input("RELIANCE", triggered_by="manual")
    result = await run_debate(debate_input)
    after = count_debates_for_day(datetime.now(IST).date())

    assert result.decision is not None
    assert result.decision.symbol == "RELIANCE"
    assert result.transcript
    assert after == before + 1
