from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import UTC, datetime
import json
from pathlib import Path
import sys
import time
import types
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

# Stub out heavy/optional third-party modules so tests can run without them
sys.modules.setdefault("finnhub", types.SimpleNamespace(Client=object))
sys.modules.setdefault("yfinance", types.SimpleNamespace(download=lambda *_args, **_kwargs: None))
anthropic_stub = types.ModuleType("anthropic")
anthropic_stub.Anthropic = object  # type: ignore[attr-defined]
sys.modules.setdefault("anthropic", anthropic_stub)
google_stub = types.ModuleType("google")
google_genai_stub = types.ModuleType("google.genai")
google_genai_stub.Client = object  # type: ignore[attr-defined]
google_genai_stub.types = types.SimpleNamespace(HttpOptions=lambda **kwargs: kwargs)
google_stub.genai = google_genai_stub  # type: ignore[attr-defined]
sys.modules.setdefault("google", google_stub)
sys.modules.setdefault("google.genai", google_genai_stub)
sys.modules.setdefault("groq", types.SimpleNamespace(Groq=object))
qdrant_client_stub = types.ModuleType("qdrant_client")
qdrant_client_stub.QdrantClient = object  # type: ignore[attr-defined]
sys.modules.setdefault("qdrant_client", qdrant_client_stub)
qdrant_http_stub = types.ModuleType("qdrant_client.http")
qdrant_http_stub.models = types.SimpleNamespace(PointStruct=object)  # type: ignore[attr-defined]
sys.modules.setdefault("qdrant_client.http", qdrant_http_stub)
sys.modules.setdefault(
    "mplfinance",
    types.SimpleNamespace(make_mpf_style=lambda **_kwargs: None, make_addplot=lambda *_args, **_kwargs: None, plot=lambda *_args, **_kwargs: None),
)
praw_stub = types.ModuleType("praw")
praw_stub.Reddit = object  # type: ignore[attr-defined]
sys.modules.setdefault("praw", praw_stub)
pytrends_stub = types.ModuleType("pytrends")
pytrends_request_stub = types.ModuleType("pytrends.request")
pytrends_request_stub.TrendReq = object  # type: ignore[attr-defined]
sys.modules.setdefault("pytrends", pytrends_stub)
sys.modules.setdefault("pytrends.request", pytrends_request_stub)

import src.agents.graph as graph_module
import src.agents.llm_router as llm_router_module
from src.agents.graph import run_debate
from src.agents.llm_router import run_node, MAX_PARSE_RETRIES
from pydantic import ValidationError
from src.agents.state import DebateInput, DebateState, AnalystCase
from src.config import settings
from src.journal.sqlite_store import fetch_debate, list_tool_calls
from src.tools.base import ToolRegistry, ToolResult

FIXTURES = Path(__file__).with_name("fixtures")


class FakeTextBlock:
    def __init__(self, text: str) -> None:
        self.type = "text"
        self.text = text

    def model_dump(self, mode: str = "json", exclude_none: bool = True) -> dict[str, str]:
        return {"type": "text", "text": self.text}


class FakeToolUseBlock:
    def __init__(self, tool_use_id: str, name: str, payload: dict[str, object]) -> None:
        self.type = "tool_use"
        self.id = tool_use_id
        self.name = name
        self.input = payload

    def model_dump(self, mode: str = "json", exclude_none: bool = True) -> dict[str, object]:
        return {"type": "tool_use", "id": self.id, "name": self.name, "input": self.input}


class FakeMessage:
    def __init__(self, blocks: list[object], stop_reason: str = "end_turn") -> None:
        self.content = blocks
        self.stop_reason = stop_reason
        self.usage = SimpleNamespace(input_tokens=0, output_tokens=0)


def _load_input() -> DebateInput:
    payload = json.loads((FIXTURES / "state_pre_debate.json").read_text())
    return DebateInput.model_validate(payload)


def _load_script() -> dict[str, list[dict[str, object]]]:
    return json.loads((FIXTURES / "canned_sonnet_responses.json").read_text())


@pytest.mark.asyncio
async def test_graph_flow_runs_fixture_debate_and_parallelizes_bull_bear(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))

    script = _load_script()
    counters: defaultdict[str, int] = defaultdict(int)
    timings: defaultdict[str, list[tuple[float, float]]] = defaultdict(list)
    tool_invocations: list[tuple[str, dict[str, object]]] = []

    registry = ToolRegistry(budget_default=8)

    def fake_options_chain(symbol: str) -> ToolResult:
        tool_invocations.append(("options_chain", {"symbol": symbol}))
        return ToolResult(
            name="options_chain",
            value={"symbol": symbol, "put_call_ratio": 1.08},
            evidence=["fake options chain"],
            timestamp=datetime.now(UTC),
            fresh_for_seconds=60,
            provider="fake",
        )

    def fake_web_search(query: str) -> ToolResult:
        tool_invocations.append(("web_search", {"query": query}))
        return ToolResult(
            name="web_search",
            value={"query": query, "summary": "fake news summary"},
            evidence=["fake web search"],
            timestamp=datetime.now(UTC),
            fresh_for_seconds=60,
            provider="fake",
        )

    registry.register("options_chain", fake_options_chain, {"test"})
    registry.register("web_search", fake_web_search, {"test"}, cost_units=2)

    def fake_sonnet_create(**kwargs: object) -> FakeMessage:
        initial_user_payload = json.loads(str(list(kwargs["messages"])[0]["content"]))
        node_name = str(initial_user_payload["node_name"])
        index = counters[node_name]
        counters[node_name] += 1
        spec = script[node_name][index]
        call_started = time.perf_counter()
        if "sleep" in spec:
            time.sleep(float(spec["sleep"]))
        call_finished = time.perf_counter()
        timings[node_name].append((call_started, call_finished))

        if "tool_use" in spec:
            tool_use = dict(spec["tool_use"])
            return FakeMessage(
                [
                    FakeToolUseBlock(
                        str(tool_use["id"]),
                        str(tool_use["name"]),
                        dict(tool_use["input"]),
                    )
                ],
                stop_reason=str(spec.get("stop_reason", "tool_use")),
        )

        text = str(spec["text"])
        if node_name == "portfolio_manager":
            text = text.replace("override-at-runtime", str(initial_user_payload["market_state"]["debate_id"]))
        return FakeMessage([FakeTextBlock(text)], stop_reason=str(spec.get("stop_reason", "end_turn")))

    start = time.perf_counter()
    result = await run_debate(_load_input(), tool_registry=registry, sonnet_create=fake_sonnet_create)
    elapsed = time.perf_counter() - start

    assert result.decision is not None
    assert result.decision.action == "BUY"
    assert result.decision.symbol == "RELIANCE"
    assert result.decision.quantity == 10
    assert result.decision.stop_loss == 2830.0
    assert result.decision.target == 2890.0
    bull_span = timings["analyst_bull"][0]
    bear_span = timings["analyst_bear"][0]
    parallel_span = max(bull_span[1], bear_span[1]) - min(bull_span[0], bear_span[0])
    assert parallel_span < 0.45

    persisted = fetch_debate(result.debate_id)
    assert persisted is not None
    assert persisted["decision"]["symbol"] == "RELIANCE"
    assert len(persisted["transcript"]) == 5
    assert persisted["status"] == "completed"
    assert persisted["failure_reason"] is None

    tool_rows = list_tool_calls()
    assert len(tool_rows) == 2
    assert [row["name"] for row in tool_rows] == ["options_chain", "web_search"]
    assert [name for name, _ in tool_invocations] == ["options_chain", "web_search"]


@pytest.mark.asyncio
async def test_graph_flow_marks_cancelled_debates_when_cancelled_after_tool_calls(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))

    registry = ToolRegistry(budget_default=8)

    def fake_put_call_ratio(symbol: str) -> ToolResult:
        return ToolResult(
            name="put_call_ratio",
            value={"symbol": symbol, "put_call_ratio": 1.01},
            evidence=["fake pcr"],
            timestamp=datetime.now(UTC),
            fresh_for_seconds=60,
            provider="fake",
        )

    registry.register("put_call_ratio", fake_put_call_ratio, {"test"})

    class FakeGraph:
        async def ainvoke(self, graph_state: dict[str, object]) -> dict[str, object]:
            await registry.call("put_call_ratio", debate_id=str(graph_state["debate_id"]), symbol=str(graph_state["symbol"]))
            raise asyncio.CancelledError()

    monkeypatch.setattr(graph_module, "build_graph", lambda **_: FakeGraph())

    with pytest.raises(asyncio.CancelledError):
        await run_debate(_load_input(), tool_registry=registry)

    debate_rows = list_tool_calls()
    assert len(debate_rows) == 1

    debate_id = str(debate_rows[0]["debate_id"])
    persisted = fetch_debate(debate_id)
    assert persisted is not None
    assert persisted["status"] == "cancelled"
    assert persisted["failure_reason"] == "Debate run was cancelled before completion."
    assert persisted["decision"] is None
    assert persisted["transcript"] == []


def _make_debate_state() -> DebateState:
    payload = json.loads((FIXTURES / "state_pre_debate.json").read_text())
    return DebateState.from_input(DebateInput.model_validate(payload))


VALID_BULL_JSON = json.dumps({
    "thesis": "Test bullish thesis",
    "confidence": 0.7,
    "key_points": ["point 1"],
})


@pytest.mark.asyncio
async def test_run_node_retries_on_parse_error_then_succeeds(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When the first LLM response is unparseable and repair also fails,
    run_node should retry with error feedback and succeed on the next attempt."""
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "")

    node_call_count = 0

    def fake_sonnet_create(**kwargs: object) -> FakeMessage:
        nonlocal node_call_count
        messages = list(kwargs.get("messages", []))  # type: ignore[arg-type]
        # Repair calls have system prompt containing "Repair invalid JSON"
        system = kwargs.get("system", None)
        is_repair_call = system is not None and any(
            "Repair invalid JSON" in str(block) for block in (system if isinstance(system, list) else [system])
        )
        if is_repair_call:
            # Repair also fails — returns garbage so _parse_output raises
            return FakeMessage([FakeTextBlock("still broken json")])
        node_call_count += 1
        if node_call_count == 1:
            return FakeMessage([FakeTextBlock("this is not valid json at all")])
        return FakeMessage([FakeTextBlock(VALID_BULL_JSON)])

    state = _make_debate_state()
    registry = ToolRegistry(budget_default=8)

    result = await run_node(
        "analyst_bull",
        state,
        [],
        tool_registry=registry,
        sonnet_create=fake_sonnet_create,
    )

    assert node_call_count == 2
    assert result.output.thesis == "Test bullish thesis"
    assert result.turn.parse_retries == 1


@pytest.mark.asyncio
async def test_run_node_raises_after_max_parse_retries_exhausted(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After MAX_PARSE_RETRIES parse failures, the error should propagate."""
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "")

    def fake_sonnet_create(**kwargs: object) -> FakeMessage:
        return FakeMessage([FakeTextBlock("not json")])

    state = _make_debate_state()
    registry = ToolRegistry(budget_default=8)

    with pytest.raises((json.JSONDecodeError, ValidationError)):
        await run_node(
            "analyst_bull",
            state,
            [],
            tool_registry=registry,
            sonnet_create=fake_sonnet_create,
        )


@pytest.mark.asyncio
async def test_run_node_parse_retries_field_zero_on_clean_parse(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When parse succeeds on first try, parse_retries should be 0."""
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))

    def fake_sonnet_create(**kwargs: object) -> FakeMessage:
        return FakeMessage([FakeTextBlock(VALID_BULL_JSON)])

    state = _make_debate_state()
    registry = ToolRegistry(budget_default=8)

    result = await run_node(
        "analyst_bull",
        state,
        [],
        tool_registry=registry,
        sonnet_create=fake_sonnet_create,
    )

    assert result.turn.parse_retries == 0
