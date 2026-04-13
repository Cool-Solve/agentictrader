from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.agents.graph import NODE_ALLOWED_TOOLS
from src.agents.llm_router import TOOL_DEFINITIONS, run_node
from src.agents.state import DebateInput, DebateState
from src.config import settings
from src.tools.base import ToolRegistry, ToolResult

FIXTURES = Path(__file__).with_name("fixtures")


def _load_state() -> DebateState:
    payload = json.loads((FIXTURES / "state_pre_debate.json").read_text())
    return DebateState.from_input(DebateInput.model_validate(payload))


class FakeToolUseBlock:
    def __init__(self, tool_use_id: str, name: str, payload: dict[str, object]) -> None:
        self.type = "tool_use"
        self.id = tool_use_id
        self.name = name
        self.input = payload

    def model_dump(self, mode: str = "json", exclude_none: bool = True) -> dict[str, object]:
        return {"type": "tool_use", "id": self.id, "name": self.name, "input": self.input}


class FakeTextBlock:
    def __init__(self, text: str) -> None:
        self.type = "text"
        self.text = text

    def model_dump(self, mode: str = "json", exclude_none: bool = True) -> dict[str, str]:
        return {"type": "text", "text": self.text}


class FakeMessage:
    def __init__(self, blocks: list[object], stop_reason: str = "end_turn") -> None:
        self.content = blocks
        self.stop_reason = stop_reason
        self.usage = SimpleNamespace(input_tokens=0, output_tokens=0)


def test_risk_manager_tools_include_vix_and_flow_context() -> None:
    assert {"india_vix", "fii_dii_flows"} <= set(NODE_ALLOWED_TOOLS["risk_manager"])
    assert "india_vix" in TOOL_DEFINITIONS
    assert "fii_dii_flows" in TOOL_DEFINITIONS


@pytest.mark.asyncio
async def test_run_node_keeps_tools_available_across_multiple_tool_rounds(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    captured: list[dict[str, object]] = []
    registry = ToolRegistry()
    registry.register(
        "web_search",
        lambda query: ToolResult(
            name="web_search",
            value={"query": query},
            evidence=["fake result"],
            timestamp=datetime.now(UTC),
        ),
        {"test"},
    )
    model_calls = {"count": 0}

    def fake_sonnet_create(**kwargs: object) -> FakeMessage:
        captured.append(kwargs)
        model_calls["count"] += 1
        if model_calls["count"] < 3:
            return FakeMessage(
                [FakeToolUseBlock(f"tool-{model_calls['count']}", "web_search", {"query": f"round-{model_calls['count']}"})],
                stop_reason="tool_use",
            )
        return FakeMessage([FakeTextBlock('{"summary":"ok","catalysts":[],"watchouts":[]}')])

    result = await run_node(
        "researcher",
        _load_state(),
        ["web_search"],
        tool_registry=registry,
        sonnet_create=fake_sonnet_create,
    )

    assert len(captured) == 3
    assert all("tools" in request for request in captured)
    assert len(result.tool_calls) == 2
