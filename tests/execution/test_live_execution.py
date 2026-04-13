from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src import config as config_module
from src.agents import graph as graph_module
from src.agents.state import TradeDecision
from src.execution.orchestrator import ExecutionOrchestrator
from src.execution.paper import PaperBroker
from src.execution.upstox_live import UpstoxBroker
from src.journal.sqlite_store import count_rows


def _require_settings(*names: str) -> None:
    missing = [name for name in names if not getattr(config_module.settings, name)]
    if missing:
        pytest.skip(f"Missing required env vars: {', '.join(missing)}")


def _require_active_llm() -> None:
    if not config_module.settings.llm_api_key:
        pytest.skip(f"Missing required env var: {config_module.settings.llm_api_key_name}")


@pytest.mark.network
def test_upstox_sandbox_order_smoke() -> None:
    _require_settings("UPSTOX_SANDBOX_ACCESS_TOKEN")
    broker = UpstoxBroker(sandbox=True)
    try:
        fill = broker.place(
            TradeDecision(
                action="BUY",
                symbol="RELIANCE",
                quantity=1,
                entry_price=2500.0,
                stop_loss=2450.0,
                target=2550.0,
                confidence=0.5,
                reasoning="sandbox smoke",
                dissenting_view="none",
                debate_id="sandbox-smoke",
            )
        )
    finally:
        broker.close()

    assert fill.mode == "sandbox"
    assert fill.order_id


@pytest.mark.asyncio
@pytest.mark.network
async def test_live_debate_to_paper_execution_smoke(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    _require_active_llm()
    _require_settings("UPSTOX_ACCESS_TOKEN")
    monkeypatch.setattr(config_module.settings, "DATA_DIR", str(tmp_path))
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

    broker = PaperBroker(start_cash=250_000.0)
    orchestrator = ExecutionOrchestrator(broker)
    before_trades = count_rows("trades")
    result = await orchestrator.process_manual("RELIANCE")
    after_trades = count_rows("trades")

    assert result.decision is not None
    assert result.decision.symbol == "RELIANCE"
    assert result.debate_state is not None
    if result.fill is not None:
        assert result.fill.mode == "paper"
        assert after_trades == before_trades + 1
    else:
        assert result.status in {"hold", "vetoed"}
        assert after_trades == before_trades
