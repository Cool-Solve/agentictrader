from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import UTC, datetime
import json
from pathlib import Path
import time
from types import SimpleNamespace

import pytest

import src.agents.graph as graph_module
from src.agents.graph import run_debate
from src.agents.state import DebateInput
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
