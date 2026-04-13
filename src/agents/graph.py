from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, TypedDict, cast
from zoneinfo import ZoneInfo

from langgraph.graph import END, START, StateGraph

from src.config import settings
from src.data.upstox_client import Position, UpstoxClient
from src.journal.sqlite_store import count_debates_for_day, fetch_debate, insert_system_event, upsert_debate, upsert_service_heartbeat
from src.signals import fetch_fundamentals, score_sentiment, score_technical
from src.signals.technical import _load_live_candles
from src.tools import registry as default_registry
from src.tools.base import ToolRegistry, ToolResult
from src.tools.macro import global_cues
from src.tools.memory import upsert as memory_upsert
from src.tools.nse import fii_dii_flows, india_vix

from .llm_router import run_node
from .state import DebateInput, DebateState, DebateTurn, FiiDiiSnapshot, GlobalCue, GlobalCues, RiskVerdict, TradeDecision

IST = ZoneInfo("Asia/Kolkata")


class DebateBudgetExceeded(RuntimeError):
    """Raised when a new debate would exceed the daily budget."""


def _append_items(left: list[Any], right: list[Any] | None) -> list[Any]:
    if not right:
        return list(left)
    return [*left, *right]


class GraphState(TypedDict):
    debate_id: str
    created_at: datetime
    symbol: str
    technical: dict[str, Any]
    sentiment: dict[str, Any]
    fundamentals: dict[str, Any]
    positions: list[dict[str, Any]]
    cash: float
    vix: float
    fii_dii_today: dict[str, Any]
    global_cues: dict[str, Any]
    triggered_by: Literal["news", "indicator", "risk_check", "manual", "monitor"]
    trigger_context: dict[str, Any]
    status: Literal["running", "completed", "failed", "cancelled"]
    failure_reason: str | None
    bull_case: str | None
    bear_case: str | None
    researcher_notes: str | None
    risk_verdict: dict[str, Any] | None
    decision: dict[str, Any] | None
    transcript: Annotated[list[Any], _append_items]
    tool_calls: Annotated[list[Any], _append_items]


NODE_ALLOWED_TOOLS = {
    "analyst_bull": ["options_chain", "put_call_ratio", "delivery_percentage", "chart_vision", "quick_backtest"],
    "analyst_bear": ["options_chain", "put_call_ratio", "delivery_percentage", "chart_vision", "quick_backtest"],
    "researcher": ["web_search", "memory.recall", "economic_calendar", "earnings_calendar", "corporate_actions"],
    "risk_manager": ["correlation_check", "position_heat", "india_vix", "fii_dii_flows", "quick_backtest"],
    "portfolio_manager": [],
}


def _state_from_graph(graph_state: GraphState) -> DebateState:
    return DebateState.model_validate(graph_state)


def _graph_payload(state: DebateState) -> GraphState:
    return cast(GraphState, state.model_dump(mode="python"))


def _persist_state(state: DebateState) -> None:
    upsert_debate(
        debate_id=state.debate_id,
        symbol=state.symbol,
        created_at=state.created_at,
        payload=state.model_dump(mode="json"),
    )


def _load_latest_state(fallback: DebateState) -> DebateState:
    persisted = fetch_debate(fallback.debate_id)
    if persisted is None:
        return fallback
    return DebateState.model_validate(persisted)


def _record_graph_event(
    event_type: str,
    *,
    state: DebateState | None = None,
    level: str = "info",
    payload: dict[str, Any] | None = None,
) -> None:
    insert_system_event(
        {
            "source": "debate_graph",
            "event_type": event_type,
            "level": level,
            "symbol": state.symbol if state is not None else None,
            "debate_id": state.debate_id if state is not None else None,
            "payload": payload or {},
        }
    )


def _record_graph_heartbeat(
    *,
    status: str,
    state: DebateState | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    heartbeat_payload = {
        "fresh_for_seconds": 180,
        "last_debate_id": state.debate_id if state is not None else None,
        "last_symbol": state.symbol if state is not None else None,
    }
    if payload:
        heartbeat_payload.update(payload)
    upsert_service_heartbeat(
        {
            "service": "debate_graph",
            "status": status,
            "last_seen_at": datetime.now(UTC),
            "payload": heartbeat_payload,
        }
    )


def _merge_patch(state: DebateState, patch: dict[str, Any]) -> DebateState:
    payload = state.model_dump(mode="json")
    for key, value in patch.items():
        if key in {"transcript", "tool_calls"}:
            existing = list(payload.get(key, []))
            payload[key] = existing + [
                item.model_dump(mode="json") if hasattr(item, "model_dump") else item for item in value
            ]
        elif hasattr(value, "model_dump"):
            payload[key] = value.model_dump(mode="json")
        else:
            payload[key] = value
    return DebateState.model_validate(payload)


async def _execute_node(
    llm_node_name: str,
    graph_state: GraphState,
    *,
    tool_registry: ToolRegistry,
    sonnet_create: Any = None,
    gemini_generate: Any = None,
) -> tuple[dict[str, Any], DebateState]:
    current = _state_from_graph(graph_state)
    result = await run_node(
        llm_node_name,
        current,
        NODE_ALLOWED_TOOLS[llm_node_name],
        tool_registry=tool_registry,
        sonnet_create=sonnet_create,
        gemini_generate=gemini_generate,
    )
    if llm_node_name == "analyst_bull":
        patch: dict[str, Any] = {"bull_case": result.output.thesis}
    elif llm_node_name == "analyst_bear":
        patch = {"bear_case": result.output.thesis}
    elif llm_node_name == "researcher":
        patch = {"researcher_notes": result.output.summary}
    elif llm_node_name == "risk_manager":
        patch = {"risk_verdict": result.output}
    else:
        patch = {"decision": result.output}

    patch["transcript"] = [result.turn]
    patch["tool_calls"] = result.tool_calls
    merged = _merge_patch(current, patch)
    _persist_state(merged)
    return patch, merged


def build_graph(
    *,
    tool_registry: ToolRegistry | None = None,
    sonnet_create: Any = None,
    gemini_generate: Any = None,
):
    registry = tool_registry or default_registry
    builder = StateGraph(GraphState)

    async def bull_node(state: GraphState) -> dict[str, Any]:
        patch, _ = await _execute_node(
            "analyst_bull",
            state,
            tool_registry=registry,
            sonnet_create=sonnet_create,
            gemini_generate=gemini_generate,
        )
        return patch

    async def bear_node(state: GraphState) -> dict[str, Any]:
        patch, _ = await _execute_node(
            "analyst_bear",
            state,
            tool_registry=registry,
            sonnet_create=sonnet_create,
            gemini_generate=gemini_generate,
        )
        return patch

    async def researcher_node(state: GraphState) -> dict[str, Any]:
        patch, _ = await _execute_node(
            "researcher",
            state,
            tool_registry=registry,
            sonnet_create=sonnet_create,
            gemini_generate=gemini_generate,
        )
        return patch

    async def risk_node(state: GraphState) -> dict[str, Any]:
        patch, _ = await _execute_node(
            "risk_manager",
            state,
            tool_registry=registry,
            sonnet_create=sonnet_create,
            gemini_generate=gemini_generate,
        )
        return patch

    async def pm_node(state: GraphState) -> dict[str, Any]:
        patch, _ = await _execute_node(
            "portfolio_manager",
            state,
            tool_registry=registry,
            sonnet_create=sonnet_create,
            gemini_generate=gemini_generate,
        )
        return patch

    builder.add_node("bull", bull_node)
    builder.add_node("bear", bear_node)
    builder.add_node("researcher", researcher_node)
    builder.add_node("risk", risk_node)
    builder.add_node("pm", pm_node)

    builder.add_edge(START, "bull")
    builder.add_edge(START, "bear")
    builder.add_edge(["bull", "bear"], "researcher")
    builder.add_edge("researcher", "risk")
    builder.add_edge("risk", "pm")
    builder.add_edge("pm", END)

    return builder.compile()


def _debate_day() -> datetime.date:
    return datetime.now(IST).date()


def _enforce_daily_budget() -> None:
    used = count_debates_for_day(_debate_day())
    if used >= settings.DEBATE_DAILY_LIMIT:
        raise DebateBudgetExceeded(
            f"Debate budget exhausted for {_debate_day().isoformat()}: "
            f"{used}/{settings.DEBATE_DAILY_LIMIT} debates already recorded."
        )


async def run_debate(
    debate_input: DebateInput,
    *,
    tool_registry: ToolRegistry | None = None,
    sonnet_create: Any = None,
    gemini_generate: Any = None,
) -> DebateState:
    _enforce_daily_budget()
    initial_state = DebateState.from_input(debate_input)
    _persist_state(initial_state)
    _record_graph_event(
        "debate_started",
        state=initial_state,
        payload={"debate_input": debate_input.model_dump(mode="json")},
    )
    _record_graph_heartbeat(status="ok", state=initial_state, payload={"phase": "started"})
    try:
        graph = build_graph(
            tool_registry=tool_registry,
            sonnet_create=sonnet_create,
            gemini_generate=gemini_generate,
        )
        result = await graph.ainvoke(_graph_payload(initial_state))
        final_state = _state_from_graph(result).model_copy(update={"status": "completed", "failure_reason": None})
        if not final_state.transcript:
            raise RuntimeError(f"Debate {final_state.debate_id} completed without any transcript turns.")
        summary_text = final_state.transcript_summary()
        memory_upsert(
            "debate",
            summary_text,
            {
                "debate_id": final_state.debate_id,
                "symbol": final_state.symbol,
                "decision": final_state.decision.model_dump(mode="json") if final_state.decision else None,
            },
        )
        _persist_state(final_state)
        _record_graph_event(
            "debate_completed",
            state=final_state,
            payload={
                "decision": final_state.decision.model_dump(mode="json") if final_state.decision else None,
                "transcript_count": len(final_state.transcript),
                "tool_calls": [tool_call.model_dump(mode="json") for tool_call in final_state.tool_calls],
            },
        )
        _record_graph_heartbeat(status="ok", state=final_state, payload={"phase": "completed"})
        return final_state
    except asyncio.CancelledError as error:
        latest_state = _load_latest_state(initial_state)
        reason = str(error) or "Debate run was cancelled before completion."
        cancelled_state = latest_state.model_copy(update={"status": "cancelled", "failure_reason": reason})
        _persist_state(cancelled_state)
        _record_graph_event(
            "error",
            state=cancelled_state,
            level="error",
            payload={"message": reason, "reason": "cancelled"},
        )
        _record_graph_heartbeat(
            status="degraded",
            state=cancelled_state,
            payload={"phase": "cancelled", "error": reason},
        )
        raise
    except Exception as error:
        latest_state = _load_latest_state(initial_state)
        failed_state = latest_state.model_copy(update={"status": "failed", "failure_reason": str(error)})
        _persist_state(failed_state)
        _record_graph_event(
            "error",
            state=failed_state,
            level="error",
            payload={"message": str(error)},
        )
        _record_graph_heartbeat(status="degraded", state=failed_state, payload={"phase": "error", "error": str(error)})
        raise


def _coerce_global_cues(raw: dict[str, Any]) -> GlobalCues:
    return GlobalCues(
        cues={
            ticker: GlobalCue.model_validate(value)
            for ticker, value in raw.items()
            if isinstance(value, dict)
        }
    )


def _coerce_positions(positions: list[Position]) -> list[Position]:
    return [Position.model_validate(position) for position in positions]


def build_live_input(symbol: str, *, triggered_by: Literal["news", "indicator", "risk_check", "manual", "monitor"] = "manual") -> DebateInput:
    normalized = symbol.upper()
    candles = _load_live_candles(normalized, "1d", 120)
    technical = score_technical(normalized, candles)
    sentiment = score_sentiment(normalized, now=datetime.now(UTC), window_minutes=240)
    fundamentals = fetch_fundamentals(normalized)

    client = UpstoxClient()
    try:
        positions = client.get_positions()
        funds = client.get_funds()
    finally:
        client.close()

    cues = global_cues()
    vix_result = india_vix()
    fii_result = fii_dii_flows()

    return DebateInput(
        symbol=normalized,
        technical=technical,
        sentiment=sentiment,
        fundamentals=fundamentals,
        positions=_coerce_positions(positions),
        cash=funds.available_cash,
        vix=float(vix_result.value.get("vix", 0.0) or 0.0),
        fii_dii_today=FiiDiiSnapshot(
            trade_date=str(fii_result.value.get("trade_date", "")),
            records=list(fii_result.value.get("records", [])),
        ),
        global_cues=_coerce_global_cues(dict(cues.value)),
        triggered_by=triggered_by,
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the Phase 04 debate graph.")
    parser.add_argument("--dry-run", action="store_true", help="Run the debate and print the decision without execution.")
    parser.add_argument("--symbol", required=True, help="Ticker symbol to debate.")
    parser.add_argument(
        "--triggered-by",
        default="manual",
        choices=["news", "indicator", "risk_check", "manual", "monitor"],
        help="Why the debate was triggered.",
    )
    return parser.parse_args()


async def _main_async() -> None:
    args = _parse_args()
    debate_input = build_live_input(args.symbol, triggered_by=args.triggered_by)
    result = await run_debate(debate_input)
    if result.decision is None:
        raise RuntimeError("Debate completed without a final TradeDecision.")
    print(result.decision.model_dump_json(indent=2))


def _main() -> None:
    asyncio.run(_main_async())


if __name__ == "__main__":
    _main()
