from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime

from src.agents.state import DebateInput, DebateState, FiiDiiSnapshot, GlobalCues, TradeDecision
from src.config import settings
from src.signals.base import FundamentalsView, SentimentView, TechnicalView

from . import Fill
from .live_supervisor import MarketDataSupervisorResult
from .orchestrator import ExecutionOrchestrator
from .paper import PaperBroker
from .risk import RiskEngine


class _CaptureNotifier:
    def __init__(self) -> None:
        self.alerts: list[str] = []
        self.fills: list[Fill] = []

    async def post_fill(self, fill, decision) -> bool:
        self.fills.append(fill)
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
            rsi_14=48.0,
            macd_state="neutral",
            macd_cross_age_min=None,
            vwap_status="at",
            ema_stack="mixed",
            atr_14=10.0,
            support=95.0,
            resistance=105.0,
            score=0.0,
        ),
        sentiment=SentimentView(
            symbol=symbol,
            generated_at=now,
            window_minutes=240,
            n_briefs=0,
            weighted_direction=0.0,
            dominant_event_type=None,
            max_magnitude=0,
            most_recent_brief_id=None,
            score=0.0,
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


async def _fake_debate_runner(debate_input: DebateInput) -> DebateState:
    state = DebateState.from_input(debate_input)
    state.decision = TradeDecision(
        action="BUY",
        symbol=debate_input.symbol,
        quantity=1,
        entry_price=100.0,
        stop_loss=98.0,
        target=104.0,
        confidence=0.5,
        reasoning="drill decision",
        dissenting_view="none",
        debate_id=state.debate_id,
    )
    return state


async def _run_async(drawdown: float) -> dict[str, object]:
    broker = PaperBroker(start_cash=100_000.0)
    broker.set_halt_new_entries(False, None)
    broker._cash = round(broker.snapshot().start_of_day_equity * (1 - drawdown), 6)  # type: ignore[attr-defined]

    notifier = _CaptureNotifier()
    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=notifier,
        debate_runner=_fake_debate_runner,
        debate_input_builder=_build_input,
    )
    fired = await orchestrator.enforce_kill_switch()
    result = await orchestrator.process_manual("RELIANCE")

    if not fired:
        raise RuntimeError("Drawdown drill did not fire the kill-switch.")
    if not notifier.alerts:
        raise RuntimeError("Drawdown drill did not emit a Telegram alert.")
    if result.status != "vetoed" or result.risk_veto is None or result.risk_veto.rule != "max_daily_loss":
        raise RuntimeError("Drawdown drill did not halt new debate-driven entries.")

    return {
        "mode": "drawdown",
        "drawdown": drawdown,
        "kill_switch_fired": fired,
        "alerts": notifier.alerts,
        "result": result.model_dump(mode="json"),
    }


async def _run_budget_async(spend_inr: float) -> dict[str, object]:
    broker = PaperBroker(start_cash=100_000.0)
    notifier = _CaptureNotifier()
    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=notifier,
        risk_engine=RiskEngine(spend_provider=lambda: spend_inr),
        debate_runner=_fake_debate_runner,
        debate_input_builder=_build_input,
    )
    fired = await orchestrator.enforce_kill_switch()
    result = await orchestrator.process_manual("RELIANCE")

    if not fired:
        raise RuntimeError("Budget drill did not fire the kill-switch.")
    if not notifier.alerts:
        raise RuntimeError("Budget drill did not emit a Telegram alert.")
    if result.status != "vetoed" or result.risk_veto is None or result.risk_veto.rule != "budget_exhausted":
        raise RuntimeError("Budget drill did not halt new debate-driven entries.")

    return {
        "mode": "budget",
        "estimated_spend_inr": spend_inr,
        "kill_switch_fired": fired,
        "alerts": notifier.alerts,
        "result": result.model_dump(mode="json"),
    }


async def _fake_tick_stream(symbols: list[str], *, timeout_after_ticks: int = 1):
    for index, symbol in enumerate(symbols):
        yield type(
            "TickLike",
            (),
            {
                "symbol": symbol,
                "last_price": 101.0 + index,
            },
        )()
    await asyncio.sleep(3600)
    if timeout_after_ticks < 0:
        return


async def _run_network_partition_async(stale_after_seconds: float) -> dict[str, object]:
    broker = PaperBroker(start_cash=100_000.0)
    entry = TradeDecision(
        action="BUY",
        symbol="RELIANCE",
        quantity=1,
        entry_price=100.0,
        stop_loss=98.0,
        target=104.0,
        confidence=0.6,
        reasoning="network drill entry",
        dissenting_view="none",
        debate_id="network-drill-entry",
    )
    broker.place(entry)

    notifier = _CaptureNotifier()
    orchestrator = ExecutionOrchestrator(
        broker,
        notifier=notifier,
        tick_stream_factory=lambda symbols: _fake_tick_stream(symbols),
    )
    original_stale = settings.UPSTOX_STREAM_STALE_AFTER_SECONDS
    original_idle = settings.UPSTOX_STREAM_IDLE_CHECK_SECONDS
    settings.UPSTOX_STREAM_STALE_AFTER_SECONDS = int(stale_after_seconds)
    settings.UPSTOX_STREAM_IDLE_CHECK_SECONDS = 1
    try:
        result: MarketDataSupervisorResult = await orchestrator.monitor_market_data(
            symbols=["RELIANCE"],
            max_runtime_seconds=stale_after_seconds + 3,
        )
    finally:
        settings.UPSTOX_STREAM_STALE_AFTER_SECONDS = original_stale
        settings.UPSTOX_STREAM_IDLE_CHECK_SECONDS = original_idle

    if not result.stale_triggered:
        raise RuntimeError("Network partition drill did not trigger the stale-stream fallback.")
    if not notifier.alerts:
        raise RuntimeError("Network partition drill did not emit a Telegram alert.")
    if broker.snapshot().open_positions_count() != 0:
        raise RuntimeError("Network partition drill did not flatten open positions.")

    return {
        "mode": "network_partition",
        "stale_after_seconds": stale_after_seconds,
        "alerts": notifier.alerts,
        "fills": [fill.model_dump(mode="json") for fill in notifier.fills],
        "result": result.model_dump(mode="json"),
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the Phase 05 drawdown drill.")
    parser.add_argument(
        "--mode",
        choices=["drawdown", "budget", "network_partition"],
        default="drawdown",
        help="Phase 08 drill mode to execute.",
    )
    parser.add_argument("--drawdown", type=float, default=0.02, help="Drawdown fraction to inject into paper equity.")
    parser.add_argument(
        "--estimated-spend-inr",
        type=float,
        default=4000.0,
        help="Synthetic LLM spend used for the budget drill.",
    )
    parser.add_argument(
        "--stale-after-seconds",
        type=float,
        default=3.0,
        help="Stale-stream threshold used for the network partition drill.",
    )
    return parser.parse_args()


def _main() -> None:
    args = _parse_args()
    if args.mode == "budget":
        payload = asyncio.run(_run_budget_async(args.estimated_spend_inr))
    elif args.mode == "network_partition":
        payload = asyncio.run(_run_network_partition_async(args.stale_after_seconds))
    else:
        payload = asyncio.run(_run_async(args.drawdown))
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    _main()
