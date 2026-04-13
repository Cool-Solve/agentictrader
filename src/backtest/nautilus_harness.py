from __future__ import annotations

import argparse
import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
import shutil
from typing import Any

import pandas as pd
from pydantic import BaseModel, Field

from src.agents import graph as graph_module
from src.agents.state import DebateInput, DebateState, FiiDiiSnapshot, GlobalCue, GlobalCues, TradeDecision
from src.config import settings
from src.execution import PaperBroker, RiskEngine
from src.execution.orchestrator import _as_debate_positions
from src.journal.sqlite_store import upsert_debate
from src.signals import fetch_fundamentals, score_sentiment, score_technical
from src.tools.macro import global_cues
from src.tools.memory import upsert as memory_upsert
from src.tools.nse import fii_dii_flows, india_vix

from .data_loader import load_candles
from .metrics import summarize_trade_returns

SMOKE_TOOL_PROFILE = {
    "analyst_bull": ["put_call_ratio"],
    "analyst_bear": ["delivery_percentage"],
    "researcher": [],
    "risk_manager": [],
    "portfolio_manager": [],
}


class ReplaySummary(BaseModel):
    symbol: str
    interval: str
    source: str
    engine: str
    force_refresh: bool
    live_llm: bool
    tool_profile: str
    candles_count: int
    replay_events: int
    debates_completed: int
    decisions_completed: int
    hold_count: int = 0
    veto_count: int = 0
    fill_count: int = 0
    trade_count: int = 0
    window_start: datetime
    window_end: datetime
    debate_ids: list[str] = Field(default_factory=list)
    final_equity: float
    metrics: dict[str, float]
    nautilus_trader_available: bool
    nautilus_trader_version: str | None = None


def _coerce_global_cues(raw: dict[str, Any]) -> GlobalCues:
    return GlobalCues(
        cues={
            ticker: GlobalCue.model_validate(value)
            for ticker, value in raw.items()
            if isinstance(value, dict)
        }
    )


@contextmanager
def _temporary_storage(data_dir: str | Path | None) -> Iterator[None]:
    if data_dir is None:
        yield
        return

    original_data_dir = settings.DATA_DIR
    original_cache_dir = settings.CACHE_DIR
    resolved = Path(data_dir)
    settings.DATA_DIR = str(resolved)
    settings.CACHE_DIR = str(resolved / "cache")
    try:
        yield
    finally:
        settings.DATA_DIR = original_data_dir
        settings.CACHE_DIR = original_cache_dir


@contextmanager
def _tool_profile(profile: str) -> Iterator[None]:
    original = dict(graph_module.NODE_ALLOWED_TOOLS)
    if profile == "smoke":
        graph_module.NODE_ALLOWED_TOOLS = dict(SMOKE_TOOL_PROFILE)
    elif profile == "none":
        graph_module.NODE_ALLOWED_TOOLS = {name: [] for name in original}
    else:
        raise ValueError(f"Unsupported tool profile {profile!r}.")
    try:
        yield
    finally:
        graph_module.NODE_ALLOWED_TOOLS = original


def _clear_live_caches(symbol: str) -> None:
    symbol_name = symbol.upper().replace("|", "_").replace("/", "_")
    fundamentals_cache = settings.cache_dir_path / "fundamentals" / f"{symbol_name}.json"
    if fundamentals_cache.exists():
        fundamentals_cache.unlink()
    nse_cache = settings.cache_dir_path / "nse"
    if nse_cache.exists():
        shutil.rmtree(nse_cache)


def _nautilus_runtime() -> tuple[bool, str | None]:
    try:
        import nautilus_trader
    except Exception:
        return False, None
    return True, getattr(nautilus_trader, "__version__", None)


def _indicator_frame_for_selection(candles: pd.DataFrame) -> pd.DataFrame:
    from src.signals.technical import compute_indicator_frame

    return compute_indicator_frame(candles)


def _select_event_indexes(candles: pd.DataFrame, *, lookback_sessions: int, max_events: int) -> list[int]:
    frame = _indicator_frame_for_selection(candles)
    cutoff = frame["timestamp"].max() - pd.Timedelta(days=max(1, lookback_sessions))
    replay_slice = frame[frame["timestamp"] >= cutoff]
    if replay_slice.empty:
        replay_slice = frame.tail(max(1, max_events))

    preferred = replay_slice.index[replay_slice["macd_cross"].notna()].tolist()
    fallback = replay_slice.index.tolist()
    selected: list[int] = []
    for index in preferred + fallback[-max_events:]:
        if index not in selected:
            selected.append(int(index))
    selected = selected[-max_events:]
    return sorted(selected)


def _base_trade_decision(action: str, symbol: str, quantity: int, price: float, debate_id: str, reason: str) -> TradeDecision:
    return TradeDecision(
        action=action,
        symbol=symbol.upper(),
        quantity=max(0, int(quantity)),
        entry_price=float(price),
        stop_loss=0.0,
        target=0.0,
        confidence=1.0 if quantity > 0 else 0.0,
        reasoning=reason,
        dissenting_view="bounded replay",
        debate_id=debate_id,
    )


def _maybe_exit_position(broker: PaperBroker, candle: pd.Series) -> float | None:
    snapshot = broker.snapshot()
    position = snapshot.find_position(str(candle["symbol"]))
    if position is None:
        return None

    low = float(candle["low"])
    high = float(candle["high"])
    close = float(candle["close"])
    exit_price: float | None = None
    reason = "close"
    action = "SELL" if position.side == "LONG" else "COVER"
    if position.side == "LONG":
        if position.stop_loss is not None and low <= float(position.stop_loss):
            exit_price = float(position.stop_loss)
            reason = "stop_loss"
        elif position.target is not None and high >= float(position.target):
            exit_price = float(position.target)
            reason = "target"
    else:
        if position.stop_loss is not None and high >= float(position.stop_loss):
            exit_price = float(position.stop_loss)
            reason = "stop_loss"
        elif position.target is not None and low <= float(position.target):
            exit_price = float(position.target)
            reason = "target"

    if exit_price is None:
        broker.mark_to_market(position.symbol, close)
        return None

    decision = _base_trade_decision(
        action,
        position.symbol,
        position.quantity,
        exit_price,
        position.debate_id or f"replay-exit-{position.symbol}",
        f"bounded replay {reason}",
    )
    fill = broker.place(decision)
    broker.mark_to_market(position.symbol, fill.price)
    if position.side == "LONG":
        return round((fill.price - position.average_price) / position.average_price, 6)
    return round((position.average_price - fill.price) / position.average_price, 6)


def _live_context(symbol: str, *, force_refresh: bool, now: datetime) -> dict[str, Any]:
    if force_refresh:
        _clear_live_caches(symbol)
    fundamentals = fetch_fundamentals(symbol, now=now)
    cues_result = global_cues()
    vix_result = india_vix()
    fii_result = fii_dii_flows()
    return {
        "fundamentals": fundamentals,
        "global_cues": _coerce_global_cues(dict(cues_result.value)),
        "vix": float(vix_result.value.get("vix", 0.0) or 0.0),
        "fii_dii_today": FiiDiiSnapshot(
            trade_date=str(fii_result.value.get("trade_date", "")),
            records=list(fii_result.value.get("records", [])),
        ),
    }


def _build_debate_input(
    symbol: str,
    candles: pd.DataFrame,
    broker: PaperBroker,
    event_time: datetime,
    live_context: dict[str, Any],
) -> DebateInput:
    technical = score_technical(symbol, candles)
    sentiment = score_sentiment(symbol, now=event_time, window_minutes=240)
    snapshot = broker.snapshot()
    return DebateInput(
        symbol=symbol.upper(),
        technical=technical,
        sentiment=sentiment,
        fundamentals=live_context["fundamentals"].model_copy(update={"generated_at": event_time}),
        positions=_as_debate_positions(snapshot),
        cash=snapshot.cash,
        vix=float(live_context["vix"]),
        fii_dii_today=live_context["fii_dii_today"],
        global_cues=live_context["global_cues"],
        triggered_by="indicator",
    )


async def _run_bounded_debate(debate_input: DebateInput, *, created_at: datetime) -> DebateState:
    initial_state = DebateState.from_input(debate_input, created_at=created_at.astimezone(UTC))
    upsert_debate(
        debate_id=initial_state.debate_id,
        symbol=initial_state.symbol,
        created_at=initial_state.created_at,
        payload=initial_state.model_dump(mode="json"),
    )
    graph = graph_module.build_graph()
    result = await graph.ainvoke(initial_state.model_dump(mode="python"))
    final_state = DebateState.model_validate(result)
    memory_upsert(
        "debate",
        final_state.transcript_summary(),
        {
            "debate_id": final_state.debate_id,
            "symbol": final_state.symbol,
            "decision": final_state.decision.model_dump(mode="json") if final_state.decision else None,
        },
    )
    upsert_debate(
        debate_id=final_state.debate_id,
        symbol=final_state.symbol,
        created_at=final_state.created_at,
        payload=final_state.model_dump(mode="json"),
    )
    return final_state


def _synthetic_hold_state(debate_input: DebateInput, *, created_at: datetime) -> DebateState:
    state = DebateState.from_input(debate_input, created_at=created_at.astimezone(UTC))
    state.decision = _base_trade_decision("HOLD", state.symbol, 0, 0.0, state.debate_id, "Synthetic HOLD: --live-llm not set.")
    upsert_debate(
        debate_id=state.debate_id,
        symbol=state.symbol,
        created_at=state.created_at,
        payload=state.model_dump(mode="json"),
    )
    return state


async def run_replay(
    symbol: str,
    *,
    lookback_sessions: int = 1,
    interval: str = "15m",
    max_events: int = 2,
    force_refresh: bool = False,
    live_llm: bool = False,
    tool_profile: str = "smoke",
    start_cash: float = 100_000.0,
    data_dir: str | Path | None = "data/backtest",
) -> ReplaySummary:
    available, version = _nautilus_runtime()
    with _temporary_storage(data_dir):
        end_date = date.today()
        if interval in {"1m", "1min", "1minute", "5m", "5min", "5minute", "15m", "15min", "15minute"}:
            warmup_days = max(10, lookback_sessions * 5)
        else:
            warmup_days = max(120, lookback_sessions * 30)
        start_date = end_date - timedelta(days=warmup_days)
        candles = load_candles(
            symbol,
            start_date,
            end_date,
            interval,
            force_refresh=force_refresh,
            data_dir=settings.DATA_DIR,
        )
        event_indexes = _select_event_indexes(candles, lookback_sessions=lookback_sessions, max_events=max_events)
        if not event_indexes:
            raise RuntimeError("Replay selected zero events from the live historical candle window.")

        clock = {"now": datetime.now(UTC)}
        broker = PaperBroker(start_cash=start_cash, time_provider=lambda: clock["now"])
        risk_engine = RiskEngine()
        live_context = _live_context(symbol, force_refresh=force_refresh, now=datetime.now(UTC))
        trade_returns: list[float] = []
        equity_points: list[float] = [broker.snapshot().current_equity]
        debate_ids: list[str] = []
        decisions_completed = 0
        hold_count = 0
        veto_count = 0
        fill_count = 0

        with _tool_profile(tool_profile):
            for index in event_indexes:
                window = candles.iloc[: index + 1].copy()
                if window.empty:
                    continue
                row = window.iloc[-1].copy()
                row["symbol"] = symbol.upper()
                event_time = pd.Timestamp(row["timestamp"]).to_pydatetime().astimezone(UTC)
                clock["now"] = event_time
                broker.mark_to_market(symbol.upper(), float(row["close"]))
                exit_return = _maybe_exit_position(broker, row)
                if exit_return is not None:
                    trade_returns.append(exit_return)
                    fill_count += 1

                debate_input = _build_debate_input(symbol, window, broker, event_time, live_context)
                if live_llm:
                    debate_state = await _run_bounded_debate(debate_input, created_at=event_time)
                else:
                    debate_state = _synthetic_hold_state(debate_input, created_at=event_time)
                debate_ids.append(debate_state.debate_id)

                decision = debate_state.decision
                if decision is None:
                    equity_points.append(broker.snapshot().current_equity)
                    continue

                decisions_completed += 1
                if decision.action == "HOLD" or decision.quantity <= 0:
                    hold_count += 1
                    equity_points.append(broker.snapshot().current_equity)
                    continue

                veto = risk_engine.check(
                    decision,
                    broker.snapshot(),
                    technical=debate_input.technical,
                    now=event_time,
                    vix=debate_input.vix,
                )
                if veto is not None:
                    veto_count += 1
                    equity_points.append(broker.snapshot().current_equity)
                    continue

                fill = broker.place(decision)
                broker.mark_to_market(symbol.upper(), float(row["close"]))
                fill_count += 1
                equity_points.append(broker.snapshot().current_equity)

        metrics = summarize_trade_returns(
            trade_returns,
            start_equity=start_cash,
            equity_curve=pd.Series(equity_points, dtype="float64"),
        )
        snapshot = broker.snapshot()
        return ReplaySummary(
            symbol=symbol.upper(),
            interval=interval,
            source="upstox",
            engine="bounded_replay",
            force_refresh=bool(force_refresh),
            live_llm=bool(live_llm),
            tool_profile=tool_profile,
            candles_count=int(len(candles)),
            replay_events=int(len(event_indexes)),
            debates_completed=int(len(debate_ids)),
            decisions_completed=int(decisions_completed),
            hold_count=int(hold_count),
            veto_count=int(veto_count),
            fill_count=int(fill_count),
            trade_count=int(metrics["trade_count"]),
            window_start=pd.Timestamp(candles.iloc[0]["timestamp"]).to_pydatetime().astimezone(UTC),
            window_end=pd.Timestamp(candles.iloc[-1]["timestamp"]).to_pydatetime().astimezone(UTC),
            debate_ids=debate_ids,
            final_equity=round(snapshot.current_equity, 6),
            metrics=metrics,
            nautilus_trader_available=available,
            nautilus_trader_version=version,
        )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a bounded live-parity historical replay.")
    parser.add_argument("--symbol", required=True, help="Ticker symbol to replay.")
    parser.add_argument("--lookback-sessions", type=int, default=1, help="How many recent sessions to consider.")
    parser.add_argument("--interval", default="15m", help="Upstox historical interval to replay.")
    parser.add_argument("--max-events", type=int, default=2, help="Maximum replay events to debate.")
    parser.add_argument("--force-refresh", action="store_true", help="Bypass cached market inputs.")
    parser.add_argument("--live-llm", action="store_true", help="Use the real LLM graph instead of synthetic HOLDs.")
    parser.add_argument(
        "--tool-profile",
        choices=["smoke", "none"],
        default="smoke",
        help="How many real node tools to expose during replay.",
    )
    parser.add_argument("--start-cash", type=float, default=100_000.0, help="Starting paper cash for the replay.")
    parser.add_argument(
        "--data-dir",
        default="data/backtest",
        help="Backtest storage directory for replay trades, debates, and caches.",
    )
    return parser.parse_args()


async def _main_async() -> None:
    args = _parse_args()
    summary = await run_replay(
        args.symbol,
        lookback_sessions=args.lookback_sessions,
        interval=args.interval,
        max_events=args.max_events,
        force_refresh=args.force_refresh,
        live_llm=args.live_llm,
        tool_profile=args.tool_profile,
        start_cash=args.start_cash,
        data_dir=args.data_dir,
    )
    print(summary.model_dump_json(indent=2))


def _main() -> None:
    asyncio.run(_main_async())


if __name__ == "__main__":
    _main()
