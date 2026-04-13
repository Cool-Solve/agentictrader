from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.config import settings
from src.journal.sqlite_store import list_tool_calls
from src.tools.base import BudgetExceeded, ToolRegistry, ToolResult


@pytest.mark.asyncio
async def test_tool_registry_budget_journal_and_cache(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    registry = ToolRegistry(budget_default=1)
    calls = {"count": 0}

    def sample_tool(symbol: str) -> ToolResult:
        calls["count"] += 1
        return ToolResult(
            name="sample_tool",
            value={"symbol": symbol},
            evidence=["offline sample"],
            timestamp=datetime.now(UTC),
            fresh_for_seconds=60,
        )

    registry.register("sample_tool", sample_tool, {"test"}, cost_units=1)

    first = await registry.call("sample_tool", debate_id="debate-1", symbol="RELIANCE")
    second = await registry.call("sample_tool", debate_id="debate-1", symbol="RELIANCE")

    assert calls["count"] == 1
    assert first.cache_hit is False
    assert second.cache_hit is True

    records = list_tool_calls()
    assert len(records) == 2
    assert records[0]["inputs"] == {"symbol": "RELIANCE"}
    assert records[0]["outputs"]["name"] == "sample_tool"
    assert records[0]["duration_ms"] >= 0.0
    assert records[1]["cache_hit"] is True

    with pytest.raises(BudgetExceeded):
        await registry.call("sample_tool", debate_id="debate-1", symbol="INFY")
