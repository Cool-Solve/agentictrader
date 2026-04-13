from __future__ import annotations

import os
from datetime import UTC, date, datetime

import pytest

import src.llm.clients as llm_clients
from src.config import settings
from src.journal import sqlite_store
from src.journal.sqlite_store import count_debates_for_day, fetch_debate, init_db, upsert_debate
from src.llm.clients import get_gemini_pro, get_groq, get_primary_llm, get_sonnet, reset_clients_for_tests


def test_llm_clients_import_without_raising() -> None:
    assert get_primary_llm() is not None
    assert get_sonnet() is not None
    assert get_gemini_pro() is not None
    assert get_groq() is not None


def test_settings_can_switch_primary_llm_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "LLM_PROVIDER", "fireworks")
    monkeypatch.setattr(settings, "FIREWORKS_API_KEY", "fw-test")
    monkeypatch.setattr(settings, "FIREWORKS_BASE_URL", "https://api.fireworks.ai/inference")
    monkeypatch.setattr(settings, "FIREWORKS_MODEL", "accounts/fireworks/routers/kimi-k2p5-turbo")

    assert settings.llm_provider == "fireworks"
    assert settings.llm_api_key_name == "FIREWORKS_API_KEY"
    assert settings.llm_api_key == "fw-test"
    assert settings.llm_base_url == "https://api.fireworks.ai/inference"
    assert settings.llm_model == "accounts/fireworks/routers/kimi-k2p5-turbo"


def test_primary_llm_uses_fireworks_base_url_when_selected(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class FakeAnthropic:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(settings, "LLM_PROVIDER", "fireworks")
    monkeypatch.setattr(settings, "FIREWORKS_API_KEY", "fw-test")
    monkeypatch.setattr(settings, "FIREWORKS_BASE_URL", "https://api.fireworks.ai/inference")
    monkeypatch.setattr(llm_clients, "Anthropic", FakeAnthropic)
    reset_clients_for_tests()

    client = get_primary_llm().client

    assert isinstance(client, FakeAnthropic)
    assert captured["api_key"] == "fw-test"
    assert captured["base_url"] == "https://api.fireworks.ai/inference"
    reset_clients_for_tests()


@pytest.mark.network
def test_primary_llm_network_smoke() -> None:
    if os.getenv("SKIP_NETWORK") == "1" or not settings.llm_api_key:
        pytest.skip(f"{settings.llm_provider} network smoke test skipped.")

    response = get_primary_llm().messages.create(
        max_tokens=10,
        messages=[{"role": "user", "content": "Reply with ok."}],
    )
    rendered = "".join(
        getattr(block, "text", "")
        for block in getattr(response, "content", [])
        if getattr(block, "type", "") == "text"
    )
    assert rendered.strip()


def test_init_db_is_idempotent(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    init_db()
    init_db()
    assert settings.trades_db_path.exists()
    assert settings.news_db_path.exists()
    assert sqlite_store.count_rows("news_raw") == 0


def test_debate_helpers_upsert_fetch_and_count(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    init_db()

    created_at = datetime(2026, 4, 13, 9, 30, tzinfo=UTC)
    upsert_debate(
        debate_id="debate-1",
        symbol="reliance",
        created_at=created_at,
        payload={"decision": {"action": "BUY"}, "transcript": ["bull", "bear"]},
    )

    payload = fetch_debate("debate-1")
    assert payload is not None
    assert payload["decision"]["action"] == "BUY"
    assert count_debates_for_day(date(2026, 4, 13)) == 1
    assert count_debates_for_day(date(2026, 4, 12)) == 0
