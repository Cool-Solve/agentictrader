from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
import json
import logging
from pathlib import Path
from typing import Any, Callable, Sequence

from pydantic import BaseModel, ValidationError

from src.config import settings
from src.llm.caching import cached_system_prompt
from src.llm.clients import get_gemini_pro, get_primary_llm
from src.tools import registry as default_registry
from src.tools.base import BudgetExceeded, ToolError, ToolRegistry, ToolResult

from .state import AnalystCase, DebateState, DebateTurn, ResearchSummary, RiskVerdict, TradeDecision

PROMPTS_DIR = Path(__file__).with_name("prompts")
MAX_NODE_ITERATIONS = 6
MAX_PARSE_RETRIES = 2
MAX_TOKENS_RETRY = 600

logger = logging.getLogger(__name__)

NODE_PROMPTS = {
    "analyst_bull": "bull_analyst.md",
    "analyst_bear": "bear_analyst.md",
    "researcher": "researcher.md",
    "risk_manager": "risk_manager.md",
    "portfolio_manager": "portfolio_manager.md",
}

NODE_OUTPUT_MODELS: dict[str, type[BaseModel]] = {
    "analyst_bull": AnalystCase,
    "analyst_bear": AnalystCase,
    "researcher": ResearchSummary,
    "risk_manager": RiskVerdict,
    "portfolio_manager": TradeDecision,
}

TOOL_DEFINITIONS: dict[str, dict[str, Any]] = {
    "options_chain": {
        "description": "Fetch a current NSE options-chain snapshot for an Indian equity symbol.",
        "input_schema": {
            "type": "object",
            "properties": {"symbol": {"type": "string", "description": "Ticker symbol such as RELIANCE."}},
            "required": ["symbol"],
        },
    },
    "put_call_ratio": {
        "description": "Fetch the OI-based put-call ratio for an NSE symbol.",
        "input_schema": {
            "type": "object",
            "properties": {"symbol": {"type": "string"}},
            "required": ["symbol"],
        },
    },
    "delivery_percentage": {
        "description": "Fetch the recent NSE delivery percentage for an equity symbol.",
        "input_schema": {
            "type": "object",
            "properties": {"symbol": {"type": "string"}},
            "required": ["symbol"],
        },
    },
    "chart_vision": {
        "description": "Render recent candles and analyze the chart pattern for a symbol and timeframe.",
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "timeframe": {"type": "string", "description": "A candle interval such as 1d or 1m."},
            },
            "required": ["symbol"],
        },
    },
    "quick_backtest": {
        "description": "Run a quick EMA crossover backtest for a symbol with the supplied params.",
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string"},
                "lookback_days": {"type": "integer"},
                "params": {
                    "type": "object",
                    "properties": {
                        "fast_ema": {"type": "integer"},
                        "slow_ema": {"type": "integer"},
                    },
                },
            },
            "required": ["symbol", "params"],
        },
    },
    "web_search": {
        "description": "Search the web for fresh market context and summarize the results.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    "memory.recall": {
        "description": "Recall similar prior debates or news from Qdrant memory.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "filters": {"type": "object"},
                "k": {"type": "integer"},
            },
            "required": ["query"],
        },
    },
    "economic_calendar": {
        "description": "Fetch upcoming India-relevant economic events.",
        "input_schema": {
            "type": "object",
            "properties": {"days_ahead": {"type": "integer"}},
        },
    },
    "earnings_calendar": {
        "description": "Fetch near-term earnings or board-event dates for a watchlist.",
        "input_schema": {
            "type": "object",
            "properties": {
                "watchlist": {
                    "type": "array",
                    "items": {"type": "string"},
                }
            },
        },
    },
    "corporate_actions": {
        "description": "Fetch upcoming corporate actions for symbols in a watchlist.",
        "input_schema": {
            "type": "object",
            "properties": {
                "watchlist": {
                    "type": "array",
                    "items": {"type": "string"},
                }
            },
        },
    },
    "india_vix": {
        "description": "Fetch the latest India VIX snapshot for current market volatility.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    "fii_dii_flows": {
        "description": "Fetch the latest FII and DII flow snapshot.",
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    "correlation_check": {
        "description": "Measure correlation between the candidate symbol and current open positions.",
        "input_schema": {
            "type": "object",
            "properties": {
                "new_symbol": {"type": "string"},
                "current_positions": {"type": "array", "items": {"type": "object"}},
                "lookback_days": {"type": "integer"},
            },
            "required": ["new_symbol"],
        },
    },
    "position_heat": {
        "description": "Compute portfolio heat from positions, stop losses, and portfolio equity.",
        "input_schema": {
            "type": "object",
            "properties": {
                "positions": {"type": "array", "items": {"type": "object"}},
                "stop_losses": {"type": "object"},
                "portfolio_equity": {"type": "number"},
            },
        },
    },
}

ANTHROPIC_TOOL_ALIASES = {
    "memory.recall": "memory_recall",
}
ANTHROPIC_TOOL_NAMES = {value: key for key, value in ANTHROPIC_TOOL_ALIASES.items()}


@dataclass
class NodeRunResult:
    output: BaseModel
    raw_text: str
    tool_calls: list[ToolResult]
    turn: DebateTurn


async def _call_model(callable_: Callable[..., Any], **kwargs: Any) -> Any:
    if asyncio.iscoroutinefunction(callable_):
        return await callable_(**kwargs)
    return await asyncio.to_thread(callable_, **kwargs)


def _shared_prompt() -> str:
    return (PROMPTS_DIR / "_shared.md").read_text(encoding="utf-8").strip()


def _persona_prompt(node_name: str) -> str:
    filename = NODE_PROMPTS[node_name]
    return (PROMPTS_DIR / filename).read_text(encoding="utf-8").strip()


def build_system_blocks(node_name: str) -> list[dict[str, Any]]:
    blocks = cached_system_prompt(_shared_prompt())
    blocks.append({"type": "text", "text": _persona_prompt(node_name)})
    return blocks


def _node_output_model(node_name: str) -> type[BaseModel]:
    return NODE_OUTPUT_MODELS[node_name]


def _anthropic_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    schema = model.model_json_schema()
    unsupported_keys = {
        "default",
        "exclusiveMaximum",
        "exclusiveMinimum",
        "format",
        "maximum",
        "minimum",
        "title",
    }

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            updated = {key: walk(value) for key, value in node.items() if key not in unsupported_keys}
            if updated.get("type") == "object":
                updated.setdefault("additionalProperties", False)
            return updated
        if isinstance(node, list):
            return [walk(item) for item in node]
        return node

    return walk(schema)


def _tool_payload(name: str) -> dict[str, Any]:
    tool = TOOL_DEFINITIONS[name]
    return {
        "name": ANTHROPIC_TOOL_ALIASES.get(name, name),
        "description": tool["description"],
        "input_schema": tool["input_schema"],
    }


def _build_user_content(node_name: str, state: DebateState, allowed_tools: Sequence[str], preflight: str | None) -> str:
    schema = _anthropic_json_schema(_node_output_model(node_name))
    payload = {
        "node_name": node_name,
        "market_state": state.model_dump(mode="json"),
        "allowed_tools": list(allowed_tools),
        "risk_preflight": preflight,
        "required_json_schema": schema,
        "instructions": [
            "Use the provided market state first; do not restate obvious fields.",
            "Only call a tool if it materially reduces uncertainty for your node.",
            "Prefer zero or one tool call unless the extra call is clearly necessary.",
            "Keep the final JSON concise and decision-ready.",
            "Return only valid JSON that matches the required schema.",
        ],
    }
    return json.dumps(payload, indent=2, default=str)


def _block_to_dict(block: Any) -> dict[str, Any]:
    if isinstance(block, dict):
        return dict(block)
    if hasattr(block, "model_dump"):
        return block.model_dump(mode="json", exclude_none=True)
    payload: dict[str, Any] = {}
    for field in ("type", "text", "id", "name", "input", "tool_use_id", "is_error"):
        if hasattr(block, field):
            value = getattr(block, field)
            if value is not None:
                payload[field] = value
    return payload


def _text_from_response(response: Any) -> str:
    fragments = [
        str(getattr(block, "text", "") or "")
        for block in getattr(response, "content", [])
        if getattr(block, "type", "") == "text"
    ]
    return "\n".join(fragment for fragment in fragments if fragment).strip()


def _strip_code_fences(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```") and stripped.endswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 3:
            return "\n".join(lines[1:-1]).strip()
    return stripped


def _extract_json_candidate(text: str) -> str:
    stripped = _strip_code_fences(text)
    try:
        json.loads(stripped)
        return stripped
    except json.JSONDecodeError:
        pass

    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        candidate = stripped[start : end + 1]
        json.loads(candidate)
        return candidate
    raise json.JSONDecodeError("Unable to locate a valid JSON object.", stripped, 0)


def _portfolio_equity(state: DebateState) -> float:
    position_value = 0.0
    for position in state.positions:
        price = position.last_price or position.average_price or 0.0
        position_value += price * position.quantity
    return max(state.cash + position_value, 1.0)


def _augment_tool_input(name: str, tool_input: dict[str, Any], state: DebateState) -> dict[str, Any]:
    payload = dict(tool_input)
    if name in {"options_chain", "put_call_ratio", "delivery_percentage", "chart_vision"}:
        payload.setdefault("symbol", state.symbol)
    if name == "quick_backtest":
        payload.setdefault("symbol", state.symbol)
        payload.setdefault("params", {"fast_ema": 9, "slow_ema": 21})
    if name == "web_search":
        payload.setdefault("query", f"{state.symbol} latest market news")
    if name in {"earnings_calendar", "corporate_actions"}:
        payload.setdefault("watchlist", [state.symbol])
    if name == "correlation_check":
        payload.setdefault("new_symbol", state.symbol)
        payload.setdefault("current_positions", [position.model_dump(mode="json") for position in state.positions])
    if name == "position_heat":
        payload.setdefault("positions", [position.model_dump(mode="json") for position in state.positions])
        payload.setdefault("stop_losses", {})
        payload.setdefault("portfolio_equity", _portfolio_equity(state))
    return payload


async def _dispatch_tool(
    registry: ToolRegistry,
    state: DebateState,
    name: str,
    tool_input: dict[str, Any],
) -> ToolResult:
    payload = _augment_tool_input(name, tool_input, state)
    try:
        return await registry.call(name, debate_id=state.debate_id, **payload)
    except BudgetExceeded as error:
        return ToolError(
            name=name,
            value={"inputs": payload},
            evidence=["Debate tool budget exceeded"],
            timestamp=datetime.now(UTC),
            error=str(error),
            provider="local",
        )
    except Exception as error:
        return ToolError(
            name=name,
            value={"inputs": payload},
            evidence=[f"{name} failed during llm_router dispatch"],
            timestamp=datetime.now(UTC),
            error=str(error),
            provider="local",
        )


def _tool_result_block(result: ToolResult, tool_use_id: str) -> dict[str, Any]:
    payload = {
        "name": result.name,
        "value": result.value,
        "evidence": result.evidence,
        "provider": result.provider,
        "cache_hit": result.cache_hit,
    }
    if isinstance(result, ToolError):
        payload["error"] = result.error
    return {
        "type": "tool_result",
        "tool_use_id": tool_use_id,
        "content": json.dumps(payload, default=str),
        "is_error": isinstance(result, ToolError),
    }


async def _risk_preflight(
    state: DebateState,
    *,
    gemini_generate: Callable[..., Any] | None,
) -> str | None:
    if gemini_generate is None and settings.GOOGLE_API_KEY:
        gemini_generate = get_gemini_pro().models.generate_content
    if gemini_generate is None:
        return (
            f"Local preflight: vix={state.vix}, cash={state.cash}, open_positions={len(state.positions)}, "
            f"triggered_by={state.triggered_by}."
        )

    response = await _call_model(
        gemini_generate,
        contents=(
            "Summarize the pre-trade risk posture for the risk manager in 3 short sentences.\n\n"
            + json.dumps(state.model_dump(mode="json"), default=str)
        ),
        config={"temperature": 0},
    )
    return str(getattr(response, "text", "") or "").strip() or None


async def _repair_output(
    node_name: str,
    raw_text: str,
    output_model: type[BaseModel],
    error_text: str,
    *,
    gemini_generate: Callable[..., Any] | None,
    sonnet_create: Callable[..., Any] | None,
) -> BaseModel:
    if gemini_generate is None and settings.GOOGLE_API_KEY:
        gemini_generate = get_gemini_pro().models.generate_content
    if gemini_generate is not None:
        response = await _call_model(
            gemini_generate,
            contents=(
                "Repair invalid JSON into valid JSON matching the required schema. Return JSON only.\n\n"
                + json.dumps(
                    {
                        "node_name": node_name,
                        "raw_text": raw_text,
                        "error": error_text,
                        "schema": _anthropic_json_schema(output_model),
                    },
                    default=str,
                )
            ),
            config={"temperature": 0},
        )
        repaired_text = str(getattr(response, "text", "") or "").strip()
        if repaired_text:
            candidate = _extract_json_candidate(repaired_text)
            return output_model.model_validate_json(candidate)
    if sonnet_create is not None:
        repair_response = await _call_model(
            sonnet_create,
            model=settings.llm_model,
            max_tokens=300,
            temperature=0,
            system=cached_system_prompt(
                "Repair invalid JSON into valid JSON matching the required schema. Return JSON only."
            ),
            messages=[
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "node_name": node_name,
                            "raw_text": raw_text,
                            "error": error_text,
                            "schema": _anthropic_json_schema(output_model),
                        },
                        default=str,
                    ),
                }
            ],
            output_config={"format": {"type": "json_schema", "schema": _anthropic_json_schema(output_model)}},
        )
        candidate = _extract_json_candidate(_text_from_response(repair_response))
        return output_model.model_validate_json(candidate)
    candidate = _extract_json_candidate(raw_text)
    return output_model.model_validate_json(candidate)


async def _parse_output(
    node_name: str,
    raw_text: str,
    output_model: type[BaseModel],
    *,
    gemini_generate: Callable[..., Any] | None,
    sonnet_create: Callable[..., Any] | None,
) -> BaseModel:
    try:
        candidate = _extract_json_candidate(raw_text)
        return output_model.model_validate_json(candidate)
    except (json.JSONDecodeError, ValidationError) as error:
        return await _repair_output(
            node_name,
            raw_text,
            output_model,
            str(error),
            gemini_generate=gemini_generate,
            sonnet_create=sonnet_create,
        )


async def run_node(
    node_name: str,
    state: DebateState,
    allowed_tools: Sequence[str],
    *,
    tool_registry: ToolRegistry | None = None,
    sonnet_create: Callable[..., Any] | None = None,
    gemini_generate: Callable[..., Any] | None = None,
) -> NodeRunResult:
    registry = tool_registry or default_registry
    if sonnet_create is None:
        sonnet_create = get_primary_llm().messages.create

    preflight = None
    if node_name == "risk_manager":
        preflight = await _risk_preflight(state, gemini_generate=gemini_generate)

    system_blocks = build_system_blocks(node_name)
    output_model = _node_output_model(node_name)
    output_schema = _anthropic_json_schema(output_model)
    tool_payloads = [_tool_payload(name) for name in allowed_tools]
    messages: list[dict[str, Any]] = [
        {
            "role": "user",
            "content": _build_user_content(node_name, state, allowed_tools, preflight),
        }
    ]
    tool_calls: list[ToolResult] = []
    parse_retry_count = 0

    for _iteration in range(MAX_NODE_ITERATIONS):
        request: dict[str, Any] = {
            "model": settings.llm_model,
            "max_tokens": MAX_TOKENS_RETRY if parse_retry_count > 0 else 400,
            "temperature": 0,
            "system": system_blocks,
            "messages": messages,
        }
        if tool_payloads:
            request["tools"] = tool_payloads
            request["tool_choice"] = {"type": "auto"}
        else:
            request["output_config"] = {"format": {"type": "json_schema", "schema": output_schema}}

        response = await _call_model(sonnet_create, **request)
        blocks = list(getattr(response, "content", []))
        tool_use_blocks = [block for block in blocks if getattr(block, "type", "") == "tool_use"]
        if tool_use_blocks:
            messages.append({"role": "assistant", "content": [_block_to_dict(block) for block in blocks]})
            tool_result_blocks: list[dict[str, Any]] = []
            for block in tool_use_blocks:
                result = await _dispatch_tool(
                    registry,
                    state,
                    ANTHROPIC_TOOL_NAMES.get(str(getattr(block, "name", "")), str(getattr(block, "name", ""))),
                    dict(getattr(block, "input", {}) or {}),
                )
                tool_calls.append(result)
                tool_result_blocks.append(_tool_result_block(result, str(getattr(block, "id", ""))))
            messages.append({"role": "user", "content": tool_result_blocks})
            continue

        raw_text = _text_from_response(response)
        try:
            parsed = await _parse_output(
                node_name,
                raw_text,
                output_model,
                gemini_generate=gemini_generate,
                sonnet_create=sonnet_create,
            )
        except (json.JSONDecodeError, ValidationError) as parse_error:
            parse_retry_count += 1
            logger.warning(
                "parse_retry node=%s attempt=%d/%d error=%s raw_preview=%.200s",
                node_name,
                parse_retry_count,
                MAX_PARSE_RETRIES,
                parse_error,
                raw_text[:200] if raw_text else "<empty>",
            )
            if parse_retry_count >= MAX_PARSE_RETRIES:
                raise
            messages.append({"role": "assistant", "content": [{"type": "text", "text": raw_text}]})
            messages.append({
                "role": "user",
                "content": (
                    f"Your previous response could not be parsed: {parse_error}\n\n"
                    "Please return ONLY valid JSON matching the required schema. "
                    "Do not include any text outside the JSON object."
                ),
            })
            tool_payloads = []
            continue

        turn = DebateTurn(
            node=node_name,
            message=raw_text or parsed.model_dump_json(),
            tool_names=[tool.name for tool in tool_calls],
            model=settings.llm_model,
            parse_retries=parse_retry_count,
        )
        return NodeRunResult(output=parsed, raw_text=raw_text, tool_calls=tool_calls, turn=turn)

    raise RuntimeError(f"{node_name} exceeded {MAX_NODE_ITERATIONS} model turns without a final answer.")
