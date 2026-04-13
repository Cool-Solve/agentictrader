from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path

import pytest

from src.agents.llm_router import run_node
from src.agents.state import DebateInput, DebateState
from src.config import settings

FIXTURES = Path(__file__).with_name("fixtures")


class FakeMessage:
    def __init__(self, text: str) -> None:
        self.content = [type("FakeText", (), {"type": "text", "text": text})()]
        self.stop_reason = "end_turn"
        self.usage = type("Usage", (), {"input_tokens": 0, "output_tokens": 0})()


def _load_state() -> DebateState:
    payload = json.loads((FIXTURES / "state_pre_debate.json").read_text())
    return DebateState.from_input(DebateInput.model_validate(payload))


@pytest.mark.asyncio
async def test_prompt_cache_shared_block_is_stable_across_nodes(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    captured: list[dict[str, object]] = []

    def fake_sonnet_create(**kwargs: object) -> FakeMessage:
        captured.append(kwargs)
        initial_user_payload = json.loads(str(list(kwargs["messages"])[0]["content"]))
        node_name = str(initial_user_payload["node_name"])
        text = (
            '{"thesis":"ok","confidence":0.6,"key_points":[]}'
            if node_name != "researcher"
            else '{"summary":"ok","catalysts":[],"watchouts":[]}'
        )
        return FakeMessage(text)

    state = _load_state()
    await run_node("analyst_bull", state, ["options_chain"], sonnet_create=fake_sonnet_create)
    await run_node("analyst_bear", state, ["options_chain"], sonnet_create=fake_sonnet_create)

    assert len(captured) == 2
    first_system = list(captured[0]["system"])
    second_system = list(captured[1]["system"])
    assert first_system[0]["cache_control"] == {"type": "ephemeral"}
    assert second_system[0]["cache_control"] == {"type": "ephemeral"}
    assert first_system[0]["text"] == second_system[0]["text"]
